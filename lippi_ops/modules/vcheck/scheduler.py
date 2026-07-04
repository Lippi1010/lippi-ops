from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from .db import SessionLocal
from .models import VCenter
from .service import run_check


scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
job_errors = {}


def refresh_jobs():
    scheduler.remove_all_jobs()
    job_errors.clear()
    db = SessionLocal()
    try:
        for vc in db.query(VCenter).filter(VCenter.enabled.is_(True)).all():
            try:
                trigger = CronTrigger.from_crontab(vc.schedule_cron, timezone="Asia/Shanghai")
                scheduler.add_job(
                    _run_one,
                    trigger=trigger,
                    args=[vc.id],
                    id=f"vcenter-{vc.id}",
                    replace_existing=True,
                    coalesce=True,
                    max_instances=1,
                    misfire_grace_time=3600,
                )
            except Exception as exc:
                job_errors[vc.id] = str(exc)
    finally:
        db.close()
    if scheduler.running:
        scheduler.wakeup()


def _run_one(vcenter_id: int):
    db = SessionLocal()
    try:
        run_check(db, vcenter_id)
    finally:
        db.close()


def start_scheduler():
    if not scheduler.running:
        scheduler.start()
    refresh_jobs()


def job_status(vcenter_id: int) -> dict:
    job = scheduler.get_job(f"vcenter-{vcenter_id}")
    return {
        "scheduled": bool(job),
        "next_run_at": job.next_run_time.isoformat() if job and job.next_run_time else "",
        "error": job_errors.get(vcenter_id, ""),
    }
