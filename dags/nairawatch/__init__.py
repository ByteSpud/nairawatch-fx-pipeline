"""NairaWatch FX pipeline.

Medallion layout (one sub-package per layer / concern):

    ingestion/  -> BRONZE  raw API responses, kept byte-for-byte on disk
    cleaning/   -> SILVER  validated, one-row-per-day-per-currency rates
    loading/    ->         writes bronze + silver into PostgreSQL (idempotent)
    summary/    -> GOLD    fx_summary table built with SQL window functions
"""
