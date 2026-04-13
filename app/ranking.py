from app.types import PlayerRef, Match
from anyio import Condition
from app.log import append_log, MatchLog, AddLog, DelLog
from fastapi import HTTPException
from typing import AsyncGenerator
from fastapi.concurrency import asynccontextmanager
from pathlib import Path
from pydantic import BaseModel, PrivateAttr


RANKING_PATH = "./storage/players.json"

K_FACTOR = 32


class Player(BaseModel):
    name: str
    elo: float


class EloUpdate(BaseModel):
    player: PlayerRef
    old_elo: float
    new_elo: float


class RankingSnapshot(BaseModel):
    ranking: list[Player]


class Ranking(BaseModel):
    players: dict[str, Player] = {}

    _updated: Condition = PrivateAttr(default_factory=Condition)

    def findplayer(self, ref: PlayerRef) -> Player:
        if ref.id not in self.players:
            raise HTTPException(404, f"Player {ref.name} not registered in ranking")
        player = self.players[ref.id]
        player.name = ref.name
        return player

    async def notify(self) -> None:
        async with self._updated:
            self._updated.notify_all()

    async def addplayer(self, ref: PlayerRef) -> None:
        if ref.id in self.players:
            raise HTTPException(400, f"Player {ref.name} already registered in ranking")
        player = Player(name=ref.name, elo=1500)
        append_log(AddLog(what="add", ref=ref, elo=player.elo))
        self.players[ref.id] = player
        await self.notify()

    async def delplayer(self, ref: PlayerRef) -> None:
        player = self.findplayer(ref)
        append_log(DelLog(what="del", ref=ref, elo=player.elo))
        del self.players[ref.id]
        await self.notify()

    async def update(self, match: Match) -> tuple[EloUpdate, EloUpdate]:
        winner = self.findplayer(match.winner)
        loser = self.findplayer(match.loser)
        if match.winner.id == match.loser.id:
            raise HTTPException(400, "Players cannot win against themselves")
        append_log(MatchLog(what="match", match=match))
        old_winner_elo, old_loser_elo = winner.elo, loser.elo
        winner.elo, loser.elo = elo_adjust(winner.elo, loser.elo, k=K_FACTOR)
        updates = (
            EloUpdate(player=match.winner, old_elo=old_winner_elo, new_elo=winner.elo),
            EloUpdate(player=match.loser, old_elo=old_loser_elo, new_elo=loser.elo),
        )
        self.save()
        await self.notify()
        return updates

    async def wait_for_update(self) -> None:
        async with self._updated:
            await self._updated.wait()

    def snapshot(self) -> RankingSnapshot:
        snap = RankingSnapshot(ranking=list(self.players.values()))
        snap.ranking.sort(key=lambda p: p.elo, reverse=True)
        return snap

    def save(self) -> None:
        Path(RANKING_PATH).write_bytes(self.model_dump_json().encode())

    @staticmethod
    def load() -> "Ranking":
        try:
            raw = Path(RANKING_PATH).read_bytes()
            return Ranking.model_validate_json(raw)
        except FileNotFoundError:
            return Ranking()


def elo_quality(r: float) -> float:
    return 10 ** (r / 400)


def elo_expected(ra: float, rb: float) -> float:
    qa = elo_quality(ra)
    qb = elo_quality(rb)
    return qa / (qa + qb)


def elo_adjust(rwinner: float, rloser: float, *, k: float = 10) -> tuple[float, float]:
    ew = elo_expected(rwinner, rloser)
    el = 1 - ew
    return rwinner + k * (1 - ew), rloser + k * (0 - el)


_singleton_ranking: Ranking | None = None


def singleton_ranking() -> Ranking:
    if not _singleton_ranking:
        raise RuntimeError("Ranking has not been loaded")
    return _singleton_ranking


@asynccontextmanager
async def ranking_lifespan() -> AsyncGenerator[None, None]:
    global _singleton_ranking
    _singleton_ranking = Ranking.load()
    yield
    _singleton_ranking.save()
