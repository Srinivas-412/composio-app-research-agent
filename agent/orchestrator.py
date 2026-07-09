"""
agent/orchestrator.py
---------------------
Main entry point.  Run:

    python -m agent.orchestrator

Pipeline stages
───────────────
1. Load 100 apps from apps.json
2. Phase 1 – Research (parallel, MAX_WORKERS workers)
3. Save raw results  →  data/raw_results.json
4. Phase 2 – V1 re-research of low-confidence apps
5. Phase 2 – V2 cross-reference check on all apps
6. Save verified    →  data/verified_results.json
7. Write human-check template  →  verification/human_checks_template.json
8. Phase 3 – Pattern analysis
9. Phase 4 – HTML report generation
10. Print summary

Re-running the orchestrator is safe:
  • If raw_results.json already exists it is loaded from disk (skip Phase 1).
  • If verified_results.json already exists it is loaded from disk (skip Phase 2).
  • The HTML report is always regenerated.
Add --force to re-run all phases from scratch.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from dotenv import load_dotenv
from tqdm import tqdm

load_dotenv()

# Ensure repo root is on the path when running as a module
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.schemas import AppInput, AppResearch
from agent.research_agent import research_app
from agent.verification_agent import (
    run_v1_reresearch,
    run_v2_cross_check,
    generate_human_check_template,
    build_verification_report,
)
from agent.analysis_agent import run_pattern_analysis
from output.html_generator import generate_html

# ── Paths ──────────────────────────────────────────────────────────────────────
ROOT         = Path(__file__).resolve().parents[1]
APPS_FILE    = ROOT / "apps.json"
DATA_DIR     = ROOT / "data"
OUTPUT_DIR   = ROOT / "output"
RAW_FILE     = DATA_DIR / "raw_results.json"
VER_FILE     = DATA_DIR / "verified_results.json"
HUMAN_TMPL   = ROOT / "verification" / "human_checks_template.json"
HUMAN_FILLED = ROOT / "verification" / "human_checks.json"
HTML_OUT     = OUTPUT_DIR / "report.html"

DATA_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
(ROOT / "verification").mkdir(exist_ok=True)

# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(DATA_DIR / "orchestrator.log"),
    ],
)
logger = logging.getLogger(__name__)


# ── Helpers ────────────────────────────────────────────────────────────────────

def load_apps() -> list[AppInput]:
    data = json.loads(APPS_FILE.read_text())
    return [AppInput(**a) for a in data["apps"]]


def save_results(results: list[AppResearch], path: Path) -> None:
    path.write_text(
        json.dumps([r.model_dump() for r in results], indent=2)
    )
    logger.info("Saved %d records → %s", len(results), path)


def load_results(path: Path) -> list[AppResearch]:
    data = json.loads(path.read_text())
    return [AppResearch(**r) for r in data]


# ── Phase 1: parallel research ─────────────────────────────────────────────────

def phase1_research(apps: list[AppInput]) -> list[AppResearch]:
    max_workers = int(os.getenv("MAX_WORKERS", 5))
    results: list[AppResearch] = []

    logger.info("Phase 1: researching %d apps with %d workers …", len(apps), max_workers)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(research_app, app): app for app in apps}

        with tqdm(total=len(apps), desc="Researching") as pbar:
            for future in as_completed(futures):
                app = futures[future]
                try:
                    result = future.result()
                    results.append(result)
                except Exception as exc:
                    logger.error("FAILED  %s: %s", app.name, exc)
                    # Insert a placeholder so the pipeline doesn't lose the row
                    results.append(
                        AppResearch(
                            id=app.id,
                            name=app.name,
                            category=app.category,
                            one_liner="Research failed",
                            auth_methods=["Unknown"],
                            primary_auth="Unknown",
                            self_serve="partial",
                            self_serve_notes="Research agent raised an exception",
                            api_surface="narrow",
                            api_type=[],
                            api_docs_quality="none",
                            has_mcp=False,
                            buildability="unknown",
                            blocker=str(exc),
                            docs_url=app.hint_url,
                            confidence=0.0,
                            needs_human_review=True,
                        )
                    )
                finally:
                    pbar.update(1)

    # Keep original ordering
    results.sort(key=lambda r: r.id)
    return results


# ── Phase 2: verification ──────────────────────────────────────────────────────

def phase2_verify(raw: list[AppResearch]) -> list[AppResearch]:
    logger.info("Phase 2a: V1 re-research …")
    after_v1 = run_v1_reresearch(raw)

    logger.info("Phase 2b: V2 cross-reference …")
    after_v2 = run_v2_cross_check(after_v1)

    return after_v2


# ── Main ───────────────────────────────────────────────────────────────────────

def main(force: bool = False) -> None:
    apps = load_apps()
    logger.info("Loaded %d apps", len(apps))

    # ── Phase 1 ────────────────────────────────────────────────────────────────
    if RAW_FILE.exists() and not force:
        logger.info("Phase 1: raw_results.json found — skipping research (use --force to redo).")
        raw_results = load_results(RAW_FILE)
    else:
        raw_results = phase1_research(apps)
        save_results(raw_results, RAW_FILE)

    flagged_count = sum(1 for r in raw_results if r.needs_human_review)
    logger.info(
        "Phase 1 complete: %d results, %d flagged for review.",
        len(raw_results), flagged_count,
    )

    # ── Phase 2 ────────────────────────────────────────────────────────────────
    if VER_FILE.exists() and not force:
        logger.info("Phase 2: verified_results.json found — skipping verification.")
        verified = load_results(VER_FILE)
    else:
        verified = phase2_verify(raw_results)
        save_results(verified, VER_FILE)

    # Generate human-check template (always)
    generate_human_check_template(verified, HUMAN_TMPL, n=10)

    # Build verification report
    human_checks_path = HUMAN_FILLED if HUMAN_FILLED.exists() else HUMAN_TMPL
    ver_report = build_verification_report(raw_results, verified, human_checks_path)
    logger.info(
        "Verification: accuracy %.1f%% → %.1f%%",
        ver_report.accuracy_before * 100,
        ver_report.accuracy_after * 100,
    )

    # ── Phase 3: pattern analysis ───────────────────────────────────────────────
    logger.info("Phase 3: running pattern analysis …")
    patterns = run_pattern_analysis(verified)
    logger.info("Patterns: %s", " | ".join(patterns.headline_findings))

    # ── Phase 4: HTML report ───────────────────────────────────────────────────
    logger.info("Phase 4: generating HTML report …")
    generate_html(
        results=verified,
        patterns=patterns,
        ver_report=ver_report,
        out_path=HTML_OUT,
    )
    logger.info("Report written → %s", HTML_OUT)

    # ── Summary ────────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print("PIPELINE COMPLETE")
    print("=" * 60)
    print(f"  Apps researched  : {len(verified)}")
    print(f"  Easy wins        : {len(patterns.easy_wins)}")
    print(f"  Needs outreach   : {len(patterns.needs_outreach)}")
    print(f"  MCP adoption     : {patterns.mcp_adoption_rate:.0%}")
    print(f"  Self-serve rate  : {patterns.overall_self_serve_rate:.0%}")
    print(f"  Accuracy before  : {ver_report.accuracy_before:.1%}")
    print(f"  Accuracy after   : {ver_report.accuracy_after:.1%}")
    print(f"  HTML report      : {HTML_OUT}")
    print("=" * 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Composio App Research Pipeline")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-run all phases even if cached results exist",
    )
    args = parser.parse_args()
    main(force=args.force)
