from app.types import Match
from app.ranking import PlayerRef
from pathlib import Path
from datetime import datetime, UTC
from typing import Literal
from pydantic import BaseModel, Field

LOG_PATH = Path("./storage/log.jsonl")


class MatchLog(BaseModel):
    what: Literal["match"]
    match: Match


class AddLog(BaseModel):
    what: Literal["add"]
    ref: PlayerRef
    elo: float


class DelLog(BaseModel):
    what: Literal["del"]
    ref: PlayerRef
    elo: float


LogWhat = MatchLog | AddLog | DelLog


class LogEntry(BaseModel):
    at: datetime
    what: LogWhat = Field(discriminator="what")

    @staticmethod
    def new(what: LogWhat) -> "LogEntry":
        return LogEntry(at=datetime.now(UTC), what=what)


def append_log(what: LogWhat) -> None:
    with LOG_PATH.open("a", encoding="utf-8") as file:
        file.write(LogEntry.new(what).model_dump_json())
        file.write("\n")
