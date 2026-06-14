from types import SimpleNamespace

from tarsky.scheduler import TarskyScheduler


class FakeRuntime:
    def __init__(self):
        self.paper_cycles = 0

    def active_row(self):
        return SimpleNamespace(id="run-1")

    async def run_once(self):
        self.paper_cycles += 1


class FakeAutomation:
    def __init__(self, active):
        self.active = active
        self.demo_cycles = 0

    def status(self):
        return {"active": self.active}

    async def run_cycle(self):
        self.demo_cycles += 1


async def test_scheduler_prefers_active_demo_automation_over_paper_cycle():
    runtime = FakeRuntime()
    automation = FakeAutomation(active=True)
    scheduler = TarskyScheduler(runtime, automation)

    await scheduler._run_cycle()

    assert automation.demo_cycles == 1
    assert runtime.paper_cycles == 0


async def test_scheduler_runs_paper_when_demo_automation_is_inactive():
    runtime = FakeRuntime()
    automation = FakeAutomation(active=False)
    scheduler = TarskyScheduler(runtime, automation)

    await scheduler._run_cycle()

    assert automation.demo_cycles == 0
    assert runtime.paper_cycles == 1
