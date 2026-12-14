"""Tests for the Confluo Matrix API client and network detection."""

from __future__ import annotations

import re

import aiohttp
from aioresponses import aioresponses
import pytest

from custom_components.confluo.api import (
    ConfluoApiError,
    ConfluoAuthError,
    ConfluoClient,
    ConfluoConnectionError,
    detect_network,
)

BASE = "https://matrix.example.com"


def test_detect_network_bridge_ghosts_and_bots() -> None:
    own = "@alice:example.com"
    assert detect_network({own, "@whatsapp_39123:example.com"}, own) == ("whatsapp", False)
    assert detect_network({own, "@whatsappbot:example.com"}, own) == ("whatsapp", True)
    assert detect_network({own, "@telegram_42:example.com"}, own) == ("telegram", False)
    assert detect_network({own, "@claudebot:example.com"}, own) == ("ai", False)
    assert detect_network({own, "@bob:example.com"}, own) == ("matrix", False)


async def test_server_versions_and_sliding_sync() -> None:
    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE)
        with aioresponses() as mocked:
            mocked.get(
                f"{BASE}/_matrix/client/versions",
                payload={
                    "versions": ["v1.11", "v1.12"],
                    "unstable_features": {"org.matrix.simplified_msc3575": True},
                },
            )
            res = await client.async_server_versions()
            assert res.sliding_sync_supported is True
            assert "v1.12" in res.versions


async def test_login_and_whoami() -> None:
    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE)
        with aioresponses() as mocked:
            mocked.post(
                f"{BASE}/_matrix/client/v3/login",
                payload={
                    "user_id": "@alice:example.com",
                    "access_token": "syt_secret",
                    "device_id": "DEV1",
                },
            )
            mocked.get(
                f"{BASE}/_matrix/client/v3/account/whoami",
                payload={"user_id": "@alice:example.com"},
            )
            login = await client.async_login("alice", "pw")
            assert login.user_id == "@alice:example.com"
            assert client.access_token == "syt_secret"
            assert await client.async_whoami() == "@alice:example.com"


async def test_auth_and_connection_errors() -> None:
    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE, access_token="bad_token")
        with aioresponses() as mocked:
            mocked.get(
                f"{BASE}/_matrix/client/v3/account/whoami",
                status=401,
                payload={"errcode": "M_UNKNOWN_TOKEN", "error": "Invalid token"},
            )
            with pytest.raises(ConfluoAuthError):
                await client.async_whoami()

        with aioresponses() as mocked:
            mocked.get(
                f"{BASE}/_matrix/client/versions",
                exception=aiohttp.ClientConnectionError("refused"),
            )
            with pytest.raises(ConfluoConnectionError):
                await client.async_server_versions()


async def test_send_message() -> None:
    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE, access_token="syt_tok")
        with aioresponses() as mocked:
            mocked.put(
                re.compile(
                    r"^https://matrix\.example\.com/_matrix/client/v3/rooms/(!abc:example\.com|%21abc%3Aexample\.com)/send/m\.room\.message/"
                ),
                payload={"event_id": "$ev1"},
            )
            event_id = await client.async_send_message(
                "!abc:example.com",
                "Hello!",
                formatted_body="<b>Hello!</b>",
            )
            assert event_id == "$ev1"


async def test_reply_react_mark_read_and_media() -> None:
    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE, access_token="syt_tok")
        with aioresponses() as mocked:
            mocked.put(
                re.compile(
                    r"^https://matrix\.example\.com/_matrix/client/v3/rooms/(!abc:example\.com|%21abc%3Aexample\.com)/send/m\.room\.message/"
                ),
                payload={"event_id": "$rep1"},
            )
            mocked.put(
                re.compile(
                    r"^https://matrix\.example\.com/_matrix/client/v3/rooms/(!abc:example\.com|%21abc%3Aexample\.com)/send/m\.reaction/"
                ),
                payload={"event_id": "$react1"},
            )
            mocked.post(
                re.compile(
                    r"^https://matrix\.example\.com/_matrix/client/v3/rooms/(!abc:example\.com|%21abc%3Aexample\.com)/receipt/m\.read/"
                ),
                payload={},
            )
            mocked.post(
                re.compile(r"^https://matrix\.example\.com/_matrix/media/v3/upload"),
                payload={"content_uri": "mxc://example.com/media123"},
            )
            mocked.put(
                re.compile(
                    r"^https://matrix\.example\.com/_matrix/client/v3/rooms/(!abc:example\.com|%21abc%3Aexample\.com)/send/m\.room\.message/"
                ),
                payload={"event_id": "$img1"},
            )

            assert await client.async_reply_message("!abc:example.com", "$orig", "Done") == "$rep1"
            assert await client.async_react("!abc:example.com", "$orig", "✅") == "$react1"
            await client.async_mark_read("!abc:example.com", "$orig")
            mxc = await client.async_upload_media(
                b"\xff\xd8\xff", content_type="image/jpeg", filename="snap.jpg"
            )
            assert mxc == "mxc://example.com/media123"
            ev = await client.async_send_media(
                "!abc:example.com",
                mxc,
                filename="snap.jpg",
                content_type="image/jpeg",
                size=3,
                caption="Front door",
            )
            assert ev == "$img1"


async def test_sync_reports_limited_timelines_and_room_messages_paginates() -> None:
    import json

    from custom_components.confluo.api import SYNC_FILTER

    parsed_filter = json.loads(SYNC_FILTER)
    assert parsed_filter["room"]["timeline"]["limit"] >= 50

    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE, access_token="syt_tok")
        with aioresponses() as mocked:
            mocked.get(
                re.compile(r"^https://matrix\.example\.com/_matrix/client/v3/sync"),
                payload={
                    "next_batch": "s2",
                    "rooms": {
                        "join": {
                            "!busy:example.com": {
                                "timeline": {
                                    "limited": True,
                                    "prev_batch": "t_prev_1",
                                    "events": [
                                        {
                                            "type": "m.room.message",
                                            "event_id": "$e3",
                                            "sender": "@bob:example.com",
                                            "origin_server_ts": 300,
                                            "content": {"msgtype": "m.text", "body": "msg 3"},
                                        }
                                    ],
                                }
                            }
                        }
                    },
                },
            )
            mocked.get(
                re.compile(
                    r"^https://matrix\.example\.com/_matrix/client/v3/rooms/(!busy:example\.com|%21busy%3Aexample\.com)/messages"
                ),
                payload={
                    "start": "t_prev_1",
                    "end": "t_prev_0",
                    # /messages?dir=b returns newest-first
                    "chunk": [
                        {
                            "type": "m.room.message",
                            "event_id": "$e2",
                            "sender": "@bob:example.com",
                            "origin_server_ts": 200,
                            "content": {"msgtype": "m.text", "body": "msg 2"},
                        },
                        {
                            "type": "m.room.message",
                            "event_id": "$e1",
                            "sender": "@bob:example.com",
                            "origin_server_ts": 100,
                            "content": {"msgtype": "m.text", "body": "msg 1"},
                        },
                    ],
                },
            )

            sync_res = await client.async_sync(since="s1")
            assert sync_res.limited_timelines == {"!busy:example.com": "t_prev_1"}
            assert [m.event_id for m in sync_res.messages] == ["$e3"]

            older, end = await client.async_room_messages(
                "!busy:example.com", "t_prev_1", to_token="s1"
            )
            assert end == "t_prev_0"
            assert [m.event_id for m in older] == ["$e1", "$e2"]


async def test_forbidden_permission_error_is_not_an_auth_error() -> None:
    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE, access_token="syt_tok")
        with aioresponses() as mocked:
            mocked.get(
                f"{BASE}/_matrix/client/v3/account/whoami",
                status=403,
                payload={"errcode": "M_FORBIDDEN", "error": "You are not in this room"},
            )
            with pytest.raises(ConfluoApiError) as excinfo:
                await client.async_whoami()
            assert not isinstance(excinfo.value, ConfluoAuthError)

        # A rejected login is still an auth error.
        with aioresponses() as mocked:
            mocked.post(
                f"{BASE}/_matrix/client/v3/login",
                status=403,
                payload={"errcode": "M_FORBIDDEN", "error": "Invalid password"},
            )
            with pytest.raises(ConfluoAuthError):
                await client.async_login("alice", "wrong")


async def test_logout_invalidates_the_device() -> None:
    async with aiohttp.ClientSession() as session:
        client = ConfluoClient(session, BASE, access_token="syt_tok")
        with aioresponses() as mocked:
            mocked.post(f"{BASE}/_matrix/client/v3/logout", payload={})
            await client.async_logout()
