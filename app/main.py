from app.slack import slack_lifespan
from app.ranking import ranking_lifespan
from typing import AsyncGenerator
from fastapi.concurrency import asynccontextmanager
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI
from app.routes import router as api_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    async with ranking_lifespan():
        async with slack_lifespan():
            yield


app = FastAPI(lifespan=lifespan)

app.mount("/api", api_router)
app.mount("/", StaticFiles(directory="public", html=True))
