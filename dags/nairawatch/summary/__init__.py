"""GOLD layer: build gold.fx_summary from silver.daily_rates with SQL."""
from nairawatch.summary.refresh import run_summary

__all__ = ["run_summary"]
