# Composio App Research Agent

Research pipeline that uses the **Composio SDK** to autonomously investigate 100 apps across 10 categories — capturing auth methods, self-serve access, API surface, MCP availability, and buildability verdict — then generates a single self-contained HTML report.

---

## Architecture

```
apps.json (100 apps)
       │
       ▼
Orchestrator  ──parallel──▶  Research Agent  (per app)
       │                          │
       │              Composio tools: EXA_SEARCH
       │                          │  SERPAPI_SEARCH
       │                          │  FIRECRAWL_SCRAPE_URL
       │                          │
       │                    Structured JSON extraction (GPT-4o)
       │                          │
       ▼                          ▼
 raw_results.json ◀──────────────┘
       │
       ▼
Verification Agent
  ├── V1: Re-research (confidence < 0.7)
  └── V2: Cross-reference auth + self_serve
       │
       ▼
 verified_results.json
       │
       ├──▶ Pattern Analysis Agent (GPT-4o)
       │          │
       │          ▼
       │    PatternAnalysis (clusters, easy wins, headlines)
       │
       └──▶ HTML Generator
                  │
                  ▼
            output/report.html  ◀─── DELIVERABLE
```

---

## Setup

### 1. Clone & install

```bash
git clone <your-repo-url>
cd composio-app-research

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Set API keys

```bash
cp .env.example .env
# Edit .env and fill in:
#   OPENAI_API_KEY     – your OpenAI key (GPT-4o access required)
#   COMPOSIO_API_KEY   – your Composio account key
#   FIRECRAWL_API_KEY  – from firecrawl.dev
#   SERPAPI_API_KEY    – from serpapi.com (free tier works)
```

### 3. Enable Composio integrations

In your [Composio dashboard](https://app.composio.dev):

- Enable **Exa** integration (add your Exa API key)
- Enable **SerpAPI** integration (add your SerpAPI key)
- Enable **Firecrawl** integration (add your Firecrawl key)

---

## Running the pipeline

```bash
# Full run (all 4 phases)
python -m agent.orchestrator

# Force re-run even if cached results exist
python -m agent.orchestrator --force
```

The pipeline is **resumable** — if `data/raw_results.json` exists it is
loaded from disk, skipping Phase 1. Same for `data/verified_results.json`.

### Expected runtime

| Phase                                    | Time       |
| ---------------------------------------- | ---------- |
| Phase 1 – Research (100 apps, 5 workers) | ~25–40 min |
| Phase 2 – V1+V2 Verification             | ~10–20 min |
| Phase 3 – Pattern Analysis               | ~1 min     |
| Phase 4 – HTML Generation                | <5 sec     |

---

## Output files

| File                                      | Description                                  |
| ----------------------------------------- | -------------------------------------------- |
| `data/raw_results.json`                   | Phase 1 output — 100 AppResearch records     |
| `data/verified_results.json`              | After V1+V2 verification passes              |
| `verification/human_checks_template.json` | Pre-filled template for manual V3 spot-check |
| `output/report.html`                      | **Final deliverable** — open in any browser  |
| `data/orchestrator.log`                   | Full run log                                 |

---

## Human spot-check (V3)

After the pipeline completes:

1. Open `verification/human_checks_template.json`
2. For each of the 10 apps listed, manually visit the `docs_url`
3. Fill in `correct_answer` and set `was_correct` to `true` or `false`
4. Save as `verification/human_checks.json`
5. Re-run `python -m agent.orchestrator` — the report will include your results

---

## Project structure

```
composio-app-research/
├── apps.json                          # Input: 100 apps
├── requirements.txt
├── .env.example
├── agent/
│   ├── orchestrator.py                # Entry point — run this
│   ├── research_agent.py              # Per-app Composio agentic loop
│   ├── verification_agent.py          # V1 re-research + V2 cross-check + V3 template
│   ├── analysis_agent.py              # Pattern / cluster analysis
│   └── schemas.py                     # Pydantic data models
├── tools/
│   └── composio_tools.py              # Composio SDK wrapper
├── output/
│   ├── html_generator.py              # Renders the HTML report
│   └── report.html                    # Generated deliverable
├── data/
│   ├── raw_results.json               # Phase 1 cache
│   └── verified_results.json          # Phase 2 cache
└── verification/
    ├── human_checks_template.json     # Auto-generated — fill in manually
    └── human_checks.json              # Filled-in human checks (V3)
```

---

## Where the agent needed a human

| Situation                                  | Apps affected                                 |
| ------------------------------------------ | --------------------------------------------- |
| Partner-gated / no public API              | DealCloud, Gladly, PitchBook, Paygent Connect |
| JS-heavy docs (Firecrawl fallback)         | Squarespace, Systeme.io                       |
| Auth ambiguity (3+ methods)                | Salesforce, WhatsApp Business                 |
| MCP community repos (not in official docs) | Otter AI, Devin                               |
