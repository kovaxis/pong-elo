from fastapi.sse import EventSourceResponse
from typing import AsyncIterable
from app.ranking import singleton_ranking, RankingSnapshot
from fastapi import APIRouter

router = APIRouter()


@router.get("/")
async def hello() -> str:
    return "hello world"


@router.get("/ranking", response_class=EventSourceResponse)
async def ranking_sse() -> AsyncIterable[RankingSnapshot]:
    yield singleton_ranking().snapshot()
    while True:
        await singleton_ranking().wait_for_update()
        yield singleton_ranking().snapshot()
