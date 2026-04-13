from pydantic import BaseModel


class PlayerRef(BaseModel):
    id: str
    name: str


class Match(BaseModel):
    winner: PlayerRef
    loser: PlayerRef
    by: PlayerRef
