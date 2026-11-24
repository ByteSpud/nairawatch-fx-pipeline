"""Failure alerting (stretch goal).

Airflow calls `notify_failure` when a task fails after all its retries.
It always writes a clear ERROR line to the task log. If ALERT_WEBHOOK_URL is set
in `.env` (a Slack / Discord / Teams incoming webhook) it also posts there.
"""
from __future__ import annotations

import logging
import os

import requests

logger = logging.getLogger(__name__)


def notify_failure(context: dict) -> None:
    ti = context.get("task_instance")
    message = (
        f"NairaWatch pipeline FAILED - dag={ti.dag_id} task={ti.task_id} "
        f"run={context.get('run_id')} try={ti.try_number}"
    )
    logger.error(message)
    url = os.getenv("ALERT_WEBHOOK_URL", "").strip()
    if not url:
        return
    try:
        requests.post(url, json={"text": message}, timeout=10)
    except requests.RequestException:
        logger.exception("Could not deliver the failure alert to the webhook")
