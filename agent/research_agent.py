"""
agent/research_agent.py
-----------------------
Researches a single app using a Composio-powered agentic loop backed by Groq.

Prompt design — anti-hallucination rules for smaller LLMs
──────────────────────────────────────────────────────────
1. GROUNDING FIRST  – agent must call a search tool BEFORE answering.
2. EXACT ENUM VALUES – every allowed string is listed explicitly.
3. EXPLICIT UNKNOWNS – if not found in tool output, write Unknown.
4. NO URL INVENTION  – never make up a URL; fall back to hint_url.
5. CONFIDENCE RULES  – concrete numeric thresholds force calibration.
6. SHORT SYSTEM MSG  – keeps context clean for smaller context windows.
7. TEMPERATURE = 0   – deterministic, no creative drift.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time

from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from agent.schemas import AppInput, AppResearch
from tools.composio_tools import get_groq_client, get_research_tools, handle_tool_calls

logger = logging.getLogger(__name__)

# ── System prompt (short + grounded) ──────────────────────────────────────────
# Shorter = less drift on smaller models. Explicit enums = no invented values.

SYSTEM_PROMPT = """You are a developer-relations researcher. Your job is to find factual
information about an app's API. You have three tools: search, SERP fallback, and a scraper.

STRICT RULES - follow every rule exactly:
1. You MUST call at least one search tool before answering. Never answer from memory.
2. You MUST scrape the official docs page with Firecrawl before filling in auth fields.
3. Do NOT invent URLs. Only use URLs returned by tool results. If none found, use the hint_url.
4. Do NOT guess. If a field cannot be confirmed from tool output, use the fallback value below.
5. Output ONLY the JSON object. No explanation, no markdown fences, no extra text.

TOOL CALL SEQUENCE:
  Step 1 -> Search: "{app_name} API documentation developer"
  Step 2 -> Scrape the top docs URL with Firecrawl
  Step 3 -> If auth or pricing is still unclear, search: "{app_name} API authentication self-serve"
  Step 4 -> Output JSON

ALLOWED VALUES (use EXACTLY these strings, nothing else):
  auth_methods items : "OAuth2" | "API Key" | "Basic Auth" | "Bearer Token" | "Other"
  self_serve         : "yes" | "no" | "partial"
  api_surface        : "broad" | "medium" | "narrow" | "none"
  api_type items     : "REST" | "GraphQL" | "gRPC" | "WebSocket" | "SDK-only"
  api_docs_quality   : "excellent" | "good" | "poor" | "none"
  buildability       : "ready" | "possible" | "blocked" | "unknown"

CONFIDENCE RULES (self-assess honestly, use ONLY these values):
  0.9 = scraped docs and found all fields explicitly stated
  0.7 = scraped docs but one field required inference
  0.5 = search returned results but scraping failed or was partial
  0.3 = could not scrape any docs page
  0.1 = found no evidence at all

OUTPUT SCHEMA - return this JSON and nothing else:
{
  "one_liner": "string (max 15 words)",
  "auth_methods": ["OAuth2"|"API Key"|"Basic Auth"|"Bearer Token"|"Other"],
  "primary_auth": "OAuth2"|"API Key"|"Basic Auth"|"Bearer Token"|"Other",
  "self_serve": "yes"|"no"|"partial",
  "self_serve_notes": "string - cite plan name or gate (max 20 words)",
  "api_surface": "broad"|"medium"|"narrow"|"none",
  "api_type": ["REST"|"GraphQL"|"gRPC"|"WebSocket"|"SDK-only"],
  "api_docs_quality": "excellent"|"good"|"poor"|"none",
  "has_mcp": true|false,
  "mcp_notes": "URL or null",
  "buildability": "ready"|"possible"|"blocked"|"unknown",
  "blocker": "string (max 15 words) or null",
  "docs_url": "string - MUST be a real URL from tool results",
  "confidence": 0.1|0.3|0.5|0.7|0.9
}"""


def _extract_json(text: str) -> dict:
    """Pull the first JSON object out of a possibly noisy LLM response."""
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass
    # Strip markdown fences if present
    clean = re.sub(r"```(?:json)?", "", text).strip()
    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[\s\S]+\}", text)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    raise ValueError(f"Could not extract JSON:\n{text[:400]}")


def _coerce(value: str | None, allowed: tuple, fallback: str) -> str:
    """Return value if it is in allowed (case-insensitive), else fallback."""
    if value:
        for a in allowed:
            if a.lower() == value.strip().lower():
                return a
    return fallback


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=2, min=3, max=15),
    retry=retry_if_exception_type(Exception),
    reraise=True,
)
def research_app(app: AppInput) -> AppResearch:
    """Run the full research loop for a single app via Groq + Composio tools."""
    client = get_groq_client()
    model  = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini")

    tools  = get_research_tools()

    # Inject app name into the system prompt's TOOL CALL SEQUENCE hints
    system = SYSTEM_PROMPT.replace("{app_name}", app.name)

    user_msg = (
        f"Research this app:\n"
        f"  Name     : {app.name}\n"
        f"  Category : {app.category}\n"
        f"  Hint URL : {app.hint_url}\n\n"
        f"Follow the TOOL CALL SEQUENCE, then output the JSON."
    )

    messages: list[dict] = [
        {"role": "system", "content": system},
        {"role": "user",   "content": user_msg},
    ]

    raw_json: str | None = None
    max_iterations = 8   # Groq free tier: keep calls low

    for _ in range(max_iterations):
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            temperature=0,        # zero temperature = no creative drift
            max_tokens=1024,      # enough for our JSON, avoids token waste
        )

        msg = response.choices[0].message
        messages.append(msg)

        if msg.tool_calls:
            tool_results = handle_tool_calls(response)
            messages.extend(tool_results)
        else:
            raw_json = msg.content or ""
            break
    else:
        # Hit iteration limit — demand best-effort JSON explicitly
        logger.warning("Max iterations for %s; requesting best-effort answer.", app.name)
        messages.append({
            "role": "user",
            "content": (
                "STOP using tools. Output the JSON now using ONLY what you already collected. "
                "Set confidence to 0.3 or lower if data is incomplete. "
                "Output ONLY the JSON object, nothing else."
            ),
        })
        final = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0,
            max_tokens=800,
        )
        raw_json = final.choices[0].message.content or ""

    # ── Parse ──────────────────────────────────────────────────────────────────
    try:
        data = _extract_json(raw_json or "")
    except ValueError as exc:
        logger.error("JSON parse failed for %s: %s", app.name, exc)
        data = {}   # fall through to all-fallback values

    # ── Coerce every field to valid enum values — no invented strings ──────────
    AUTH_VALUES    = ("OAuth2", "API Key", "Basic Auth", "Bearer Token", "Other")
    SS_VALUES      = ("yes", "no", "partial")
    SURFACE_VALUES = ("broad", "medium", "narrow", "none")
    QUALITY_VALUES = ("excellent", "good", "poor", "none")
    BUILD_VALUES   = ("ready", "possible", "blocked", "unknown")

    raw_methods  = data.get("auth_methods") or []
    auth_methods = [_coerce(m, AUTH_VALUES, "Other") for m in raw_methods] or ["Other"]
    primary_auth = _coerce(data.get("primary_auth"), AUTH_VALUES, "Other")
    self_serve   = _coerce(data.get("self_serve"),   SS_VALUES,    "partial")
    api_surface  = _coerce(data.get("api_surface"),  SURFACE_VALUES, "narrow")
    api_quality  = _coerce(data.get("api_docs_quality"), QUALITY_VALUES, "poor")
    buildability = _coerce(data.get("buildability"), BUILD_VALUES, "unknown")

    raw_types = data.get("api_type") or []
    api_types = [t for t in raw_types if t in ("REST", "GraphQL", "gRPC", "WebSocket", "SDK-only")]

    confidence = float(data.get("confidence") or 0.3)
    confidence = max(0.0, min(1.0, confidence))   # clamp to [0, 1]

    # Docs URL: reject obviously invented values (must contain a dot and be >=8 chars)
    docs_url = (data.get("docs_url") or "").strip()
    if not docs_url or "." not in docs_url or len(docs_url) < 8:
        docs_url = app.hint_url

    result = AppResearch(
        id=app.id,
        name=app.name,
        category=app.category,
        one_liner=data.get("one_liner", ""),
        auth_methods=auth_methods,
        primary_auth=primary_auth,
        self_serve=self_serve,          # type: ignore[arg-type]
        self_serve_notes=data.get("self_serve_notes", ""),
        api_surface=api_surface,        # type: ignore[arg-type]
        api_type=api_types,
        api_docs_quality=api_quality,   # type: ignore[arg-type]
        has_mcp=bool(data.get("has_mcp", False)),
        mcp_notes=data.get("mcp_notes"),
        buildability=buildability,      # type: ignore[arg-type]
        blocker=data.get("blocker"),
        docs_url=docs_url,
        confidence=confidence,
        needs_human_review=confidence < 0.7,
    )

    logger.info(
        "  [%3d] %-35s  conf=%.1f  build=%-10s  review=%s",
        app.id, app.name, confidence, result.buildability,
        "YES" if result.needs_human_review else "no",
    )

    # Rate-limit pause — Groq free tier: ~30 req/min, each app uses ~4-8 calls
    # 3s gap between apps keeps us safely under the limit at MAX_WORKERS=1
    time.sleep(3)
    return result
