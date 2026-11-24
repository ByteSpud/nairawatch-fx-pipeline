"""Run pipeline steps without Airflow (handy for debugging and tests).

    python -m nairawatch.cli all     --as-of 2026-11-23
    python -m nairawatch.cli ingest  --as-of 2026-11-23

Needs PYTHONPATH=dags and the NAIRAWATCH_* variables from .env.
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone

from nairawatch.cleaning import run_clean
from nairawatch.ingestion import run_ingest
from nairawatch.loading import run_load
from nairawatch.summary import run_summary

STEPS = {"ingest": run_ingest, "clean": run_clean, "load": run_load, "summary": run_summary}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run NairaWatch pipeline steps locally")
    parser.add_argument("step", choices=[*STEPS, "all"])
    parser.add_argument("--as-of", default=datetime.now(timezone.utc).date().isoformat())
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for name in (STEPS if args.step == "all" else [args.step]):
        print(f"== {name} ==")
        print(json.dumps(STEPS[name](args.as_of), indent=2, default=str))


if __name__ == "__main__":
    main()
