"""Services (actions) for the Confluo integration."""

from __future__ import annotations

from difflib import SequenceMatcher
import mimetypes
from pathlib import Path
import re
from typing import Any
import unicodedata

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
import voluptuous as vol

from .api import ConfluoApiError, RoomSummary
from .const import (
    ATTR_CAMERA_ENTITY_ID,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_EMOJI,
    ATTR_EVENT_ID,
    ATTR_FILENAME,
    ATTR_FORMATTED_MESSAGE,
    ATTR_INCLUDE_BOTS,
    ATTR_MEDIA_PATH,
    ATTR_MESSAGE,
    ATTR_MSGTYPE,
    ATTR_NETWORK,
    ATTR_ONLY_UNREAD,
    ATTR_ROOM_ID,
    ATTR_ROOM_NAME,
    ATTR_SEARCH,
    DOMAIN,
    SERVICE_LIST_ROOMS,
    SERVICE_MARK_READ,
    SERVICE_REACT,
    SERVICE_REPLY_MESSAGE,
    SERVICE_SEND_MESSAGE,
)
from .coordinator import ConfluoCoordinator

SEND_MESSAGE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ROOM_ID): str,
        vol.Optional(ATTR_ROOM_NAME): str,
        vol.Optional(ATTR_NETWORK): str,
        vol.Optional(ATTR_MESSAGE): str,
        vol.Optional(ATTR_FORMATTED_MESSAGE): str,
        vol.Optional(ATTR_MSGTYPE, default="m.text"): vol.In(["m.text", "m.notice"]),
        vol.Optional(ATTR_MEDIA_PATH): str,
        vol.Optional(ATTR_CAMERA_ENTITY_ID): str,
        vol.Optional(ATTR_FILENAME): str,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
    }
)

REPLY_MESSAGE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ROOM_ID): str,
        vol.Optional(ATTR_ROOM_NAME): str,
        vol.Optional(ATTR_NETWORK): str,
        vol.Required(ATTR_EVENT_ID): str,
        vol.Required(ATTR_MESSAGE): str,
        vol.Optional(ATTR_FORMATTED_MESSAGE): str,
        vol.Optional(ATTR_MSGTYPE, default="m.text"): vol.In(["m.text", "m.notice"]),
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
    }
)

REACT_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ROOM_ID): str,
        vol.Optional(ATTR_ROOM_NAME): str,
        vol.Optional(ATTR_NETWORK): str,
        vol.Required(ATTR_EVENT_ID): str,
        vol.Required(ATTR_EMOJI): str,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
    }
)

MARK_READ_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_ROOM_ID): str,
        vol.Optional(ATTR_ROOM_NAME): str,
        vol.Optional(ATTR_NETWORK): str,
        vol.Optional(ATTR_EVENT_ID): str,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
    }
)

LIST_ROOMS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_NETWORK): str,
        vol.Optional(ATTR_SEARCH): str,
        vol.Optional(ATTR_ONLY_UNREAD, default=False): bool,
        vol.Optional(ATTR_INCLUDE_BOTS, default=False): bool,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
    }
)

FUZZY_MIN_SCORE = 0.65
FUZZY_MIN_MARGIN = 0.10
_NON_ALNUM_RE = re.compile(r"[^\w\s]+", re.UNICODE)


def _normalize_text(value: str) -> str:
    """Fold accents, case, punctuation, and extra whitespace for fuzzy room matching."""
    decomposed = unicodedata.normalize("NFKD", value)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = _NON_ALNUM_RE.sub(" ", without_marks.casefold())
    return " ".join(cleaned.split())


def _score_room_match(query_norm: str, room_name: str) -> float:
    """Score how closely room_name matches query_norm in [0.0, 1.0]."""
    name_norm = _normalize_text(room_name)
    if not query_norm or not name_norm:
        return 0.0
    if name_norm == query_norm:
        return 1.0
    if query_norm in name_norm:
        # Prefer tighter substring matches while staying strictly below exact (1.0).
        return 0.85 + 0.14 * (len(query_norm) / max(len(name_norm), 1))
    full_ratio = SequenceMatcher(None, query_norm, name_norm).ratio()
    tokens = name_norm.split()
    best_token = max(
        (SequenceMatcher(None, query_norm, tok).ratio() for tok in tokens), default=0.0
    )
    return max(full_ratio, best_token * 0.92)


def fuzzy_filter_rooms(
    rooms: list[RoomSummary],
    query: str,
    *,
    min_score: float = 0.55,
) -> list[tuple[float, RoomSummary]]:
    """Return rooms matching query sorted by descending fuzzy score."""
    query_norm = _normalize_text(query)
    if not query_norm:
        return [(1.0, r) for r in rooms]
    scored = [
        (score, r) for r in rooms if (score := _score_room_match(query_norm, r.name)) >= min_score
    ]
    scored.sort(key=lambda item: (-item[0], item[1].name.casefold()))
    return scored


def _select_coordinator(
    hass: HomeAssistant,
    config_entry_id: str | None,
) -> ConfluoCoordinator:
    coordinators: dict[str, ConfluoCoordinator] = {
        entry.entry_id: entry.runtime_data
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
        and getattr(entry, "runtime_data", None) is not None
    }
    if not coordinators:
        raise ServiceValidationError("No Confluo backend is configured.")
    if config_entry_id:
        if config_entry_id not in coordinators:
            raise ServiceValidationError(f"Unknown Confluo config entry: {config_entry_id}")
        return coordinators[config_entry_id]
    if len(coordinators) > 1:
        raise ServiceValidationError(
            "Multiple Confluo accounts are configured; specify config_entry_id."
        )
    return next(iter(coordinators.values()))


def _resolve_room_id(
    coordinator: ConfluoCoordinator,
    *,
    room_id: str | None,
    room_name: str | None,
    network: str | None,
) -> str:
    if room_id:
        return room_id
    if not room_name:
        raise ServiceValidationError("Provide either room_id or room_name.")

    data = coordinator.data
    if data is None:
        raise HomeAssistantError("Confluo room list has not synced yet.")

    net_filter = network.strip().lower() if network else None
    candidates = [
        room
        for room in data.rooms.values()
        if net_filter is None or room.network.lower() == net_filter
    ]

    # 1. Exact normalized match (prioritize non-bot chats if both exist).
    query_norm = _normalize_text(room_name)
    exact = [room for room in candidates if _normalize_text(room.name) == query_norm]
    if len(exact) == 1:
        return exact[0].room_id
    if len(exact) > 1:
        non_bots = [r for r in exact if not r.is_bridge_bot]
        if len(non_bots) == 1:
            return non_bots[0].room_id
        opts = ", ".join(f"{r.name} ({r.network})" for r in exact[:5])
        raise ServiceValidationError(
            f"Multiple Confluo rooms matched '{room_name}' ({opts}); "
            "pass room_id or network to disambiguate."
        )

    # 2. Substring match (excluding bridge bots unless no human rooms match).
    human_candidates = [r for r in candidates if not r.is_bridge_bot]
    pool = human_candidates or candidates
    substr = [r for r in pool if query_norm and query_norm in _normalize_text(r.name)]
    if len(substr) == 1:
        return substr[0].room_id
    if len(substr) > 1:
        opts = ", ".join(f"{r.name} ({r.network})" for r in substr[:5])
        raise ServiceValidationError(
            f"Multiple Confluo rooms matched '{room_name}' ({opts}); "
            "pass a more specific room_name, network, or room_id."
        )

    # 3. Fuzzy match via SequenceMatcher with safety margin against ambiguity.
    scored = fuzzy_filter_rooms(pool, room_name, min_score=FUZZY_MIN_SCORE)
    if len(scored) == 1:
        return scored[0][1].room_id
    if len(scored) > 1:
        top_score, top_room = scored[0]
        second_score = scored[1][0]
        if top_score - second_score >= FUZZY_MIN_MARGIN:
            return top_room.room_id
        opts = ", ".join(f"{r.name} ({r.network})" for _, r in scored[:5])
        raise ServiceValidationError(
            f"Ambiguous fuzzy match for '{room_name}' (closest: {opts}); "
            "pass a more specific room_name, network, or room_id."
        )

    raise ServiceValidationError(
        f"No Confluo room matched name '{room_name}'"
        + (f" on network '{network}'" if network else "")
        + "."
    )


MAX_MEDIA_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MiB safety cap


async def _async_get_camera_image(hass: HomeAssistant, camera_entity_id: str) -> Any:
    """Lazy-import camera component to avoid requiring camera dependencies at load time."""
    from homeassistant.components.camera import async_get_image

    return await async_get_image(hass, camera_entity_id)


def _read_media_file(path_str: str) -> tuple[bytes, str]:
    path = Path(path_str)
    if not path.is_file():
        raise FileNotFoundError(path_str)
    size = path.stat().st_size
    if size > MAX_MEDIA_UPLOAD_BYTES:
        raise ValueError(
            f"Media file '{path_str}' is {size} bytes, "
            f"exceeding the {MAX_MEDIA_UPLOAD_BYTES}-byte limit."
        )
    return path.read_bytes(), path.name


async def _load_media(
    hass: HomeAssistant,
    *,
    media_path: str | None,
    camera_entity_id: str | None,
    filename_override: str | None,
) -> tuple[bytes, str, str]:
    if media_path and camera_entity_id:
        raise ServiceValidationError("Specify either media_path or camera_entity_id, not both.")

    if camera_entity_id:
        try:
            image = await _async_get_camera_image(hass, camera_entity_id)
        except Exception as err:
            raise HomeAssistantError(
                f"Failed to capture snapshot from {camera_entity_id}: {err}"
            ) from err
        raw_ct = image.content_type or "image/jpeg"
        content_type = raw_ct.split(";", 1)[0].strip().lower() or "image/jpeg"
        ext = mimetypes.guess_extension(content_type) or ".jpg"
        default_name = f"{camera_entity_id.replace('.', '_')}{ext}"
        return bytes(image.content), content_type, filename_override or default_name

    assert media_path is not None
    allowed = await hass.async_add_executor_job(hass.config.is_allowed_path, media_path)
    if not allowed:
        raise ServiceValidationError(
            f"Path '{media_path}' is not in Home Assistant's allowlist_external_dirs."
        )
    try:
        payload, default_name = await hass.async_add_executor_job(_read_media_file, media_path)
    except FileNotFoundError as err:
        raise ServiceValidationError(f"Media file '{media_path}' does not exist.") from err
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    guessed_type, _ = mimetypes.guess_type(default_name)
    content_type = guessed_type or "application/octet-stream"
    return payload, content_type, filename_override or default_name


def async_register_services(hass: HomeAssistant) -> None:
    """Register Confluo domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_SEND_MESSAGE):
        return

    async def handle_send_message(call: ServiceCall) -> ServiceResponse:
        coordinator = _select_coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        target_room_id = _resolve_room_id(
            coordinator,
            room_id=call.data.get(ATTR_ROOM_ID),
            room_name=call.data.get(ATTR_ROOM_NAME),
            network=call.data.get(ATTR_NETWORK),
        )
        media_path = call.data.get(ATTR_MEDIA_PATH)
        camera_entity_id = call.data.get(ATTR_CAMERA_ENTITY_ID)
        message = call.data.get(ATTR_MESSAGE)

        if not media_path and not camera_entity_id and not message:
            raise ServiceValidationError("Provide message, media_path, or camera_entity_id.")

        try:
            if media_path or camera_entity_id:
                payload, content_type, filename = await _load_media(
                    hass,
                    media_path=media_path,
                    camera_entity_id=camera_entity_id,
                    filename_override=call.data.get(ATTR_FILENAME),
                )
                mxc_url = await coordinator.client.async_upload_media(
                    payload,
                    content_type=content_type,
                    filename=filename,
                )
                event_id = await coordinator.client.async_send_media(
                    target_room_id,
                    mxc_url,
                    filename=filename,
                    content_type=content_type,
                    size=len(payload),
                    caption=message,
                )
            else:
                assert message is not None
                event_id = await coordinator.client.async_send_message(
                    target_room_id,
                    message,
                    msgtype=call.data[ATTR_MSGTYPE],
                    formatted_body=call.data.get(ATTR_FORMATTED_MESSAGE),
                )
        except ConfluoApiError as err:
            raise HomeAssistantError(f"Failed to send Confluo message: {err}") from err

        return {
            "room_id": target_room_id,
            "event_id": event_id,
        }

    async def handle_reply_message(call: ServiceCall) -> ServiceResponse:
        coordinator = _select_coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        target_room_id = _resolve_room_id(
            coordinator,
            room_id=call.data.get(ATTR_ROOM_ID),
            room_name=call.data.get(ATTR_ROOM_NAME),
            network=call.data.get(ATTR_NETWORK),
        )
        try:
            event_id = await coordinator.client.async_reply_message(
                target_room_id,
                call.data[ATTR_EVENT_ID],
                call.data[ATTR_MESSAGE],
                msgtype=call.data[ATTR_MSGTYPE],
                formatted_body=call.data.get(ATTR_FORMATTED_MESSAGE),
            )
        except ConfluoApiError as err:
            raise HomeAssistantError(f"Failed to reply to Confluo message: {err}") from err

        return {
            "room_id": target_room_id,
            "event_id": event_id,
        }

    async def handle_react(call: ServiceCall) -> ServiceResponse:
        coordinator = _select_coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        target_room_id = _resolve_room_id(
            coordinator,
            room_id=call.data.get(ATTR_ROOM_ID),
            room_name=call.data.get(ATTR_ROOM_NAME),
            network=call.data.get(ATTR_NETWORK),
        )
        try:
            event_id = await coordinator.client.async_react(
                target_room_id,
                call.data[ATTR_EVENT_ID],
                call.data[ATTR_EMOJI],
            )
        except ConfluoApiError as err:
            raise HomeAssistantError(f"Failed to react to Confluo message: {err}") from err

        return {
            "room_id": target_room_id,
            "event_id": event_id,
        }

    async def handle_mark_read(call: ServiceCall) -> None:
        coordinator = _select_coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        target_room_id = _resolve_room_id(
            coordinator,
            room_id=call.data.get(ATTR_ROOM_ID),
            room_name=call.data.get(ATTR_ROOM_NAME),
            network=call.data.get(ATTR_NETWORK),
        )
        event_id = call.data.get(ATTR_EVENT_ID)
        if not event_id:
            room = (coordinator.data.rooms if coordinator.data else {}).get(target_room_id)
            event_id = room.last_event_id if room else None
        if not event_id:
            raise ServiceValidationError(
                "Provide event_id or wait until a message has been synced for this room."
            )
        try:
            await coordinator.client.async_mark_read(target_room_id, event_id)
        except ConfluoApiError as err:
            raise HomeAssistantError(f"Failed to mark Confluo room read: {err}") from err

    async def handle_list_rooms(call: ServiceCall) -> ServiceResponse:
        coordinator = _select_coordinator(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        data = coordinator.data
        if data is None:
            return {"rooms": []}

        net_filter = call.data.get(ATTR_NETWORK)
        net_lower = net_filter.strip().lower() if net_filter else None
        search_query = str(call.data.get(ATTR_SEARCH) or "").strip()
        only_unread = bool(call.data.get(ATTR_ONLY_UNREAD, False))
        include_bots = bool(call.data.get(ATTR_INCLUDE_BOTS, False))

        filtered_rooms = [
            room
            for room in data.rooms.values()
            if (include_bots or not room.is_bridge_bot)
            and (not net_lower or room.network.lower() == net_lower)
            and (not only_unread or room.unread_count > 0)
        ]

        if search_query:
            ordered = [room for _, room in fuzzy_filter_rooms(filtered_rooms, search_query)]
        else:
            ordered = sorted(
                filtered_rooms,
                key=lambda r: (-r.unread_count, r.name.lower()),
            )

        items: list[dict[str, Any]] = [
            {
                "room_id": room.room_id,
                "name": room.name,
                "network": room.network,
                "is_bridge_bot": room.is_bridge_bot,
                "unread_count": room.unread_count,
                "highlight_count": room.highlight_count,
                "last_event_id": room.last_event_id,
            }
            for room in ordered
        ]
        return {"rooms": items}

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_MESSAGE,
        handle_send_message,
        schema=SEND_MESSAGE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REPLY_MESSAGE,
        handle_reply_message,
        schema=REPLY_MESSAGE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REACT,
        handle_react,
        schema=REACT_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_MARK_READ,
        handle_mark_read,
        schema=MARK_READ_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_LIST_ROOMS,
        handle_list_rooms,
        schema=LIST_ROOMS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
