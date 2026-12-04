"""Daily schedule for saved searches. Runs only while the local app is running.

Every 30 s it checks each enabled saved search: if the current IST time is past its schedule time and it
has not had a scheduled run today, it runs the same runner as "Run now".
"""
import asyncio
from datetime import datetime

from .engine import IST, run_saved


def due(saved: dict, now: datetime) -> bool:
    if not saved["enabled"]:
        return False
    hh, mm = map(int, (saved["schedule_time"] or "14:00").split(":"))
    today = now.date().isoformat()
    return (now.hour, now.minute) >= (hh, mm) and saved.get("last_scheduled_date") != today


def tick(store, provider_factory, now: datetime | None = None) -> list[int]:
    now = now or datetime.now(IST)
    ran = []
    for s in store.saved():
        if due(s, now):
            store.update_saved(s["id"], last_scheduled_date=now.date().isoformat())
            run_saved(store, provider_factory(), s["id"], "schedule")
            ran.append(s["id"])
    return ran


async def loop(store, provider_factory, interval=30):
    while True:
        try:
            await asyncio.to_thread(tick, store, provider_factory)
        except Exception:
            pass
        await asyncio.sleep(interval)
