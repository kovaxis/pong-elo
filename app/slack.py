from app.ranking import singleton_ranking
from app.types import PlayerRef, Match
from concurrent.futures import CancelledError
import asyncio
from fastapi.concurrency import asynccontextmanager
from anyio import sleep
import json
from websockets.asyncio.client import connect
from typing import Literal, AsyncGenerator, Any
from pydantic_core import Url
from pydantic import BaseModel, ValidationError
import traceback
from app.settings import config
from httpx import AsyncClient


SLACK_BASE = "https://slack.com/api"
SLACK_APPS_CONNECTION_OPEN = f"{SLACK_BASE}/apps.connections.open"
SLACK_CHAT_POST_MESSAGE = f"{SLACK_BASE}/chat.postMessage"


class SlackInitBody(BaseModel):
    ok: Literal[True]
    url: Url


class SlackSlashCommandPayload(BaseModel):
    token: str
    team_id: str | None = None
    team_domain: str | None = None
    channel_id: str | None = None
    channel_name: str | None = None
    user_id: str
    user_name: str
    command: str
    text: str
    response_url: str | None = None
    trigger_id: str | None = None


async def _message(
    client: AsyncClient,
    text: str = "",
    *,
    channel: str | None = None,
    mrkdown: bool = False,
    blocks: Any = None,
) -> None:
    resp = await client.post(
        SLACK_CHAT_POST_MESSAGE,
        content=json.dumps(
            {
                "channel": channel or config.slack_channel_id,
                **(
                    {"blocks": blocks}
                    if blocks is not None
                    else {
                        "text": text,
                        **({"mrkdown": True} if mrkdown else {}),
                    }
                ),
            }
        ),
        headers={
            "Authorization": f"Bearer {config.slack_app_bot_token.get_secret_value()}",
            "Content-type": "application/json",
        },
    )
    resp.raise_for_status()
    resp = json.loads(await resp.aread())
    if resp["ok"] != True:  # noqa: E712
        raise ConnectionError(json.dumps(resp))


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _parse_mention(mention: str) -> PlayerRef:
    err = ValueError(f"Invalid @user mention: {_escape(mention)}")
    if mention[:2] != "<@" or mention[-1:] != ">":
        raise err
    mention = mention[2:-1]
    parts = mention.split("|")
    if len(parts) != 2:
        raise err
    return PlayerRef(id=parts[0], name=parts[1])


def _parse_mentions(inp: str, n: int | None = None) -> list[PlayerRef]:
    mentions = [_parse_mention(name) for name in inp.split(" ") if name]
    if n is not None and len(mentions) != n:
        raise ValueError(f"Expected exactly {n} mention{'s' if n != 1 else ''}")
    return mentions


def _format_elo(x: float) -> str:
    return str(round(x))


def _format_delta(d: float) -> str:
    s = str(round(d))
    if not s.startswith("-"):
        s = "+" + s
    return s


async def _run_slack_connection(client: AsyncClient) -> None:
    print("initiating slack connection")
    init = await client.post(
        SLACK_APPS_CONNECTION_OPEN,
        headers={
            "Authorization": f"Bearer {config.slack_app_socket_token.get_secret_value()}",
            "Content-type": "application/x-www-form-urlencoded",
        },
    )
    init.raise_for_status()
    init = await init.aread()
    try:
        init = SlackInitBody.model_validate_json(init)
    except ValidationError as e:
        raise RuntimeError("failed to get slack socket url") from e

    print(f'connecting to slack at "{init.url}"')
    async with connect(str(init.url)) as ws:
        print("connected to slack")
        running = True
        while running:
            event_raw = await ws.recv()
            print(f"received message {event_raw}")
            event = json.loads(event_raw)
            resp = None
            if event["type"] == "disconnect" and event["reason"] != "warning":
                running = False
                print(f"closing ws connection to slack due to '{event['reason']}'")
            elif event["type"] == "slash_commands":
                cmd = SlackSlashCommandPayload.model_validate(event["payload"])
                try:
                    by = PlayerRef(id=cmd.user_id, name=cmd.user_name)
                    match cmd.command:
                        case "/pong":
                            winner, loser = _parse_mentions(cmd.text, 2)
                            updates = await singleton_ranking().update(
                                Match(winner=winner, loser=loser, by=by)
                            )
                            notif = f"<@{winner.id}|{winner.name}> won a match against <@{loser.id}|{loser.name}>"
                            if winner.id != cmd.user_id and loser.id != cmd.user_id:
                                notif += f" (as reported by <@{cmd.user_id}|{cmd.user_name}>)"

                            # for upd in updates:
                            #     notif += f"\n        <@{upd.player.id}|{upd.player.name}>: {_format_elo(upd.old_elo)} → {_format_elo(upd.new_elo)} (*{_format_delta(upd.new_elo - upd.old_elo)}*)"
                            def rich(*x):
                                return {
                                    "type": "rich_text",
                                    "elements": [
                                        {"type": "rich_text_section", "elements": x}
                                    ],
                                }

                            await _message(
                                client,
                                blocks=[
                                    {
                                        "type": "section",
                                        "text": {"type": "mrkdwn", "text": notif},
                                    },
                                    {
                                        "type": "table",
                                        "rows": [
                                            [
                                                rich(
                                                    {
                                                        "type": "text",
                                                        "text": "Who",
                                                    }
                                                ),
                                                rich(
                                                    {
                                                        "type": "text",
                                                        "text": "Old",
                                                    }
                                                ),
                                                rich(
                                                    {
                                                        "type": "text",
                                                        "text": "New",
                                                    }
                                                ),
                                                rich(
                                                    {
                                                        "type": "text",
                                                        "text": "Δ",
                                                    }
                                                ),
                                            ],
                                            *(
                                                [
                                                    rich(
                                                        {
                                                            "type": "user",
                                                            "user_id": upd.player.id,
                                                        }
                                                    ),
                                                    rich(
                                                        {
                                                            "type": "text",
                                                            "text": _format_elo(
                                                                upd.old_elo
                                                            ),
                                                            "style": {"strike": True},
                                                        }
                                                    ),
                                                    rich(
                                                        {
                                                            "type": "text",
                                                            "text": _format_elo(
                                                                upd.new_elo
                                                            ),
                                                        }
                                                    ),
                                                    rich(
                                                        {
                                                            "type": "text",
                                                            "text": _format_delta(
                                                                upd.new_elo
                                                                - upd.old_elo
                                                            ),
                                                            "style": {"bold": True},
                                                        }
                                                    ),
                                                ]
                                                for upd in updates
                                            ),
                                        ],
                                    },
                                    # *(
                                    #     {
                                    #         "type": "section",
                                    #         "fields": [
                                    #             {
                                    #                 "type": "mrkdwn",
                                    #                 "text": f"\n        <@{upd.player.id}|{upd.player.name}>: {_format_elo(upd.old_elo)} → {_format_elo(upd.new_elo)} (*{_format_delta(upd.new_elo - upd.old_elo)}*)",
                                    #             }
                                    #         ],
                                    #     }
                                    #     for upd in updates
                                    # ),
                                ],
                            )
                        case "/pong_join":
                            (by,) = _parse_mentions(cmd.text, 1)
                            await singleton_ranking().addplayer(by)
                            await _message(
                                client,
                                f"<@{by.id}|{by.name}> has joined the ranking!",
                            )
                        case "/pong_leave":
                            _parse_mentions(cmd.text, 0)
                            await singleton_ranking().delplayer(by)
                            await _message(
                                client,
                                f"<@{by.id}|{by.name}> has left the ranking.",
                            )
                        case _:
                            raise ValueError(f"Unknown command: {cmd.command}")
                except Exception as e:
                    traceback.print_exc()
                    resp = {
                        "blocks": [
                            {
                                "type": "section",
                                "text": {
                                    "type": "plain_text",
                                    "text": f"Oops, something went wrong: {e}",
                                },
                            },
                        ]
                    }
            if "envelope_id" in event:
                await ws.send(
                    json.dumps(
                        {
                            "envelope_id": event["envelope_id"],
                            **({} if resp is None else {"payload": resp}),
                        }
                    )
                )


async def run_slack() -> None:
    client = AsyncClient()

    while True:
        try:
            await _run_slack_connection(client)
        except Exception as e:
            if isinstance(e, CancelledError):
                print("slack task cancelled")
                break
            traceback.print_exc()
            print("retrying connection in 1 second")
            await sleep(1)
        print("slack connection closed gracefully, reopening")


@asynccontextmanager
async def slack_lifespan() -> AsyncGenerator[None, None]:
    task = asyncio.create_task(run_slack())
    yield
    task.cancel()
