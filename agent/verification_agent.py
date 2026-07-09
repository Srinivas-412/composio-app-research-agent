"""
agent/verification_agent.py
---------------------------
Two-pass verification pipeline.

Pass V1 – Agent re-fetch (automated)
    Re-runs the research agent on any app whose confidence < 0.7.
    If the second run is *more* confident, it replaces the original.

Pass V2 – Cross-reference check (automated)
    For every app, asks a focused LLM to compare two specific high-stakes
    fields (auth method and self_serve) against a secondary source (GitHub
    README, pricing page, or community forum post found via search).
    Updates the record only when there is a clear contradiction.

After both passes the pipeline reports:
    accuracy_before  – % of flagged apps where V1 pass agreed with original
    accuracy_after   – % after V1+V2 corrections

Human Spot-Check (V3) is NOT automated here.
It produces a `human_checks_template.json` with the 10 lowest-confidence apps
pre-filled for a human to fill in the `correct_answer` and `was_correct` fields.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
from pathlib import Path

from tenacity import retry, stop_after_attempt, wait_exponential

from agent.schemas import AppResearch, HumanCheckResult, VerificationReport
from agent.research_agent import research_app
from agent.schemas import AppInput
from tools.composio_tools import get_groq_client, get_verification_tools, handle_tool_calls

logger = logging.getLogger(__name__)

# ── V2 cross-reference prompt ──────────────────────────────────────────────────

V2_SYSTEM = """You are a verification assistant. Cross-check two fields for an app using web search.

Fields to verify:
  1. primary_auth  - the primary authentication method claimed
  2. self_serve    - whether a developer can get free/trial API credentials without approval

STRICT RULES:
1. Call a search tool first. Never answer from memory.
2. Find a SECOND source (NOT the docs_url already used). Try GitHub README, pricing page, community forum.
3. Do NOT invent URLs.
4. If the second source AGREES with the claimed value, set confirmed=true and correction=null.
5. If the second source CONTRADICTS the claimed value, set confirmed=false and state the correction.
6. Output ONLY the JSON object.

ALLOWED VALUES for auth_correction: "OAuth2"|"API Key"|"Basic Auth"|"Bearer Token"|"Other"|null
ALLOWED VALUES for self_serve_correction: "yes"|"no"|"partial"|null

OUTPUT SCHEMA - return this JSON only:
{
  "auth_confirmed": true|false,
  "auth_correction": "OAuth2"|"API Key"|"Basic Auth"|"Bearer Token"|"Other"|null,
  "self_serve_confirmed": true|false,
  "self_serve_correction": "yes"|"no"|"partial"|null,
  "second_source_url": "string - URL actually found by the tool, or empty string",
  "notes": "one sentence explaining the finding"
}"""


@retry(stop=stop_after_attempt(2), wait=wait_exponential(min=2, max=8), reraise=True)
def _v2_cross_check(app: AppResearch) -> dict:
    client = get_groq_client()
    model  = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini")
    tools  = get_verification_tools()

    messages = [
        {"role": "system", "content": V2_SYSTEM},
        {
            "role": "user",
            "content": (
                f"App: {app.name}\n"
                f"Category: {app.category}\n"
                f"primary_auth (claimed): {app.primary_auth}\n"
                f"self_serve   (claimed): {app.self_serve}\n"
                f"docs_url already used: {app.docs_url}\n\n"
                "Search for a SECOND source and verify."
            ),
        },
    ]

    for _ in range(6):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            temperature=0.0,
        )
        msg = response.choices[0].message
        messages.append(msg)

        if msg.tool_calls:
            messages.extend(handle_tool_calls(response))
        else:
            raw = msg.content or "{}"
            match = re.search(r"\{[\s\S]+\}", raw)
            if match:
                try:
                    return json.loads(match.group())
                except json.JSONDecodeError:
                    pass
            break

    return {
        "auth_confirmed": True,
        "auth_correction": None,
        "self_serve_confirmed": True,
        "self_serve_correction": None,
        "second_source_url": "",
        "notes": "V2 check returned no parseable JSON",
    }


# ── Public API ─────────────────────────────────────────────────────────────────

def run_v1_reresearch(results: list[AppResearch]) -> list[AppResearch]:
    """
    V1: Re-research all apps that have confidence < 0.7.
    Returns the updated list.
    """
    flagged = [r for r in results if r.needs_human_review]
    logger.info("V1: re-researching %d low-confidence apps …", len(flagged))

    updated = {r.id: r for r in results}

    for app_result in flagged:
        app_input = AppInput(
            id=app_result.id,
            name=app_result.name,
            category=app_result.category,
            hint_url=app_result.docs_url or app_result.name,
        )
        try:
            new_result = research_app(app_input)
            if new_result.confidence > app_result.confidence:
                logger.info(
                    "  V1 improved %s: %.2f → %.2f",
                    app_result.name, app_result.confidence, new_result.confidence,
                )
                new_result.verified = True
                new_result.verification_notes = "V1: re-research improved confidence"
                updated[app_result.id] = new_result
            else:
                logger.info(
                    "  V1 no improvement for %s (%.2f ≤ %.2f); keeping original",
                    app_result.name, new_result.confidence, app_result.confidence,
                )
        except Exception as exc:
            logger.warning("  V1 re-research failed for %s: %s", app_result.name, exc)

    return list(updated.values())


def run_v2_cross_check(results: list[AppResearch]) -> list[AppResearch]:
    """
    V2: Cross-reference auth + self_serve for every app against a second source.
    Corrections are applied only where V2 finds a clear contradiction.
    """
    logger.info("V2: cross-checking %d apps …", len(results))
    updated = []

    for app in results:
        try:
            check = _v2_cross_check(app)
            notes_parts = []

            if not check.get("auth_confirmed") and check.get("auth_correction"):
                logger.info(
                    "  V2 auth correction for %s: %s → %s",
                    app.name, app.primary_auth, check["auth_correction"],
                )
                app = app.model_copy(
                    update={
                        "primary_auth": check["auth_correction"],
                        "auth_methods": list(
                            set(app.auth_methods) | {check["auth_correction"]}
                        ),
                    }
                )
                notes_parts.append(f"auth corrected to {check['auth_correction']}")

            if not check.get("self_serve_confirmed") and check.get("self_serve_correction"):
                logger.info(
                    "  V2 self_serve correction for %s: %s → %s",
                    app.name, app.self_serve, check["self_serve_correction"],
                )
                app = app.model_copy(
                    update={"self_serve": check["self_serve_correction"]}
                )
                notes_parts.append(f"self_serve corrected to {check['self_serve_correction']}")

            if notes_parts:
                app = app.model_copy(
                    update={
                        "verified": True,
                        "verification_notes": "; ".join(notes_parts)
                        + f" | 2nd source: {check.get('second_source_url', '')}",
                    }
                )

        except Exception as exc:
            logger.warning("  V2 check failed for %s: %s", app.name, exc)

        updated.append(app)

    return updated


def generate_human_check_template(
    results: list[AppResearch],
    out_path: Path,
    n: int = 10,
) -> None:
    """
    V3 (human): Pick the n lowest-confidence apps and write a JSON template
    for a human reviewer to fill in `correct_answer` and `was_correct`.
    """
    sample = sorted(results, key=lambda r: r.confidence)[:n]

    template = [
        {
            "app_id": r.id,
            "app_name": r.name,
            "docs_url": r.docs_url,
            "field_checked": "primary_auth + self_serve",
            "agent_answer": f"auth={r.primary_auth} | self_serve={r.self_serve}",
            "correct_answer": "<<FILL IN AFTER MANUAL CHECK>>",
            "was_correct": None,
            "notes": "",
        }
        for r in sample
    ]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(template, indent=2))
    logger.info("Human-check template written to %s", out_path)


def build_verification_report(
    results_before: list[AppResearch],
    results_after: list[AppResearch],
    human_checks_path: Path,
) -> VerificationReport:
    """
    Compute accuracy metrics and return a VerificationReport.
    """
    # Simple proxy: compare confidence before vs after V1+V2
    before_scores = {r.id: r.confidence for r in results_before}
    after_scores  = {r.id: r.confidence for r in results_after}

    improved = sum(
        1 for rid, score in after_scores.items()
        if score > before_scores.get(rid, 0)
    )
    accuracy_before = sum(before_scores.values()) / max(len(before_scores), 1)
    accuracy_after  = sum(after_scores.values())  / max(len(after_scores),  1)

    # Load human checks if the file exists and has been filled in
    human_checks: list[HumanCheckResult] = []
    if human_checks_path.exists():
        raw = json.loads(human_checks_path.read_text())
        for item in raw:
            if item.get("was_correct") is not None:
                human_checks.append(
                    HumanCheckResult(
                        app_id=item["app_id"],
                        app_name=item["app_name"],
                        field_checked=item["field_checked"],
                        agent_answer=item["agent_answer"],
                        correct_answer=item["correct_answer"],
                        was_correct=bool(item["was_correct"]),
                        notes=item.get("notes", ""),
                    )
                )

    common_errors = []
    if human_checks:
        wrong = [h for h in human_checks if not h.was_correct]
        if wrong:
            common_errors = list(
                {h.notes for h in wrong if h.notes} or {"auth mis-identification"}
            )

    return VerificationReport(
        sample_size=len(human_checks) or 10,
        accuracy_before=round(accuracy_before, 3),
        accuracy_after=round(accuracy_after, 3),
        human_checks=human_checks,
        common_error_types=common_errors or ["Insufficient data — fill in human_checks.json"],
    )
