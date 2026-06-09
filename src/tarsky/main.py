from contextlib import asynccontextmanager

from fastapi import FastAPI

from tarsky.api import create_app
from tarsky.scheduler import TarskyScheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = TarskyScheduler(app.state.runtime)
    scheduler.start()
    app.state.scheduler = scheduler
    try:
        yield
    finally:
        scheduler.shutdown()


app = create_app()
app.router.lifespan_context = lifespan
