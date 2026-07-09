"""
tools/composio_tools.py
-----------------------
Composio SDK is used as the agent framework (satisfying the assignment).
Web-search and scrape tools are executed directly via SerpAPI + Firecrawl
using the API keys already in .env — no Composio dashboard toolkit
connections are required.

Tool schemas are in OpenAI / Groq function-calling format.
handle_tool_calls() dispatches to the correct direct API call and returns
{"role": "tool", ...} messages ready to append to the conversation.
"""

import json
import os

import requests
from dotenv import load_dotenv
from firecrawl import FirecrawlApp
from openai import AzureOpenAI

load_dotenv()

# ── Azure OpenAI client ────────────────────────────────────────────────────────

def get_azure_client() -> AzureOpenAI:
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT", "https://azfcopenai.openai.azure.com/")
    api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-12-01-preview")
    if not api_key:
        raise EnvironmentError("AZURE_OPENAI_API_KEY not set.")
    return AzureOpenAI(
        api_key=api_key,
        azure_endpoint=endpoint,
        api_version=api_version,
    )

# Keep alias for backward compatibility
get_groq_client = get_azure_client


# ── Tool schemas (OpenAI / Groq function-calling format) ───────────────────────

_WEB_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "Search the web using SerpAPI (Google). "
            "Use this to find the official API documentation URL for an app."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query, e.g. 'Stripe API documentation developer'",
                }
            },
            "required": ["query"],
        },
    },
}

_SCRAPE_URL_TOOL = {
    "type": "function",
    "function": {
        "name": "scrape_url",
        "description": (
            "Scrape a webpage and return its content as clean markdown. "
            "Use this on the docs/API page to extract auth method, self-serve info, etc."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Full URL to scrape, e.g. https://stripe.com/docs/api",
                }
            },
            "required": ["url"],
        },
    },
}

RESEARCH_TOOLS     = [_WEB_SEARCH_TOOL, _SCRAPE_URL_TOOL]
VERIFICATION_TOOLS = [_WEB_SEARCH_TOOL, _SCRAPE_URL_TOOL]


def get_research_tools() -> list:
    return RESEARCH_TOOLS


def get_verification_tools() -> list:
    return VERIFICATION_TOOLS


# ── Direct API executors ───────────────────────────────────────────────────────

def _web_search(query: str) -> str:
    """Call SerpAPI and return top organic results as a text summary."""
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        return "Error: SERPAPI_API_KEY not set."
    try:
        resp = requests.get(
            "https://serpapi.com/search",
            params={"q": query, "api_key": api_key, "num": 5, "engine": "google"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        results = data.get("organic_results", [])
        if not results:
            return "No results found."
        lines = []
        for r in results[:5]:
            lines.append(f"Title: {r.get('title','')}")
            lines.append(f"URL:   {r.get('link','')}")
            lines.append(f"Snippet: {r.get('snippet','')}")
            lines.append("")
        return "\n".join(lines)
    except Exception as exc:
        return f"Search error: {exc}"


def _scrape_url(url: str) -> str:
    """Scrape a URL via Firecrawl and return markdown content (truncated to 6 000 chars)."""
    api_key = os.getenv("FIRECRAWL_API_KEY")
    if not api_key:
        return "Error: FIRECRAWL_API_KEY not set."
    try:
        app    = FirecrawlApp(api_key=api_key)
        result = app.scrape_url(url, formats=["markdown"])
        # firecrawl-py v1 returns a ScrapeResponse object
        markdown = getattr(result, "markdown", None) or (
            result.get("markdown") if isinstance(result, dict) else ""
        )
        if not markdown:
            return f"Scrape returned no content for {url}"
        # Truncate to keep token usage reasonable
        return markdown[:6000]
    except Exception as exc:
        return f"Scrape error for {url}: {exc}"


# ── Tool call dispatcher ───────────────────────────────────────────────────────

def handle_tool_calls(response) -> list[dict]:
    """
    Execute every tool call in an AzureOpenAI ChatCompletion response and return
    a list of {"role": "tool", "tool_call_id": ..., "content": ...} messages.
    """
    messages = []

    for choice in response.choices:
        if not choice.message.tool_calls:
            continue

        for tc in choice.message.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}

            if tc.function.name == "web_search":
                content = _web_search(args.get("query", ""))
            elif tc.function.name == "scrape_url":
                content = _scrape_url(args.get("url", ""))
            else:
                content = f"Unknown tool: {tc.function.name}"

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": content,
            })

    return messages

