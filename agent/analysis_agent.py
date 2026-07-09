"""
agent/analysis_agent.py
-----------------------
Takes the full verified dataset (100 AppResearch records) and extracts
high-level patterns via a single structured LLM call.

Outputs a PatternAnalysis object that the HTML generator uses for the
"Headline Findings" and "Cluster" sections of the report.
"""

from __future__ import annotations

import json
import logging
import os
from collections import Counter, defaultdict

from openai import AzureOpenAI

from agent.schemas import (
    AppResearch,
    AuthDistribution,
    CategoryInsight,
    Cluster,
    PatternAnalysis,
)

logger = logging.getLogger(__name__)

# ── System prompt ──────────────────────────────────────────────────────────────

ANALYSIS_SYSTEM = """You are a strategic analyst for an AI agent platform.
You will receive a JSON array of 100 app research records.

Your job: find PATTERNS across the 100 apps. Do NOT describe individual apps.

STRICT RULES:
1. Base your answer ONLY on the JSON data provided. Do not use outside knowledge.
2. Output ONLY the JSON object below. No prose, no markdown fences.
3. app_ids lists must contain ONLY integer IDs that appear in the input data.
4. All strings must be concise (max 20 words each).

OUTPUT SCHEMA - return this JSON only:
{
  "headline_findings": [
    "One short declarative sentence - the most surprising cross-category pattern",
    "One short declarative sentence - auth/access pattern",
    "One short declarative sentence - easiest opportunity for Composio"
  ],
  "clusters": [
    {
      "name": "short cluster label",
      "description": "1-2 sentences max",
      "app_ids": [integer list],
      "key_finding": "one sentence - what this means for Composio"
    }
  ],
  "easy_wins": [integer list - app_ids where self_serve=yes AND api_surface=broad or medium AND has_mcp=false],
  "needs_outreach": [integer list - app_ids where self_serve=no OR buildability=blocked],
  "most_common_blocker": "string - the single most frequent blocker across all apps",
  "raw_summary": "3-4 sentence narrative of the most important cross-cutting findings"
}

Cluster ideas (use 4-6 of these):
  Self-Serve Ready + No MCP, OAuth2 Dominates, Partner-Gated Enterprise, Already Has MCP,
  API-Key Simple Wins, Niche/Low Data Quality, GraphQL APIs, Finance Gated
"""


def _compute_distributions(results: list[AppResearch]) -> tuple[list[AuthDistribution], list[CategoryInsight]]:
    """Pure Python calculation of auth distribution and per-category stats."""

    # Auth distribution
    auth_counter: Counter = Counter()
    auth_to_categories: dict[str, list[str]] = defaultdict(list)

    for r in results:
        for method in r.auth_methods:
            auth_counter[method] += 1
            auth_to_categories[method].append(r.category)

    total = len(results)
    auth_dist = [
        AuthDistribution(
            method=method,
            count=count,
            percentage=round(count / total * 100, 1),
            top_categories=list(
                {c for c in auth_to_categories[method]}
            )[:3],
        )
        for method, count in auth_counter.most_common()
    ]

    # Per-category insights
    by_cat: dict[str, list[AppResearch]] = defaultdict(list)
    for r in results:
        by_cat[r.category].append(r)

    cat_insights = []
    for cat, apps in by_cat.items():
        self_serve_count = sum(1 for a in apps if a.self_serve == "yes")
        ready_count = sum(1 for a in apps if a.buildability == "ready")
        auth_modes = Counter(a.primary_auth for a in apps)
        dominant = auth_modes.most_common(1)[0][0] if auth_modes else "Unknown"
        avg_conf = sum(a.confidence for a in apps) / max(len(apps), 1)

        cat_insights.append(
            CategoryInsight(
                category=cat,
                self_serve_rate=round(self_serve_count / max(len(apps), 1), 2),
                dominant_auth=dominant,
                buildability_ready_count=ready_count,
                total_count=len(apps),
                avg_confidence=round(avg_conf, 2),
            )
        )

    return auth_dist, cat_insights


def run_pattern_analysis(results: list[AppResearch]) -> PatternAnalysis:
    """
    Run the LLM-powered pattern analysis over all 100 verified records.
    Falls back to a pure-Python analysis if the LLM call fails.
    """
    from tools.composio_tools import get_azure_client
    client = get_azure_client()
    model  = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini")

    auth_dist, cat_insights = _compute_distributions(results)

    # Summarise each record to a compact dict for the LLM (keep token count manageable)
    compact = [
        {
            "id": r.id,
            "name": r.name,
            "category": r.category,
            "primary_auth": r.primary_auth,
            "self_serve": r.self_serve,
            "api_surface": r.api_surface,
            "has_mcp": r.has_mcp,
            "buildability": r.buildability,
            "blocker": r.blocker,
        }
        for r in results
    ]

    user_msg = (
        "Here are the 100 app research records as JSON. "
        "Identify clusters and patterns. Return only the JSON object.\n\n"
        + json.dumps(compact, indent=2)
    )

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": ANALYSIS_SYSTEM},
                {"role": "user",   "content": user_msg},
            ],
            temperature=0.3,
            max_tokens=4096,
        )
        raw = response.choices[0].message.content or "{}"
        # Extract JSON from the response
        import re
        match = re.search(r"\{[\s\S]+\}", raw)
        llm_data = json.loads(match.group()) if match else {}
    except Exception as exc:
        logger.warning("LLM pattern analysis failed (%s); using fallback logic.", exc)
        llm_data = {}

    # ── Build easy_wins & needs_outreach from data if LLM didn't return them ──
    easy_wins_ids = llm_data.get("easy_wins") or [
        r.id
        for r in results
        if r.self_serve == "yes"
        and r.api_surface in ("broad", "medium")
        and not r.has_mcp
    ]
    needs_outreach_ids = llm_data.get("needs_outreach") or [
        r.id
        for r in results
        if r.self_serve == "no" or r.buildability == "blocked"
    ]

    # ── Build clusters ─────────────────────────────────────────────────────────
    raw_clusters = llm_data.get("clusters", [])
    clusters = []
    for c in raw_clusters:
        try:
            clusters.append(
                Cluster(
                    name=c["name"],
                    description=c["description"],
                    app_ids=[int(i) for i in c.get("app_ids", [])],
                    key_finding=c.get("key_finding", ""),
                )
            )
        except (KeyError, TypeError):
            continue

    # Fallback clusters if LLM returned nothing
    if not clusters:
        clusters = [
            Cluster(
                name="Self-Serve + No MCP (Easy Wins)",
                description="Apps with self-serve credentials, a public REST API, and no existing MCP server.",
                app_ids=easy_wins_ids[:20],
                key_finding="These are Composio's highest-priority integration opportunities.",
            ),
            Cluster(
                name="Partner-Gated / Enterprise-Only",
                description="Apps requiring paid plans, admin approval, or a partnership agreement.",
                app_ids=needs_outreach_ids[:20],
                key_finding="These need sales/BD outreach before a toolkit can be built.",
            ),
        ]

    # ── Dominant auth across all results ──────────────────────────────────────
    most_common_blocker = llm_data.get("most_common_blocker") or (
        Counter(r.blocker for r in results if r.blocker).most_common(1) or [("None identified", 0)]
    )[0][0]

    overall_self_serve = sum(1 for r in results if r.self_serve == "yes") / max(len(results), 1)
    mcp_rate = sum(1 for r in results if r.has_mcp) / max(len(results), 1)

    headlines = llm_data.get("headline_findings") or [
        f"OAuth2 is the dominant auth method ({auth_dist[0].percentage:.0f}% of apps use it)" if auth_dist else "Auth data unavailable",
        f"{overall_self_serve:.0%} of apps offer self-serve developer access",
        f"{len(easy_wins_ids)} apps are easy wins: self-serve REST API with no existing MCP",
    ]

    return PatternAnalysis(
        headline_findings=headlines[:3],
        auth_distribution=auth_dist,
        category_insights=cat_insights,
        clusters=clusters,
        easy_wins=easy_wins_ids,
        needs_outreach=needs_outreach_ids,
        mcp_adoption_rate=round(mcp_rate, 3),
        overall_self_serve_rate=round(overall_self_serve, 3),
        most_common_blocker=most_common_blocker,
        raw_summary=llm_data.get("raw_summary", "Pattern analysis summary unavailable."),
    )
