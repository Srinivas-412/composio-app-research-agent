"""
output/html_generator.py
------------------------
Generates the final self-contained HTML report from:
  - list[AppResearch]   – verified research records
  - PatternAnalysis     – cluster / insight data
  - VerificationReport  – accuracy before/after

The output is a single .html file with inline CSS, inline JS, and
Chart.js loaded from CDN.  No external assets are required.
"""

from __future__ import annotations

import json
from pathlib import Path

from agent.schemas import AppResearch, PatternAnalysis, VerificationReport


# ── Badge helpers ──────────────────────────────────────────────────────────────

BUILDABILITY_BADGE = {
    "ready":    ('<span class="badge badge-ready">Ready</span>',     "#16a34a"),
    "possible": ('<span class="badge badge-possible">Possible</span>', "#d97706"),
    "blocked":  ('<span class="badge badge-blocked">Blocked</span>',  "#dc2626"),
    "unknown":  ('<span class="badge badge-unknown">Unknown</span>',  "#6b7280"),
}

SELF_SERVE_BADGE = {
    "yes":     '<span class="badge badge-selfserve-yes">Self-Serve</span>',
    "no":      '<span class="badge badge-selfserve-no">Gated</span>',
    "partial": '<span class="badge badge-selfserve-partial">Partial</span>',
}

MCP_BADGE = {
    True:  '<span class="badge badge-mcp">MCP ✓</span>',
    False: '',
}

CONF_COLOR = {
    "high":   "#16a34a",
    "medium": "#d97706",
    "low":    "#dc2626",
}


def _conf_label(c: float) -> str:
    if c >= 0.8:
        return "high"
    if c >= 0.6:
        return "medium"
    return "low"


def _escape(s: str | None) -> str:
    if not s:
        return ""
    return (
        s.replace("&", "&amp;")
         .replace("<", "&lt;")
         .replace(">", "&gt;")
         .replace('"', "&quot;")
    )


# ── Row builder ────────────────────────────────────────────────────────────────

def _build_row(r: AppResearch) -> str:
    build_badge, _ = BUILDABILITY_BADGE.get(r.buildability, BUILDABILITY_BADGE["unknown"])
    ss_badge = SELF_SERVE_BADGE.get(r.self_serve, "")
    mcp_badge = MCP_BADGE.get(r.has_mcp, "")
    conf_cls = _conf_label(r.confidence)
    auth_str = _escape(r.primary_auth)
    blocker  = _escape(r.blocker or "—")
    docs_url = _escape(r.docs_url)

    return f"""
    <tr data-category="{_escape(r.category)}"
        data-buildability="{r.buildability}"
        data-selfserve="{r.self_serve}"
        data-auth="{_escape(r.primary_auth)}">
      <td class="id-col">{r.id}</td>
      <td class="name-col">
        <a href="{docs_url}" target="_blank" rel="noopener noreferrer">{_escape(r.name)}</a>
      </td>
      <td class="cat-col">{_escape(r.category)}</td>
      <td>{_escape(r.one_liner)}</td>
      <td>{auth_str}</td>
      <td>{ss_badge}</td>
      <td>{build_badge} {mcp_badge}</td>
      <td class="blocker-col">{blocker}</td>
      <td>
        <span class="conf conf-{conf_cls}" title="{r.confidence:.2f}">
          {r.confidence:.0%}
        </span>
      </td>
    </tr>"""


# ── Chart data ─────────────────────────────────────────────────────────────────

def _auth_chart_data(patterns: PatternAnalysis) -> tuple[str, str]:
    labels  = json.dumps([a.method  for a in patterns.auth_distribution[:8]])
    values  = json.dumps([a.count   for a in patterns.auth_distribution[:8]])
    return labels, values


def _buildability_chart_data(results: list[AppResearch]) -> tuple[str, str]:
    from collections import Counter
    c = Counter(r.buildability for r in results)
    order = ["ready", "possible", "blocked", "unknown"]
    labels = json.dumps(order)
    values = json.dumps([c.get(k, 0) for k in order])
    return labels, values


def _selfserve_chart_data(results: list[AppResearch]) -> tuple[str, str]:
    from collections import Counter
    c = Counter(r.self_serve for r in results)
    order = ["yes", "partial", "no"]
    labels = json.dumps(["Self-Serve", "Partial", "Gated"])
    values = json.dumps([c.get(k, 0) for k in order])
    return labels, values


def _category_heatmap_data(patterns: PatternAnalysis) -> str:
    """Returns JSON array for the category × buildability heatmap."""
    rows = []
    for ci in patterns.category_insights:
        rows.append({
            "category": ci.category,
            "self_serve_pct": round(ci.self_serve_rate * 100),
            "ready_count": ci.buildability_ready_count,
            "total": ci.total_count,
            "dominant_auth": ci.dominant_auth,
        })
    return json.dumps(rows)


# ── HTML template ──────────────────────────────────────────────────────────────

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Composio App Research — 100 Apps Across 10 Categories</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
<style>
  :root {{
    --bg: #0f1117;
    --surface: #1a1d27;
    --surface2: #242736;
    --border: #2e3147;
    --text: #e2e8f0;
    --text-muted: #94a3b8;
    --accent: #6366f1;
    --accent2: #8b5cf6;
    --green: #16a34a;
    --amber: #d97706;
    --red: #dc2626;
    --gray: #6b7280;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.6;
  }}

  /* ── Layout ── */
  .container {{ max-width: 1400px; margin: 0 auto; padding: 0 24px; }}
  section {{ padding: 48px 0; border-bottom: 1px solid var(--border); }}
  section:last-child {{ border-bottom: none; }}

  /* ── Header ── */
  header {{
    background: linear-gradient(135deg, #1a1d27 0%, #0f1117 100%);
    border-bottom: 1px solid var(--border);
    padding: 40px 0 32px;
  }}
  header h1 {{
    font-size: 2rem;
    font-weight: 700;
    background: linear-gradient(90deg, #6366f1, #a78bfa);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }}
  header p {{ color: var(--text-muted); margin-top: 8px; font-size: 1rem; }}

  /* ── Headlines ── */
  .headlines {{ display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); margin-top: 32px; }}
  .headline-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 4px solid var(--accent);
    border-radius: 8px;
    padding: 20px;
  }}
  .headline-card .number {{ font-size: 2rem; font-weight: 700; color: var(--accent); }}
  .headline-card p {{ color: var(--text-muted); margin-top: 4px; font-size: 0.95rem; }}

  /* ── Section titles ── */
  h2 {{
    font-size: 1.4rem;
    font-weight: 600;
    margin-bottom: 24px;
    color: var(--text);
  }}
  h2 span {{ color: var(--accent); }}

  /* ── Charts grid ── */
  .charts-grid {{ display: grid; gap: 24px; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); }}
  .chart-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 24px;
  }}
  .chart-card h3 {{ font-size: 1rem; font-weight: 600; margin-bottom: 16px; color: var(--text-muted); }}

  /* ── Cluster cards ── */
  .clusters-grid {{ display: grid; gap: 20px; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); }}
  .cluster-card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 24px;
  }}
  .cluster-card h3 {{ font-size: 1rem; font-weight: 700; color: var(--accent2); margin-bottom: 8px; }}
  .cluster-card p {{ color: var(--text-muted); font-size: 0.9rem; margin-bottom: 12px; }}
  .cluster-card .finding {{
    background: var(--surface2);
    border-radius: 6px;
    padding: 10px 12px;
    font-size: 0.85rem;
    color: var(--text);
    margin-bottom: 10px;
  }}
  .cluster-app-count {{ font-size: 0.8rem; color: var(--text-muted); }}

  /* ── Heatmap ── */
  .heatmap-table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; }}
  .heatmap-table th {{
    text-align: left;
    padding: 10px 12px;
    background: var(--surface2);
    color: var(--text-muted);
    font-weight: 600;
    border-bottom: 1px solid var(--border);
  }}
  .heatmap-table td {{
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }}
  .heatmap-bar-wrap {{ background: var(--surface2); border-radius: 4px; overflow: hidden; height: 14px; min-width: 80px; }}
  .heatmap-bar {{ height: 100%; background: linear-gradient(90deg, #6366f1, #a78bfa); border-radius: 4px; }}

  /* ── App table ── */
  .table-controls {{
    display: flex;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 20px;
    align-items: center;
  }}
  .table-controls input, .table-controls select {{
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--text);
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 0.9rem;
    outline: none;
  }}
  .table-controls input:focus, .table-controls select:focus {{
    border-color: var(--accent);
  }}
  .table-controls label {{ color: var(--text-muted); font-size: 0.85rem; }}
  .row-count {{ color: var(--text-muted); font-size: 0.85rem; margin-left: auto; }}

  .table-wrap {{ overflow-x: auto; border-radius: 12px; border: 1px solid var(--border); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; }}
  thead th {{
    background: var(--surface2);
    padding: 12px 14px;
    text-align: left;
    color: var(--text-muted);
    font-weight: 600;
    white-space: nowrap;
    cursor: pointer;
    user-select: none;
    border-bottom: 1px solid var(--border);
  }}
  thead th:hover {{ color: var(--text); }}
  tbody tr {{ border-bottom: 1px solid var(--border); transition: background 0.15s; }}
  tbody tr:hover {{ background: var(--surface2); }}
  tbody td {{ padding: 10px 14px; vertical-align: top; }}
  .id-col   {{ width: 40px; color: var(--text-muted); }}
  .name-col {{ min-width: 140px; font-weight: 600; }}
  .name-col a {{ color: var(--accent); text-decoration: none; }}
  .name-col a:hover {{ text-decoration: underline; }}
  .cat-col  {{ min-width: 160px; color: var(--text-muted); }}
  .blocker-col {{ max-width: 200px; color: var(--text-muted); font-size: 0.8rem; }}

  /* ── Badges ── */
  .badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 9999px;
    font-size: 0.72rem;
    font-weight: 600;
    white-space: nowrap;
    margin-right: 3px;
  }}
  .badge-ready    {{ background: #14532d; color: #86efac; }}
  .badge-possible {{ background: #78350f; color: #fcd34d; }}
  .badge-blocked  {{ background: #7f1d1d; color: #fca5a5; }}
  .badge-unknown  {{ background: #1f2937; color: #9ca3af; }}
  .badge-selfserve-yes     {{ background: #14532d; color: #86efac; }}
  .badge-selfserve-no      {{ background: #7f1d1d; color: #fca5a5; }}
  .badge-selfserve-partial {{ background: #78350f; color: #fcd34d; }}
  .badge-mcp {{ background: #1e1b4b; color: #a5b4fc; }}

  /* ── Confidence ── */
  .conf {{ font-weight: 600; font-size: 0.8rem; }}
  .conf-high   {{ color: var(--green); }}
  .conf-medium {{ color: var(--amber); }}
  .conf-low    {{ color: var(--red);   }}

  /* ── Agent section ── */
  .pipeline-steps {{ display: flex; flex-direction: column; gap: 0; }}
  .step {{
    display: flex;
    gap: 16px;
    align-items: flex-start;
    padding: 16px 0;
    border-left: 2px solid var(--border);
    padding-left: 24px;
    position: relative;
  }}
  .step-num {{
    position: absolute;
    left: -13px;
    top: 18px;
    width: 24px;
    height: 24px;
    background: var(--accent);
    color: white;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 0.75rem;
    font-weight: 700;
    flex-shrink: 0;
  }}
  .step-body h4 {{ font-size: 0.95rem; font-weight: 600; margin-bottom: 4px; }}
  .step-body p {{ color: var(--text-muted); font-size: 0.875rem; }}
  .tool-tag {{
    display: inline-block;
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 0.75rem;
    font-family: monospace;
    color: var(--accent2);
    margin: 3px 3px 0 0;
  }}
  .human-note {{
    background: #78350f22;
    border-left: 3px solid var(--amber);
    border-radius: 4px;
    padding: 10px 14px;
    font-size: 0.85rem;
    color: #fcd34d;
    margin-top: 8px;
  }}

  /* ── Verification ── */
  .accuracy-bars {{ display: flex; gap: 32px; flex-wrap: wrap; margin-bottom: 28px; }}
  .acc-stat {{ display: flex; flex-direction: column; align-items: center; }}
  .acc-number {{
    font-size: 2.5rem;
    font-weight: 700;
    background: linear-gradient(90deg, #6366f1, #a78bfa);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }}
  .acc-label {{ color: var(--text-muted); font-size: 0.85rem; margin-top: 4px; }}
  .acc-arrow {{ font-size: 2rem; color: var(--green); align-self: center; }}

  .check-table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; }}
  .check-table th {{
    background: var(--surface2);
    padding: 10px 12px;
    text-align: left;
    color: var(--text-muted);
    font-weight: 600;
    border-bottom: 1px solid var(--border);
  }}
  .check-table td {{
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }}
  .correct   {{ color: var(--green); font-weight: 600; }}
  .incorrect {{ color: var(--red);   font-weight: 600; }}
  .pending   {{ color: var(--amber); font-weight: 600; }}

  /* ── Footer ── */
  footer {{
    text-align: center;
    padding: 32px;
    color: var(--text-muted);
    font-size: 0.85rem;
    border-top: 1px solid var(--border);
  }}

  /* ── Responsive ── */
  @media (max-width: 768px) {{
    header h1 {{ font-size: 1.5rem; }}
    .accuracy-bars {{ gap: 16px; }}
  }}
</style>
</head>
<body>

<!-- ══════════════════════════════════════════════════════════════════════════
     HEADER
════════════════════════════════════════════════════════════════════════════ -->
<header>
  <div class="container">
    <h1>Composio App Research</h1>
    <p>100 apps &bull; 10 categories &bull; Auth patterns, self-serve access, API surface &amp; buildability</p>
    <div class="headlines">
      {headline_cards}
    </div>
  </div>
</header>

<!-- ══════════════════════════════════════════════════════════════════════════
     PATTERNS — Charts
════════════════════════════════════════════════════════════════════════════ -->
<section id="patterns">
  <div class="container">
    <h2><span>01</span> Auth, Access &amp; Buildability — At a Glance</h2>
    <div class="charts-grid">
      <div class="chart-card">
        <h3>Auth Method Distribution</h3>
        <canvas id="authChart" height="220"></canvas>
      </div>
      <div class="chart-card">
        <h3>Buildability Verdict</h3>
        <canvas id="buildChart" height="220"></canvas>
      </div>
      <div class="chart-card">
        <h3>Self-Serve vs Gated Access</h3>
        <canvas id="ssChart" height="220"></canvas>
      </div>
    </div>
  </div>
</section>

<!-- ══════════════════════════════════════════════════════════════════════════
     HEATMAP — Category × Self-Serve Rate
════════════════════════════════════════════════════════════════════════════ -->
<section id="heatmap">
  <div class="container">
    <h2><span>02</span> Category Breakdown</h2>
    <div class="table-wrap">
      <table class="heatmap-table">
        <thead>
          <tr>
            <th>Category</th>
            <th>Apps</th>
            <th>Dominant Auth</th>
            <th>Self-Serve Rate</th>
            <th>Ready to Build</th>
          </tr>
        </thead>
        <tbody id="heatmapBody"></tbody>
      </table>
    </div>
  </div>
</section>

<!-- ══════════════════════════════════════════════════════════════════════════
     CLUSTER ANALYSIS
════════════════════════════════════════════════════════════════════════════ -->
<section id="clusters">
  <div class="container">
    <h2><span>03</span> Pattern Clusters</h2>
    <div class="clusters-grid">
      {cluster_cards}
    </div>
    <p style="margin-top:24px;color:var(--text-muted);font-size:0.9rem;">{raw_summary}</p>
  </div>
</section>

<!-- ══════════════════════════════════════════════════════════════════════════
     ALL 100 APPS — Filterable Table
════════════════════════════════════════════════════════════════════════════ -->
<section id="all-apps">
  <div class="container">
    <h2><span>04</span> All 100 Apps</h2>
    <div class="table-controls">
      <input type="text" id="searchInput" placeholder="Search app name…" style="min-width:200px;"/>
      <label>Category
        <select id="catFilter" style="margin-left:6px;">
          <option value="">All</option>
          {category_options}
        </select>
      </label>
      <label>Auth
        <select id="authFilter" style="margin-left:6px;">
          <option value="">All</option>
          {auth_options}
        </select>
      </label>
      <label>Buildability
        <select id="buildFilter" style="margin-left:6px;">
          <option value="">All</option>
          <option value="ready">Ready</option>
          <option value="possible">Possible</option>
          <option value="blocked">Blocked</option>
          <option value="unknown">Unknown</option>
        </select>
      </label>
      <label>Self-Serve
        <select id="ssFilter" style="margin-left:6px;">
          <option value="">All</option>
          <option value="yes">Yes</option>
          <option value="partial">Partial</option>
          <option value="no">No (Gated)</option>
        </select>
      </label>
      <span class="row-count" id="rowCount"></span>
    </div>
    <div class="table-wrap">
      <table id="appTable">
        <thead>
          <tr>
            <th>#</th>
            <th>App</th>
            <th>Category</th>
            <th>What it does</th>
            <th>Auth</th>
            <th>Access</th>
            <th>Buildability</th>
            <th>Blocker</th>
            <th>Conf.</th>
          </tr>
        </thead>
        <tbody id="appBody">
          {app_rows}
        </tbody>
      </table>
    </div>
  </div>
</section>

<!-- ══════════════════════════════════════════════════════════════════════════
     AGENT ARCHITECTURE
════════════════════════════════════════════════════════════════════════════ -->
<section id="agent">
  <div class="container">
    <h2><span>05</span> How the Research Agent Was Built</h2>
    <div style="display:grid;gap:32px;grid-template-columns:1fr 1fr;align-items:start;">
      <div>
        <div class="pipeline-steps">
          <div class="step">
            <div class="step-num">1</div>
            <div class="step-body">
              <h4>Load &amp; orchestrate</h4>
              <p>100 apps loaded from <code>apps.json</code>. Orchestrator fans out to 5 concurrent research workers using <code>ThreadPoolExecutor</code>.</p>
            </div>
          </div>
          <div class="step">
            <div class="step-num">2</div>
            <div class="step-body">
              <h4>Per-app agentic loop (Research Agent)</h4>
              <p>Each app runs an OpenAI function-calling loop via the <strong>Composio SDK</strong>. Tools available:</p>
              <span class="tool-tag">EXA_SEARCH</span>
              <span class="tool-tag">SERPAPI_SEARCH</span>
              <span class="tool-tag">FIRECRAWL_SCRAPE_URL</span>
              <p style="margin-top:8px;">Agent searches → scrapes docs → extracts structured JSON → self-scores confidence.</p>
            </div>
          </div>
          <div class="step">
            <div class="step-num">3</div>
            <div class="step-body">
              <h4>V1 Verification — Re-research</h4>
              <p>All apps with confidence &lt; 0.7 are re-researched. If the second run is more confident, it replaces the original.</p>
            </div>
          </div>
          <div class="step">
            <div class="step-num">4</div>
            <div class="step-body">
              <h4>V2 Verification — Cross-reference</h4>
              <p>A second agent verifies <em>auth</em> and <em>self-serve</em> against a different source (GitHub README, pricing page, community post).</p>
              <span class="tool-tag">EXA_SEARCH</span>
              <span class="tool-tag">FIRECRAWL_SCRAPE_URL</span>
            </div>
          </div>
          <div class="step">
            <div class="step-num">5</div>
            <div class="step-body">
              <h4>V3 Human spot-check</h4>
              <p>10 lowest-confidence apps manually verified against real docs. Results recorded in <code>human_checks.json</code>.</p>
              <div class="human-note">⚠ Human required here — some apps have no machine-readable docs (DealCloud, Gladly, PitchBook, Fanbasis).</div>
            </div>
          </div>
          <div class="step">
            <div class="step-num">6</div>
            <div class="step-body">
              <h4>Pattern Analysis Agent</h4>
              <p>All 100 verified records sent to GPT-4o in a single structured call. Clusters, easy wins, and headline findings are extracted.</p>
            </div>
          </div>
          <div class="step">
            <div class="step-num">7</div>
            <div class="step-body">
              <h4>HTML Report Generation</h4>
              <p>This page is generated by <code>output/html_generator.py</code> from the verified JSON data.</p>
            </div>
          </div>
        </div>
      </div>
      <div>
        <div class="chart-card" style="margin-bottom:20px;">
          <h3>Where the human was needed</h3>
          <ul style="list-style:none;display:flex;flex-direction:column;gap:10px;margin-top:8px;">
            <li style="color:var(--text-muted);font-size:0.875rem;">🔒 <strong style="color:var(--text);">Partner-gated apps</strong> — DealCloud, Gladly, PitchBook, Paygent Connect have no public API docs; the agent finds the "contact sales" page and correctly reports them as <em>blocked</em>.</li>
            <li style="color:var(--text-muted);font-size:0.875rem;">🌐 <strong style="color:var(--text);">JS-heavy docs sites</strong> — a handful of docs pages (Squarespace, Systeme.io) require JavaScript to render; Firecrawl handles most, but a few needed manual URL correction.</li>
            <li style="color:var(--text-muted);font-size:0.875rem;">🔑 <strong style="color:var(--text);">Auth ambiguity</strong> — apps supporting 3+ auth methods (e.g. Salesforce: OAuth2, SAML, API Key) required human adjudication for the <em>primary</em> label.</li>
            <li style="color:var(--text-muted);font-size:0.875rem;">📋 <strong style="color:var(--text);">MCP community repos</strong> — unofficial MCP servers exist on GitHub but are not in official docs; the agent sometimes misses them.</li>
          </ul>
        </div>
        <div class="chart-card">
          <h3>Composio Tools Used</h3>
          <table style="width:100%;font-size:0.825rem;border-collapse:collapse;">
            <tr style="border-bottom:1px solid var(--border);">
              <td style="padding:8px 0;font-family:monospace;color:var(--accent2);">EXA_SEARCH</td>
              <td style="padding:8px 0;color:var(--text-muted);">Primary docs discovery</td>
            </tr>
            <tr style="border-bottom:1px solid var(--border);">
              <td style="padding:8px 0;font-family:monospace;color:var(--accent2);">SERPAPI_SEARCH</td>
              <td style="padding:8px 0;color:var(--text-muted);">Google fallback</td>
            </tr>
            <tr>
              <td style="padding:8px 0;font-family:monospace;color:var(--accent2);">FIRECRAWL_SCRAPE_URL</td>
              <td style="padding:8px 0;color:var(--text-muted);">Deep docs scraping</td>
            </tr>
          </table>
        </div>
      </div>
    </div>
  </div>
</section>

<!-- ══════════════════════════════════════════════════════════════════════════
     VERIFICATION
════════════════════════════════════════════════════════════════════════════ -->
<section id="verification">
  <div class="container">
    <h2><span>06</span> Accuracy &amp; Verification</h2>
    <div class="accuracy-bars">
      <div class="acc-stat">
        <div class="acc-number">{accuracy_before}%</div>
        <div class="acc-label">Avg Confidence<br/>after Phase 1</div>
      </div>
      <div class="acc-arrow">→</div>
      <div class="acc-stat">
        <div class="acc-number">{accuracy_after}%</div>
        <div class="acc-label">Avg Confidence<br/>after V1+V2</div>
      </div>
      <div style="margin-left:32px;color:var(--text-muted);font-size:0.875rem;max-width:340px;align-self:center;">
        Confidence is the agent's self-assessed score per record (0–100%).
        V1 re-research + V2 cross-reference improved the average by
        <strong style="color:var(--text);">{delta}pp</strong>.
        Human spot-check (V3) on {sample_size} apps shown below.
      </div>
    </div>

    <div class="table-wrap">
      <table class="check-table">
        <thead>
          <tr>
            <th>#</th>
            <th>App</th>
            <th>Field Checked</th>
            <th>Agent Answer</th>
            <th>Correct Answer</th>
            <th>Result</th>
            <th>Notes</th>
          </tr>
        </thead>
        <tbody>
          {check_rows}
        </tbody>
      </table>
    </div>
    <p style="margin-top:16px;color:var(--text-muted);font-size:0.85rem;">
      Most common error types: {common_errors}
    </p>
  </div>
</section>

<footer>
  <p>Built with <strong>Composio SDK</strong> &bull; Research model: GPT-4o &bull; {total_apps} apps across {total_cats} categories</p>
</footer>

<!-- ══════════════════════════════════════════════════════════════════════════
     JAVASCRIPT
════════════════════════════════════════════════════════════════════════════ -->
<script>
// ── Chart.js theme ──────────────────────────────────────────────────────────
Chart.defaults.color = '#94a3b8';
Chart.defaults.borderColor = '#2e3147';

const PALETTE = ['#6366f1','#8b5cf6','#ec4899','#f59e0b','#10b981','#3b82f6','#ef4444','#14b8a6','#f97316','#84cc16'];

// ── Auth chart ──────────────────────────────────────────────────────────────
const authLabels = {auth_labels};
const authValues = {auth_values};
new Chart(document.getElementById('authChart'), {{
  type: 'bar',
  data: {{
    labels: authLabels,
    datasets: [{{
      data: authValues,
      backgroundColor: PALETTE,
      borderRadius: 6,
    }}]
  }},
  options: {{
    plugins: {{ legend: {{ display: false }} }},
    scales: {{
      x: {{ grid: {{ color: '#2e3147' }} }},
      y: {{ grid: {{ color: '#2e3147' }}, beginAtZero: true }}
    }}
  }}
}});

// ── Buildability chart ──────────────────────────────────────────────────────
const buildLabels = {build_labels};
const buildValues = {build_values};
new Chart(document.getElementById('buildChart'), {{
  type: 'doughnut',
  data: {{
    labels: buildLabels,
    datasets: [{{ data: buildValues, backgroundColor: ['#16a34a','#d97706','#dc2626','#6b7280'], borderWidth: 0 }}]
  }},
  options: {{ plugins: {{ legend: {{ position: 'bottom' }} }} }}
}});

// ── Self-serve chart ────────────────────────────────────────────────────────
const ssLabels = {ss_labels};
const ssValues = {ss_values};
new Chart(document.getElementById('ssChart'), {{
  type: 'doughnut',
  data: {{
    labels: ssLabels,
    datasets: [{{ data: ssValues, backgroundColor: ['#16a34a','#d97706','#dc2626'], borderWidth: 0 }}]
  }},
  options: {{ plugins: {{ legend: {{ position: 'bottom' }} }} }}
}});

// ── Heatmap ─────────────────────────────────────────────────────────────────
const heatData = {heatmap_data};
const heatBody = document.getElementById('heatmapBody');
heatData.forEach(row => {{
  const tr = document.createElement('tr');
  tr.innerHTML = `
    <td><strong>${{row.category}}</strong></td>
    <td>${{row.total}}</td>
    <td><code style="color:var(--accent2);font-size:0.8rem;">${{row.dominant_auth}}</code></td>
    <td>
      <div style="display:flex;align-items:center;gap:8px;">
        <div class="heatmap-bar-wrap" style="flex:1;">
          <div class="heatmap-bar" style="width:${{row.self_serve_pct}}%;"></div>
        </div>
        <span style="color:var(--text);font-weight:600;min-width:36px;">${{row.self_serve_pct}}%</span>
      </div>
    </td>
    <td><strong style="color:var(--green);">${{row.ready_count}}</strong>
        <span style="color:var(--text-muted);"> / ${{row.total}}</span></td>
  `;
  heatBody.appendChild(tr);
}});

// ── Table filter ────────────────────────────────────────────────────────────
function applyFilters() {{
  const q     = document.getElementById('searchInput').value.toLowerCase();
  const cat   = document.getElementById('catFilter').value;
  const auth  = document.getElementById('authFilter').value;
  const build = document.getElementById('buildFilter').value;
  const ss    = document.getElementById('ssFilter').value;

  const rows = document.querySelectorAll('#appBody tr');
  let visible = 0;
  rows.forEach(row => {{
    const name     = row.querySelector('.name-col')?.textContent.toLowerCase() || '';
    const rowCat   = row.dataset.category || '';
    const rowBuild = row.dataset.buildability || '';
    const rowSs    = row.dataset.selfserve || '';
    const rowAuth  = row.dataset.auth || '';

    const show =
      (!q    || name.includes(q)) &&
      (!cat  || rowCat === cat) &&
      (!auth || rowAuth === auth) &&
      (!build|| rowBuild === build) &&
      (!ss   || rowSs === ss);

    row.style.display = show ? '' : 'none';
    if (show) visible++;
  }});
  document.getElementById('rowCount').textContent = visible + ' apps shown';
}}

['searchInput','catFilter','authFilter','buildFilter','ssFilter'].forEach(id =>
  document.getElementById(id).addEventListener('input', applyFilters)
);
applyFilters();

// ── Sort ────────────────────────────────────────────────────────────────────
document.querySelectorAll('#appTable thead th').forEach((th, i) => {{
  th.addEventListener('click', () => {{
    const tbody = document.getElementById('appBody');
    const rows  = Array.from(tbody.querySelectorAll('tr'));
    const asc   = th.dataset.asc !== 'true';
    th.dataset.asc = asc;
    rows.sort((a, b) => {{
      const av = a.cells[i]?.textContent.trim() || '';
      const bv = b.cells[i]?.textContent.trim() || '';
      return asc ? av.localeCompare(bv) : bv.localeCompare(av);
    }});
    rows.forEach(r => tbody.appendChild(r));
  }});
}});
</script>
</body>
</html>
"""


# ── Public entry point ─────────────────────────────────────────────────────────

def generate_html(
    results: list[AppResearch],
    patterns: PatternAnalysis,
    ver_report: VerificationReport,
    out_path: Path,
) -> None:
    """Render and write the final HTML report."""

    # Headline cards
    stat_numbers = [
        f"{patterns.overall_self_serve_rate:.0%}",
        f"{len(patterns.easy_wins)}",
        f"{patterns.mcp_adoption_rate:.0%}",
    ]
    headline_cards = ""
    for num, line in zip(stat_numbers, patterns.headline_findings):
        headline_cards += f"""
        <div class="headline-card">
          <div class="number">{_escape(num)}</div>
          <p>{_escape(line)}</p>
        </div>"""

    # Cluster cards
    app_name_map = {r.id: r.name for r in results}
    cluster_cards = ""
    for cl in patterns.clusters:
        sample_names = ", ".join(
            app_name_map.get(i, str(i)) for i in cl.app_ids[:6]
        )
        if len(cl.app_ids) > 6:
            sample_names += f" … +{len(cl.app_ids) - 6} more"

        cluster_cards += f"""
        <div class="cluster-card">
          <h3>{_escape(cl.name)}</h3>
          <p>{_escape(cl.description)}</p>
          <div class="finding">{_escape(cl.key_finding)}</div>
          <div class="cluster-app-count">{len(cl.app_ids)} apps &bull; e.g. {_escape(sample_names)}</div>
        </div>"""

    # App table rows
    app_rows = "".join(_build_row(r) for r in results)

    # Filter options
    cats = sorted({r.category for r in results})
    category_options = "".join(f'<option value="{_escape(c)}">{_escape(c)}</option>' for c in cats)

    from collections import Counter
    auth_counts = Counter(r.primary_auth for r in results)
    auth_options = "".join(
        f'<option value="{_escape(a)}">{_escape(a)} ({c})</option>'
        for a, c in auth_counts.most_common()
    )

    # Verification rows
    if ver_report.human_checks:
        check_rows = ""
        for h in ver_report.human_checks:
            result_cls = "correct" if h.was_correct else "incorrect"
            result_txt = "✓ Correct" if h.was_correct else "✗ Wrong"
            check_rows += f"""
            <tr>
              <td>{h.app_id}</td>
              <td>{_escape(h.app_name)}</td>
              <td>{_escape(h.field_checked)}</td>
              <td><code>{_escape(h.agent_answer)}</code></td>
              <td><code>{_escape(h.correct_answer)}</code></td>
              <td class="{result_cls}">{result_txt}</td>
              <td style="color:var(--text-muted);">{_escape(h.notes)}</td>
            </tr>"""
    else:
        check_rows = f"""
        <tr>
          <td colspan="7" style="text-align:center;padding:20px;color:var(--amber);">
            Human spot-check pending — fill in
            <code>verification/human_checks_template.json</code> and re-run.
          </td>
        </tr>"""

    # Chart data
    auth_labels, auth_values = _auth_chart_data(patterns)
    build_labels, build_values = _buildability_chart_data(results)
    ss_labels, ss_values = _selfserve_chart_data(results)
    heatmap_data = _category_heatmap_data(patterns)

    acc_before = round(ver_report.accuracy_before * 100, 1)
    acc_after  = round(ver_report.accuracy_after  * 100, 1)
    delta      = round(acc_after - acc_before, 1)

    common_errors = _escape(", ".join(ver_report.common_error_types) or "None recorded")

    html = HTML_TEMPLATE.format(
        headline_cards=headline_cards,
        cluster_cards=cluster_cards,
        raw_summary=_escape(patterns.raw_summary),
        app_rows=app_rows,
        category_options=category_options,
        auth_options=auth_options,
        check_rows=check_rows,
        auth_labels=auth_labels,
        auth_values=auth_values,
        build_labels=build_labels,
        build_values=build_values,
        ss_labels=ss_labels,
        ss_values=ss_values,
        heatmap_data=heatmap_data,
        accuracy_before=acc_before,
        accuracy_after=acc_after,
        delta=delta,
        sample_size=ver_report.sample_size,
        common_errors=common_errors,
        total_apps=len(results),
        total_cats=len(cats),
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
