from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from .db import get_config, init_iam_db
from .service import run_sync


logger = logging.getLogger("lippi_ops.iam.scheduler")
scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
JOB_ID = "lippi-iam-ad-sync"


def refresh_jobs() -> None:
    init_iam_db()
    if scheduler.get_job(JOB_ID):
        scheduler.remove_job(JOB_ID)
    config = get_config(mask_secret=False)
    if not config.get("sync_enabled") or not config.get("domain_host") or not config.get("base_dn"):
        return
    try:
        trigger = CronTrigger.from_crontab(config.get("schedule_cron") or "0 2 * * *", timezone="Asia/Shanghai")
    except ValueError:
        trigger = CronTrigger.from_crontab("0 2 * * *", timezone="Asia/Shanghai")
    scheduler.add_job(
        scheduled_sync,
        trigger=trigger,
        id=JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=900,
    )


def scheduled_sync() -> None:
    try:
        run_sync("auto", "system")
    except Exception:
        logger.exception("Lippi IAM scheduled sync failed")


def start_scheduler() -> None:
    refresh_jobs()
    if not scheduler.running:
        scheduler.start()


def job_status() -> dict:
    job = scheduler.get_job(JOB_ID) if scheduler.running else None
    return {
        "running": bool(scheduler.running),
        "scheduled": bool(job),
        "next_run_time": job.next_run_time.isoformat() if job and job.next_run_time else "",
    }
