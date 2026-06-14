from __future__ import annotations

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from tarsky.services.runtime import TarskyRuntime


class TarskyScheduler:
    def __init__(
        self,
        runtime: TarskyRuntime,
        demo_automation: object | None = None,
    ) -> None:
        self.runtime = runtime
        self.demo_automation = demo_automation
        self.scheduler = AsyncIOScheduler(timezone="UTC")
        self.scheduler.add_job(
            self._run_cycle,
            CronTrigger(minute="0,15,30,45", second=5, timezone="UTC"),
            id="tarsky-quarter-hour-cycle",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=120,
        )

    def start(self) -> None:
        if not self.scheduler.running:
            self.scheduler.start()

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    async def _run_cycle(self) -> None:
        if (
            self.demo_automation is not None
            and self.demo_automation.status()["active"]
        ):
            await self.demo_automation.run_cycle()
            return
        if self.runtime.active_row() is None:
            return
        await self.runtime.run_once()
