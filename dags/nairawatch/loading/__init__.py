"""Load staged bronze + silver data into PostgreSQL (idempotent upserts)."""
from nairawatch.loading.pipeline import run_load

__all__ = ["run_load"]
