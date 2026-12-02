"""Scheduled agents. The schedule lives in each agent's definition (SQLite), so it survives
restarts; APScheduler only holds the in-memory timers and is rebuilt from the store."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from mimir.agents.definitions import AgentDefinition, AgentStore

log = logging.getLogger(__name__)

RunFn = Callable[[AgentDefinition], Awaitable[Any]]


class AgentScheduler:
    def __init__(self, store: AgentStore, run: RunFn, timezone: str) -> None:
        self._store = store
        self._run = run
        self._timezone = timezone
        self._scheduler = AsyncIOScheduler(timezone=timezone)

    def start(self) -> None:
        self.sync()
        self._scheduler.start()

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    def sync(self) -> None:
        """Make the timers match the enabled agents' schedules."""
        wanted: dict[str, AgentDefinition] = {
            d.id: d for d, enabled, _ in self._store.list() if enabled and d.schedule
        }
        for job in self._scheduler.get_jobs():
            if job.id not in wanted and not job.id.startswith("system:"):
                job.remove()
        for agent_id, definition in wanted.items():
            assert definition.schedule is not None
            trigger = CronTrigger.from_crontab(
                definition.schedule.cron,
                timezone=definition.schedule.timezone or self._timezone)
            self._scheduler.add_job(
                self._fire, trigger, args=[agent_id], id=agent_id, replace_existing=True,
                coalesce=True, max_instances=1,
                # Run once on wake if the laptop slept through the slot (up to 6 hours late).
                misfire_grace_time=6 * 3600 if definition.schedule.catch_up else 60,
            )

    def add_system_job(self, job_id: str, fn: Callable[[], Awaitable[Any]], hours: float
                       ) -> None:
        """A recurring internal job (not an agent), e.g. refreshing request status."""
        from apscheduler.triggers.interval import IntervalTrigger

        async def run() -> None:
            try:
                await fn()
            except Exception:
                log.exception("system job %s failed", job_id)

        self._scheduler.add_job(run, IntervalTrigger(hours=hours), id=f"system:{job_id}",
                                replace_existing=True, coalesce=True, max_instances=1)

    def next_runs(self) -> dict[str, str]:
        result = {}
        for job in self._scheduler.get_jobs():
            when = getattr(job, "next_run_time", None)
            if when is not None:
                result[job.id] = when.isoformat(timespec="minutes")
        return result

    async def _fire(self, agent_id: str) -> None:
        definition = self._store.get(agent_id)
        if definition is None or not self._store.is_enabled(agent_id):
            return
        try:
            await self._run(definition)
        except Exception:  # a failed scheduled run must not kill the scheduler
            log.exception("scheduled run of %s failed", agent_id)
