"""DataUpdateCoordinator for the Confluo backend."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    ConfluoApiError,
    ConfluoAuthError,
    ConfluoClient,
    ConfluoConnectionError,
    IncomingMessage,
    RoomSummary,
    detect_network,
)
from .const import (
    CONF_DEFAULT_ROOM,
    CONF_EMIT_EVENTS,
    CONF_EVENT_INCLUDE_BODY,
    CONF_NOTIFY_ROOMS,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    DEFAULT_EMIT_EVENTS,
    DEFAULT_EVENT_INCLUDE_BODY,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    EVENT_MESSAGE_RECEIVED,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class ConfluoData:
    """Snapshot of the Confluo backend state exposed to entities and services."""

    connected: bool
    sliding_sync_supported: bool
    user_id: str
    rooms: dict[str, RoomSummary] = field(default_factory=dict)
    total_unread: int = 0
    total_highlights: int = 0
    unread_by_network: dict[str, int] = field(default_factory=dict)
    detected_bridges: list[str] = field(default_factory=list)
    active_rooms_count: int = 0
    last_message: dict[str, Any] | None = None


class ConfluoCoordinator(DataUpdateCoordinator[ConfluoData]):
    """Coordinate incremental Matrix sync with the Confluo homeserver."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: ConfluoClient,
    ) -> None:
        scan_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client
        self.user_id: str = str(entry.data[CONF_USER_ID])
        self._next_batch: str | None = None
        self._rooms: dict[str, RoomSummary] = {}
        self._sliding_sync_supported: bool = False
        self._versions_checked: bool = False
        self._initial_sync_done: bool = False
        self._last_message: dict[str, Any] | None = None

    @property
    def emit_events(self) -> bool:
        return bool(self.config_entry.options.get(CONF_EMIT_EVENTS, DEFAULT_EMIT_EVENTS))

    @property
    def event_include_body(self) -> bool:
        return bool(
            self.config_entry.options.get(CONF_EVENT_INCLUDE_BODY, DEFAULT_EVENT_INCLUDE_BODY)
        )

    @property
    def default_room(self) -> str:
        return str(self.config_entry.options.get(CONF_DEFAULT_ROOM, "") or "").strip()

    @property
    def notify_rooms(self) -> list[str]:
        raw = self.config_entry.options.get(CONF_NOTIFY_ROOMS) or []
        return [str(item).strip() for item in raw if str(item).strip()]

    def _merge_room_update(self, room_id: str, room_data: dict[str, Any]) -> RoomSummary:
        room = self._rooms.get(room_id)
        if room is None:
            room = RoomSummary(room_id=room_id, name=room_id)
            self._rooms[room_id] = room

        summary = room_data.get("summary") or {}
        for hero in summary.get("m.heroes") or []:
            if isinstance(hero, str) and hero:
                room.members.add(hero)

        state_events = (room_data.get("state") or {}).get("events") or []
        timeline_events = (room_data.get("timeline") or {}).get("events") or []

        for ev in (*state_events, *timeline_events):
            ev_type = ev.get("type")
            content = ev.get("content") or {}
            if ev_type == "m.room.name" and content.get("name"):
                room.name = str(content["name"])
            elif (
                ev_type == "m.room.canonical_alias"
                and room.name == room_id
                and content.get("alias")
            ):
                room.name = str(content["alias"])
            elif ev_type == "m.room.member":
                state_key = ev.get("state_key")
                membership = content.get("membership")
                if state_key:
                    if membership in ("join", "invite"):
                        room.members.add(str(state_key))
                    elif membership in ("leave", "ban"):
                        room.members.discard(str(state_key))
            elif ev_type == "m.room.message" and isinstance(content.get("body"), str):
                room.last_event_id = str(ev.get("event_id") or "") or room.last_event_id
                room.last_sender = str(ev.get("sender") or "")
                room.last_message = content["body"]
                room.last_ts = int(ev.get("origin_server_ts") or 0)

        # Fallback name from the other DM member if the room has no explicit name.
        if room.name == room_id:
            others = sorted(m for m in room.members if m != self.user_id)
            if others:
                room.name = others[0]

        unread = room_data.get("unread_notifications") or {}
        if "notification_count" in unread:
            room.unread_count = int(unread.get("notification_count") or 0)
        if "highlight_count" in unread:
            room.highlight_count = int(unread.get("highlight_count") or 0)

        network, is_bot = detect_network(room.members, self.user_id)
        room.network = network
        room.is_bridge_bot = is_bot
        return room

    def _build_snapshot(self) -> ConfluoData:
        total_unread = 0
        total_highlights = 0
        unread_by_network: dict[str, int] = {}
        bridges: set[str] = set()
        active_rooms = 0

        for room in self._rooms.values():
            if room.network != "matrix":
                bridges.add(room.network)
            if room.is_bridge_bot:
                continue
            active_rooms += 1
            total_unread += room.unread_count
            total_highlights += room.highlight_count
            if room.unread_count > 0:
                unread_by_network[room.network] = (
                    unread_by_network.get(room.network, 0) + room.unread_count
                )

        return ConfluoData(
            connected=True,
            sliding_sync_supported=self._sliding_sync_supported,
            user_id=self.user_id,
            rooms=dict(self._rooms),
            total_unread=total_unread,
            total_highlights=total_highlights,
            unread_by_network=dict(sorted(unread_by_network.items())),
            detected_bridges=sorted(bridges),
            active_rooms_count=active_rooms,
            last_message=self._last_message,
        )

    async def _backfill_limited_room(
        self,
        room_id: str,
        prev_batch: str,
        *,
        to_token: str | None,
        stop_event_id: str | None,
        max_pages: int = 5,
    ) -> list[IncomingMessage]:
        """Paginate backwards via /messages to recover events skipped by a limited /sync."""
        pages: list[list[IncomingMessage]] = []
        cursor: str | None = prev_batch
        for _ in range(max_pages):
            if not cursor:
                break
            try:
                batch, next_cursor = await self.client.async_room_messages(
                    room_id,
                    cursor,
                    to_token=to_token,
                    limit=50,
                )
            except (ConfluoConnectionError, ConfluoApiError) as err:
                _LOGGER.warning("Failed to backfill limited timeline for %s: %s", room_id, err)
                break
            if not batch:
                break
            if stop_event_id:
                stop_idx = next(
                    (i for i, m in enumerate(batch) if m.event_id == stop_event_id),
                    None,
                )
                if stop_idx is not None:
                    pages.append(batch[stop_idx + 1 :])
                    break
            pages.append(batch)
            if not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor

        # Pages were collected newest-page-first; reverse pages to get chronological order.
        ordered: list[IncomingMessage] = []
        for page in reversed(pages):
            ordered.extend(page)
        return ordered

    async def _async_update_data(self) -> ConfluoData:
        previous_sync_token = self._next_batch
        try:
            if not self._versions_checked:
                versions = await self.client.async_server_versions()
                self._sliding_sync_supported = versions.sliding_sync_supported
                self._versions_checked = True

            sync_res = await self.client.async_sync(since=self._next_batch, timeout_ms=0)
        except ConfluoAuthError as err:
            raise ConfigEntryAuthFailed(f"Confluo authentication failed: {err}") from err
        except (ConfluoConnectionError, ConfluoApiError) as err:
            raise UpdateFailed(f"Error communicating with Confluo backend: {err}") from err

        self._next_batch = sync_res.next_batch

        for room_id in sync_res.left_rooms:
            self._rooms.pop(room_id, None)

        prev_last_events = {
            room_id: room.last_event_id
            for room_id, room in self._rooms.items()
            if room.last_event_id
        }

        for room_id, room_data in sync_res.room_updates.items():
            self._merge_room_update(room_id, room_data)

        all_messages: list[IncomingMessage] = []
        if self._initial_sync_done and sync_res.limited_timelines:
            backfilled_by_room: dict[str, list[IncomingMessage]] = {}
            for room_id, prev_batch in sync_res.limited_timelines.items():
                recovered = await self._backfill_limited_room(
                    room_id,
                    prev_batch,
                    to_token=previous_sync_token,
                    stop_event_id=prev_last_events.get(room_id),
                )
                if recovered:
                    backfilled_by_room[room_id] = recovered

            seen_ids: set[str] = set()
            emitted_backfill: set[str] = set()
            for msg in sync_res.messages:
                if msg.room_id in backfilled_by_room and msg.room_id not in emitted_backfill:
                    emitted_backfill.add(msg.room_id)
                    for old in backfilled_by_room[msg.room_id]:
                        if not old.event_id or old.event_id not in seen_ids:
                            if old.event_id:
                                seen_ids.add(old.event_id)
                            all_messages.append(old)
                if not msg.event_id or msg.event_id not in seen_ids:
                    if msg.event_id:
                        seen_ids.add(msg.event_id)
                    all_messages.append(msg)
            for room_id, recovered in backfilled_by_room.items():
                if room_id not in emitted_backfill:
                    for old in recovered:
                        if not old.event_id or old.event_id not in seen_ids:
                            if old.event_id:
                                seen_ids.add(old.event_id)
                            all_messages.append(old)
        else:
            all_messages = sync_res.messages

        for msg in all_messages:
            if msg.sender == self.user_id:
                continue
            room = self._rooms.get(msg.room_id)
            payload = {
                "config_entry_id": self.config_entry.entry_id,
                "room_id": msg.room_id,
                "room_name": room.name if room else msg.room_id,
                "network": room.network if room else "matrix",
                "is_bridge_bot": room.is_bridge_bot if room else False,
                "event_id": msg.event_id,
                "sender": msg.sender,
                "body": msg.body,
                "msgtype": msg.msgtype,
                "origin_server_ts": msg.origin_server_ts,
            }
            if not payload["is_bridge_bot"] and (
                self._last_message is None
                or msg.origin_server_ts >= self._last_message.get("origin_server_ts", 0)
            ):
                self._last_message = payload
            if self._initial_sync_done and self.emit_events:
                event_payload = payload
                if not self.event_include_body:
                    # The recorder persists event data by default; let users
                    # keep full message bodies out of the HA database while
                    # still receiving the event metadata. The last_message
                    # sensor keeps its own preview regardless.
                    event_payload = {key: value for key, value in payload.items() if key != "body"}
                self.hass.bus.async_fire(EVENT_MESSAGE_RECEIVED, event_payload)

        if not self._initial_sync_done:
            self._initial_sync_done = True

        return self._build_snapshot()
