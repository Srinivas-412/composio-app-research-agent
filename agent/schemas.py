"""
Shared Pydantic schemas used across the entire pipeline.
"""

from __future__ import annotations
from typing import List, Literal, Optional
from pydantic import BaseModel, Field


# ── Input ──────────────────────────────────────────────────────────────────────

class AppInput(BaseModel):
    id: int
    name: str
    category: str
    hint_url: str


# ── Per-App Research Output ────────────────────────────────────────────────────

class AppResearch(BaseModel):
    # Identity
    id: int
    name: str
    category: str

    # What it does
    one_liner: str = Field(description="One-sentence description of what the app does")

    # Auth
    auth_methods: List[str] = Field(
        description="List of auth methods: OAuth2, API Key, Basic Auth, Bearer Token, Other"
    )
    primary_auth: str = Field(description="The single most common / primary auth method")

    # Access model
    self_serve: Literal["yes", "no", "partial"] = Field(
        description=(
            "yes = free/trial credentials available without approval; "
            "no = requires paid plan, admin approval, or partnership; "
            "partial = free tier exists but heavily limited"
        )
    )
    self_serve_notes: str = Field(description="Details about the access model (plan names, gates, etc.)")

    # API surface
    api_surface: Literal["broad", "medium", "narrow", "none"] = Field(
        description="broad=100+ endpoints; medium=20-100; narrow=<20; none=no public API"
    )
    api_type: List[str] = Field(description="REST, GraphQL, gRPC, WebSocket, SDK-only, etc.")
    api_docs_quality: Literal["excellent", "good", "poor", "none"] = Field(
        description="Quality / completeness of the public API docs"
    )

    # MCP
    has_mcp: bool = Field(description="Whether an official or well-known community MCP server exists")
    mcp_notes: Optional[str] = Field(default=None, description="Link or notes about the MCP server if it exists")

    # Buildability verdict
    buildability: Literal["ready", "possible", "blocked", "unknown"] = Field(
        description=(
            "ready = can build an agent toolkit today with no blockers; "
            "possible = buildable but with caveats; "
            "blocked = major blocker (no API, partner gate, etc.); "
            "unknown = insufficient data"
        )
    )
    blocker: Optional[str] = Field(default=None, description="Main reason if not 'ready'")

    # Evidence
    docs_url: str = Field(description="Primary docs/developer page URL used as evidence")

    # Quality signals
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="Agent's self-assessed confidence in these findings (0.0–1.0)"
    )
    needs_human_review: bool = Field(
        default=False,
        description="Flagged automatically when confidence < 0.7 or data is ambiguous"
    )

    # Verification pass
    verified: bool = Field(default=False)
    verification_notes: Optional[str] = Field(default=None)


# ── Pattern Analysis Output ────────────────────────────────────────────────────

class AuthDistribution(BaseModel):
    method: str
    count: int
    percentage: float
    top_categories: List[str]


class CategoryInsight(BaseModel):
    category: str
    self_serve_rate: float       # 0.0–1.0
    dominant_auth: str
    buildability_ready_count: int
    total_count: int
    avg_confidence: float


class Cluster(BaseModel):
    name: str
    description: str
    app_ids: List[int]
    key_finding: str


class PatternAnalysis(BaseModel):
    headline_findings: List[str] = Field(description="Top 3 one-line pattern findings")
    auth_distribution: List[AuthDistribution]
    category_insights: List[CategoryInsight]
    clusters: List[Cluster]
    easy_wins: List[int]         # app IDs: self-serve + REST + no MCP yet
    needs_outreach: List[int]    # app IDs: gated / no public API
    mcp_adoption_rate: float
    overall_self_serve_rate: float
    most_common_blocker: str
    raw_summary: str             # Full LLM narrative


# ── Verification Record ────────────────────────────────────────────────────────

class HumanCheckResult(BaseModel):
    app_id: int
    app_name: str
    field_checked: str
    agent_answer: str
    correct_answer: str
    was_correct: bool
    notes: str


class VerificationReport(BaseModel):
    sample_size: int
    accuracy_before: float
    accuracy_after: float
    human_checks: List[HumanCheckResult]
    common_error_types: List[str]
