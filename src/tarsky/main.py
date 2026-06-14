from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from tarsky.api import create_app
from tarsky.scheduler import TarskyScheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = TarskyScheduler(
        app.state.runtime,
        app.state.demo_automation,
    )
    scheduler.start()
    app.state.scheduler = scheduler
    try:
        yield
    finally:
        app.state.demo_automation.stop("server_shutdown")
        scheduler.shutdown()


app = create_app()
app.router.lifespan_context = lifespan

dashboard_dist = Path(__file__).resolve().parents[2] / "web" / "dist"
if dashboard_dist.exists():
    app.mount(
        "/",
        StaticFiles(directory=dashboard_dist, html=True),
        name="dashboard",
    )
