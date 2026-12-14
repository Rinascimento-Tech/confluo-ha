"""Async Matrix Client-Server API client for the Confluo backend."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any
from urllib.parse import quote
import uuid

import aiohttp

from .const import BRIDGE_BOT_LOCALPARTS, BRIDGE_GHOST_PREFIXES

SYNC_FILTER = json.dumps(
    {
        "presence": {"types": []},
        "account_data": {"types": []},
        "room": {
            "ephemeral": {"types": []},
            "account_data": {"types": []},
            "state": {
                "types": [
                    "m.room.name",
                    "m.room.canonical_alias",
                    "m.room.member",
                    "m.room.create",
                ],
                "lazy_load_members": True,
            },
            "timeline": {
                "types": ["m.room.message"],
                "limit": 50,
            },
        },
    },
    separators=(",", ":"),
)


class ConfluoApiError(Exception):
    """Base error for Confluo backend API calls."""


class ConfluoAuthError(ConfluoApiError):
    """Authentication failed or access token was revoked."""


class ConfluoConnectionError(ConfluoApiError):
    """Could not reach the Confluo homeserver."""


@dataclass(slots=True)
class LoginResult:
    """Result of a Matrix password login."""

    user_id: str
    access_token: str
    device_id: str


@dataclass(slots=True)
class ServerVersions:
    """Matrix homeserver version info."""

    versions: list[str]
    sliding_sync_supported: bool


@dataclass(slots=True)
class IncomingMessage:
    """A new Matrix m.room.message event."""

    room_id: str
    event_id: str
    sender: str
    body: str
    msgtype: str
    origin_server_ts: int


@dataclass(slots=True)
class RoomSummary:
    """Tracked state for a joined Matrix room."""

    room_id: str
    name: str
    network: str = "matrix"
    is_bridge_bot: bool = False
    unread_count: int = 0
    highlight_count: int = 0
    members: set[str] = field(default_factory=set)
    last_event_id: str | None = None
    last_sender: str | None = None
    last_message: str | None = None
    last_ts: int = 0


@dataclass(slots=True)
class SyncResult:
    """Parsed subset of a Matrix /sync response."""

    next_batch: str
    room_updates: dict[str, dict[str, Any]]
    left_rooms: list[str]
    messages: list[IncomingMessage]
    limited_timelines: dict[str, str] = field(default_factory=dict)


def _parse_message_event(room_id: str, ev: dict[str, Any]) -> IncomingMessage | None:
    if ev.get("type") != "m.room.message":
        return None
    content = ev.get("content") or {}
    body = content.get("body")
    if not isinstance(body, str):
        return None
    return IncomingMessage(
        room_id=room_id,
        event_id=str(ev.get("event_id") or ""),
        sender=str(ev.get("sender") or ""),
        body=body,
        msgtype=str(content.get("msgtype") or "m.text"),
        origin_server_ts=int(ev.get("origin_server_ts") or 0),
    )


def _localpart(mxid: str) -> str:
    if mxid.startswith("@") and ":" in mxid:
        return mxid[1:].split(":", 1)[0].lower()
    return mxid.lower()


def detect_network(members: set[str], own_user_id: str) -> tuple[str, bool]:
    """Infer the Confluo network and whether this room is a bridge management bot chat."""
    others = [_localpart(m) for m in members if m != own_user_id]
    if not others:
        return "matrix", False

    # Pure management DM with a single bridge/AI bot.
    if len(others) == 1 and others[0] in BRIDGE_BOT_LOCALPARTS:
        net = BRIDGE_BOT_LOCALPARTS[others[0]]
        is_bot = net != "ai"
        return net, is_bot

    for lp in others:
        for prefix, net in BRIDGE_GHOST_PREFIXES:
            if lp.startswith(prefix):
                return net, False

    for lp in others:
        if lp in BRIDGE_BOT_LOCALPARTS:
            return BRIDGE_BOT_LOCALPARTS[lp], False

    return "matrix", False


class ConfluoClient:
    """Minimal async Matrix Client-Server API client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        homeserver_url: str,
        access_token: str | None = None,
        verify_ssl: bool = True,
    ) -> None:
        self._session = session
        self._base_url = homeserver_url.rstrip("/")
        self._access_token = access_token
        self._verify_ssl = verify_ssl

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def access_token(self) -> str | None:
        return self._access_token

    def set_access_token(self, token: str) -> None:
        self._access_token = token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        auth: bool = True,
        timeout: int = 30,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        headers: dict[str, str] = {"Accept": "application/json"}
        if auth:
            if not self._access_token:
                raise ConfluoAuthError("Missing Matrix access token")
            headers["Authorization"] = f"Bearer {self._access_token}"

        try:
            async with self._session.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=headers,
                ssl=self._verify_ssl,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                text = await resp.text()
                try:
                    payload = json.loads(text) if text else {}
                except json.JSONDecodeError:
                    payload = {"error": text}

                if resp.status in (401, 403):
                    errcode = payload.get("errcode", "")
                    # Only a rejected token is an auth failure. A 403
                    # M_FORBIDDEN on an authenticated request is an ordinary
                    # permission error (e.g. a room the user cannot access)
                    # and must not trigger reauth. The unauthenticated login
                    # request is the exception: there M_FORBIDDEN means the
                    # credentials were rejected.
                    if (
                        resp.status == 401
                        or errcode == "M_UNKNOWN_TOKEN"
                        or (not auth and errcode == "M_FORBIDDEN")
                    ):
                        raise ConfluoAuthError(payload.get("error") or f"HTTP {resp.status}")
                if resp.status >= 400:
                    raise ConfluoApiError(
                        payload.get("error") or f"Matrix API error HTTP {resp.status}"
                    )
                if not isinstance(payload, dict):
                    raise ConfluoApiError("Unexpected non-object Matrix response")
                return payload
        except (ConfluoAuthError, ConfluoApiError):
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ConfluoConnectionError(f"Failed to connect to {self._base_url}: {err}") from err

    async def async_server_versions(self) -> ServerVersions:
        """Query /_matrix/client/versions and detect native Sliding Sync support."""
        data = await self._request("GET", "/_matrix/client/versions", auth=False)
        versions = list(data.get("versions") or [])
        unstable = data.get("unstable_features") or {}
        sliding_sync = bool(
            unstable.get("org.matrix.simplified_msc3575")
            or unstable.get("org.matrix.msc4186")
            or "v1.13" in versions
        )
        return ServerVersions(versions=versions, sliding_sync_supported=sliding_sync)

    async def async_login(
        self,
        username: str,
        password: str,
        device_name: str = "Home Assistant Confluo",
    ) -> LoginResult:
        """Authenticate with m.login.password and return an access token."""
        data = await self._request(
            "POST",
            "/_matrix/client/v3/login",
            auth=False,
            json_body={
                "type": "m.login.password",
                "identifier": {
                    "type": "m.id.user",
                    "user": username,
                },
                "password": password,
                "initial_device_display_name": device_name,
            },
        )
        token = data.get("access_token")
        user_id = data.get("user_id")
        device_id = data.get("device_id") or ""
        if not token or not user_id:
            raise ConfluoAuthError("Homeserver did not return user_id and access_token")
        self._access_token = token
        return LoginResult(user_id=user_id, access_token=token, device_id=device_id)

    async def async_logout(self) -> None:
        """Invalidate the current access token and its Matrix device."""
        await self._request("POST", "/_matrix/client/v3/logout", json_body={})

    async def async_whoami(self) -> str:
        """Validate the current access token and return the authenticated user_id."""
        data = await self._request("GET", "/_matrix/client/v3/account/whoami")
        user_id = data.get("user_id")
        if not user_id:
            raise ConfluoAuthError("whoami response missing user_id")
        return str(user_id)

    async def async_sync(self, since: str | None = None, timeout_ms: int = 0) -> SyncResult:
        """Fetch incremental room state, unread counts, and recent messages."""
        params: dict[str, Any] = {
            "timeout": timeout_ms,
            "filter": SYNC_FILTER,
        }
        if since:
            params["since"] = since

        data = await self._request("GET", "/_matrix/client/v3/sync", params=params)
        next_batch = str(data.get("next_batch") or since or "")
        rooms_section = data.get("rooms") or {}
        join_section = rooms_section.get("join") or {}
        leave_section = rooms_section.get("leave") or {}

        messages: list[IncomingMessage] = []
        limited_timelines: dict[str, str] = {}
        for room_id, room_data in join_section.items():
            timeline = room_data.get("timeline") or {}
            if timeline.get("limited") and timeline.get("prev_batch"):
                limited_timelines[room_id] = str(timeline["prev_batch"])
            timeline_events = timeline.get("events") or []
            for ev in timeline_events:
                msg = _parse_message_event(room_id, ev)
                if msg is not None:
                    messages.append(msg)

        return SyncResult(
            next_batch=next_batch,
            room_updates=join_section,
            left_rooms=list(leave_section.keys()),
            messages=messages,
            limited_timelines=limited_timelines,
        )

    async def async_room_messages(
        self,
        room_id: str,
        from_token: str,
        *,
        to_token: str | None = None,
        limit: int = 50,
    ) -> tuple[list[IncomingMessage], str | None]:
        """Paginate backwards through a room's message history (/messages?dir=b).

        Returns messages in chronological order (oldest first) and the pagination
        ``end`` token (or ``None`` if no more history is available).
        """
        encoded_room = quote(room_id, safe="")
        params: dict[str, Any] = {
            "from": from_token,
            "dir": "b",
            "limit": limit,
            "filter": json.dumps({"types": ["m.room.message"]}, separators=(",", ":")),
        }
        if to_token:
            params["to"] = to_token
        data = await self._request(
            "GET",
            f"/_matrix/client/v3/rooms/{encoded_room}/messages",
            params=params,
        )
        chunk = data.get("chunk") or []
        parsed: list[IncomingMessage] = []
        # dir=b returns newest-first; reverse to restore chronological order.
        for ev in reversed(chunk):
            msg = _parse_message_event(room_id, ev)
            if msg is not None:
                parsed.append(msg)
        end_token = data.get("end")
        return parsed, (str(end_token) if end_token else None)

    async def async_send_message(
        self,
        room_id: str,
        body: str,
        *,
        msgtype: str = "m.text",
        formatted_body: str | None = None,
    ) -> str:
        """Send a message to a Matrix room (or bridged chat) and return event_id."""
        txn_id = uuid.uuid4().hex
        content: dict[str, Any] = {
            "msgtype": msgtype,
            "body": body,
        }
        if formatted_body:
            content["format"] = "org.matrix.custom.html"
            content["formatted_body"] = formatted_body

        encoded_room = quote(room_id, safe="")
        data = await self._request(
            "PUT",
            f"/_matrix/client/v3/rooms/{encoded_room}/send/m.room.message/{txn_id}",
            json_body=content,
        )
        return str(data.get("event_id") or "")

    async def async_reply_message(
        self,
        room_id: str,
        reply_to_event_id: str,
        body: str,
        *,
        msgtype: str = "m.text",
        formatted_body: str | None = None,
    ) -> str:
        """Send a reply to a specific event in a Matrix room."""
        txn_id = uuid.uuid4().hex
        content: dict[str, Any] = {
            "msgtype": msgtype,
            "body": body,
            "m.relates_to": {
                "m.in_reply_to": {"event_id": reply_to_event_id},
            },
        }
        if formatted_body:
            content["format"] = "org.matrix.custom.html"
            content["formatted_body"] = formatted_body

        encoded_room = quote(room_id, safe="")
        data = await self._request(
            "PUT",
            f"/_matrix/client/v3/rooms/{encoded_room}/send/m.room.message/{txn_id}",
            json_body=content,
        )
        return str(data.get("event_id") or "")

    async def async_react(self, room_id: str, event_id: str, emoji: str) -> str:
        """Send an emoji reaction (m.annotation) to a specific event."""
        txn_id = uuid.uuid4().hex
        encoded_room = quote(room_id, safe="")
        data = await self._request(
            "PUT",
            f"/_matrix/client/v3/rooms/{encoded_room}/send/m.reaction/{txn_id}",
            json_body={
                "m.relates_to": {
                    "rel_type": "m.annotation",
                    "event_id": event_id,
                    "key": emoji,
                }
            },
        )
        return str(data.get("event_id") or "")

    async def async_mark_read(self, room_id: str, event_id: str) -> None:
        """Send a Matrix m.read receipt for an event in a room."""
        encoded_room = quote(room_id, safe="")
        encoded_event = quote(event_id, safe="")
        await self._request(
            "POST",
            f"/_matrix/client/v3/rooms/{encoded_room}/receipt/m.read/{encoded_event}",
            json_body={},
        )

    async def async_upload_media(
        self,
        payload: bytes,
        *,
        content_type: str,
        filename: str,
        timeout: int = 60,
    ) -> str:
        """Upload raw bytes to the Matrix content repository and return an mxc:// URI."""
        if not self._access_token:
            raise ConfluoAuthError("Missing Matrix access token")
        url = f"{self._base_url}/_matrix/media/v3/upload"
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": content_type,
            "Accept": "application/json",
        }
        try:
            async with self._session.post(
                url,
                params={"filename": filename},
                data=payload,
                headers=headers,
                ssl=self._verify_ssl,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                text = await resp.text()
                try:
                    data = json.loads(text) if text else {}
                except json.JSONDecodeError:
                    data = {"error": text}
                if not isinstance(data, dict):
                    raise ConfluoApiError("Unexpected non-object Matrix upload response")
                if resp.status in (401, 403):
                    errcode = data.get("errcode", "")
                    if resp.status == 401 or errcode == "M_UNKNOWN_TOKEN":
                        raise ConfluoAuthError(data.get("error") or f"HTTP {resp.status}")
                if resp.status >= 400:
                    raise ConfluoApiError(
                        data.get("error") or f"Matrix upload error HTTP {resp.status}"
                    )
                content_uri = data.get("content_uri")
                if not content_uri:
                    raise ConfluoApiError("Matrix upload response missing content_uri")
                return str(content_uri)
        except (ConfluoAuthError, ConfluoApiError):
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ConfluoConnectionError(
                f"Failed to upload media to {self._base_url}: {err}"
            ) from err

    async def async_send_media(
        self,
        room_id: str,
        mxc_url: str,
        *,
        filename: str,
        content_type: str,
        size: int,
        caption: str | None = None,
    ) -> str:
        """Send an uploaded media attachment (image, video, audio, or file) to a room."""
        if content_type.startswith("image/"):
            msgtype = "m.image"
        elif content_type.startswith("video/"):
            msgtype = "m.video"
        elif content_type.startswith("audio/"):
            msgtype = "m.audio"
        else:
            msgtype = "m.file"

        txn_id = uuid.uuid4().hex
        content: dict[str, Any] = {
            "msgtype": msgtype,
            "body": caption or filename,
            "filename": filename,
            "url": mxc_url,
            "info": {
                "mimetype": content_type,
                "size": size,
            },
        }
        encoded_room = quote(room_id, safe="")
        data = await self._request(
            "PUT",
            f"/_matrix/client/v3/rooms/{encoded_room}/send/m.room.message/{txn_id}",
            json_body=content,
        )
        return str(data.get("event_id") or "")
