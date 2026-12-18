"""End-to-end tests for Confluo entities, events, and services."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import Event, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.confluo.api import IncomingMessage, ServerVersions, SyncResult
from custom_components.confluo.const import (
    ATTR_CAMERA_ENTITY_ID,
    ATTR_EMOJI,
    ATTR_EVENT_ID,
    ATTR_MESSAGE,
    ATTR_NETWORK,
    ATTR_ONLY_UNREAD,
    ATTR_ROOM_NAME,
    ATTR_SEARCH,
    CONF_ACCESS_TOKEN,
    CONF_DEFAULT_ROOM,
    CONF_EVENT_INCLUDE_BODY,
    CONF_HOMESERVER_URL,
    CONF_NOTIFY_ROOMS,
    CONF_USER_ID,
    CONF_VERIFY_SSL,
    DOMAIN,
    EVENT_MESSAGE_RECEIVED,
    SERVICE_LIST_ROOMS,
    SERVICE_MARK_READ,
    SERVICE_REACT,
    SERVICE_REPLY_MESSAGE,
    SERVICE_SEND_MESSAGE,
)


def _initial_sync() -> SyncResult:
    return SyncResult(
        next_batch="s1",
        left_rooms=[],
        messages=[],
        room_updates={
            "!wa1:example.com": {
                "state": {
                    "events": [
                        {"type": "m.room.name", "content": {"name": "Family Group"}},
                        {
                            "type": "m.room.member",
                            "state_key": "@alice:example.com",
                            "content": {"membership": "join"},
                        },
                        {
                            "type": "m.room.member",
                            "state_key": "@whatsapp_39111:example.com",
                            "content": {"membership": "join"},
                        },
                    ]
                },
                "unread_notifications": {"notification_count": 3, "highlight_count": 1},
                "timeline": {"events": []},
            },
            "!bot1:example.com": {
                "state": {
                    "events": [
                        {"type": "m.room.name", "content": {"name": "WhatsApp Bridge Bot"}},
                        {
                            "type": "m.room.member",
                            "state_key": "@alice:example.com",
                            "content": {"membership": "join"},
                        },
                        {
                            "type": "m.room.member",
                            "state_key": "@whatsappbot:example.com",
                            "content": {"membership": "join"},
                        },
                    ]
                },
                "unread_notifications": {"notification_count": 9, "highlight_count": 0},
                "timeline": {"events": []},
            },
            "!tg1:example.com": {
                "state": {
                    "events": [
                        {"type": "m.room.name", "content": {"name": "Dev Chat"}},
                        {
                            "type": "m.room.member",
                            "state_key": "@alice:example.com",
                            "content": {"membership": "join"},
                        },
                        {
                            "type": "m.room.member",
                            "state_key": "@telegram_99:example.com",
                            "content": {"membership": "join"},
                        },
                    ]
                },
                "unread_notifications": {"notification_count": 0, "highlight_count": 0},
                "timeline": {"events": []},
            },
        },
    )


async def test_setup_entities_services_and_events(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="@alice:example.com",
        title="Confluo (@alice:example.com)",
        data={
            CONF_HOMESERVER_URL: "https://matrix.example.com",
            CONF_USER_ID: "@alice:example.com",
            CONF_ACCESS_TOKEN: "syt_tok",
            CONF_VERIFY_SSL: True,
        },
        options={
            CONF_DEFAULT_ROOM: "!wa1:example.com",
            CONF_NOTIFY_ROOMS: ["!tg1:example.com"],
        },
    )
    entry.add_to_hass(hass)

    send_mock = AsyncMock(return_value="$sent123")
    reply_mock = AsyncMock(return_value="$rep123")
    react_mock = AsyncMock(return_value="$react123")
    mark_read_mock = AsyncMock(return_value=None)
    upload_mock = AsyncMock(return_value="mxc://example.com/snap1")
    send_media_mock = AsyncMock(return_value="$media123")
    second_sync = SyncResult(
        next_batch="s2",
        left_rooms=[],
        room_updates={
            "!wa1:example.com": {
                "unread_notifications": {"notification_count": 4, "highlight_count": 1},
                "timeline": {
                    "events": [
                        {
                            "type": "m.room.message",
                            "event_id": "$msg42",
                            "sender": "@whatsapp_39111:example.com",
                            "origin_server_ts": 1700000000000,
                            "content": {"msgtype": "m.text", "body": "On my way home"},
                        }
                    ]
                },
            }
        },
        messages=[
            IncomingMessage(
                room_id="!wa1:example.com",
                event_id="$msg42",
                sender="@whatsapp_39111:example.com",
                body="On my way home",
                msgtype="m.text",
                origin_server_ts=1700000000000,
            )
        ],
    )

    with (
        patch(
            "custom_components.confluo.api.ConfluoClient.async_server_versions",
            return_value=ServerVersions(versions=["v1.12"], sliding_sync_supported=True),
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_sync",
            side_effect=[_initial_sync(), second_sync],
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_send_message",
            send_mock,
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_reply_message",
            reply_mock,
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_react",
            react_mock,
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_mark_read",
            mark_read_mock,
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_upload_media",
            upload_mock,
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_send_media",
            send_media_mock,
        ),
        patch(
            "custom_components.confluo.services._async_get_camera_image",
            return_value=MagicMock(content=b"\xff\xd8\xff", content_type="image/jpeg"),
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # Check sensors: bridge bot unread (9) must be excluded from total unread (3).
        unread_state = hass.states.get("sensor.confluo_alice_example_com_unread_messages")
        assert unread_state is not None
        assert unread_state.state == "3"
        assert unread_state.attributes["by_network"] == {"whatsapp": 3}

        rooms_state = hass.states.get("sensor.confluo_alice_example_com_active_rooms")
        assert rooms_state is not None
        assert rooms_state.state == "2"

        bridges_state = hass.states.get("sensor.confluo_alice_example_com_active_bridges")
        assert bridges_state is not None
        assert bridges_state.state == "2"
        assert bridges_state.attributes["bridges"] == ["telegram", "whatsapp"]

        conn_state = hass.states.get("binary_sensor.confluo_alice_example_com_backend_connected")
        assert conn_state is not None
        assert conn_state.state == "on"
        assert conn_state.attributes["sliding_sync_supported"] is True

        # Service: confluo.send_message by fuzzy room_name (typo tolerance) + network.
        resp = await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_MESSAGE,
            {
                ATTR_ROOM_NAME: "Famly Grp",
                ATTR_NETWORK: "whatsapp",
                ATTR_MESSAGE: "Dinner is ready!",
            },
            blocking=True,
            return_response=True,
        )
        assert resp == {"room_id": "!wa1:example.com", "event_id": "$sent123"}
        send_mock.assert_awaited_once_with(
            "!wa1:example.com",
            "Dinner is ready!",
            msgtype="m.text",
            formatted_body=None,
        )

        # Service: confluo.list_rooms with fuzzy search.
        listed = await hass.services.async_call(
            DOMAIN,
            SERVICE_LIST_ROOMS,
            {ATTR_SEARCH: "famly", ATTR_ONLY_UNREAD: True},
            blocking=True,
            return_response=True,
        )
        assert listed == {
            "rooms": [
                {
                    "room_id": "!wa1:example.com",
                    "name": "Family Group",
                    "network": "whatsapp",
                    "is_bridge_bot": False,
                    "unread_count": 3,
                    "highlight_count": 1,
                    "last_event_id": None,
                }
            ]
        }

        # Per-network unread sensors created automatically.
        wa_unread = hass.states.get("sensor.confluo_alice_example_com_unread_whatsapp")
        assert wa_unread is not None
        assert wa_unread.state == "3"

        # Camera snapshot via confluo.send_message.
        media_resp = await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_MESSAGE,
            {
                ATTR_ROOM_NAME: "Family Group",
                ATTR_CAMERA_ENTITY_ID: "camera.front_door",
                ATTR_MESSAGE: "Motion detected",
            },
            blocking=True,
            return_response=True,
        )
        assert media_resp == {"room_id": "!wa1:example.com", "event_id": "$media123"}
        upload_mock.assert_awaited_once()
        send_media_mock.assert_awaited_once()

        # Reply, react, and notify entity.
        rep_resp = await hass.services.async_call(
            DOMAIN,
            SERVICE_REPLY_MESSAGE,
            {
                ATTR_ROOM_NAME: "Family Group",
                ATTR_EVENT_ID: "$msg42",
                ATTR_MESSAGE: "Opening gate",
            },
            blocking=True,
            return_response=True,
        )
        assert rep_resp == {"room_id": "!wa1:example.com", "event_id": "$rep123"}

        react_resp = await hass.services.async_call(
            DOMAIN,
            SERVICE_REACT,
            {
                ATTR_ROOM_NAME: "Family Group",
                ATTR_EVENT_ID: "$msg42",
                ATTR_EMOJI: "✅",
            },
            blocking=True,
            return_response=True,
        )
        assert react_resp == {"room_id": "!wa1:example.com", "event_id": "$react123"}

        await hass.services.async_call(
            "notify",
            "send_message",
            {
                "entity_id": "notify.confluo_alice_example_com_notify",
                "title": "Alarm",
                "message": "Armed",
            },
            blocking=True,
        )
        # Dedicated per-room notify entity created from notify_rooms option.
        await hass.services.async_call(
            "notify",
            "send_message",
            {
                "entity_id": "notify.confluo_alice_example_com_notify_dev_chat_telegram",
                "message": "Deploy OK",
            },
            blocking=True,
        )
        assert send_mock.await_count == 3

        # Second sync fires confluo_message_received event and updates last_message sensor.
        received: list[Event] = []
        hass.bus.async_listen(EVENT_MESSAGE_RECEIVED, received.append)

        coordinator = hass.data[DOMAIN][entry.entry_id]
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(received) == 1
        assert received[0].data["room_id"] == "!wa1:example.com"
        assert received[0].data["network"] == "whatsapp"
        assert received[0].data["body"] == "On my way home"

        last_msg = hass.states.get("sensor.confluo_alice_example_com_last_message")
        assert last_msg is not None
        assert last_msg.state == "On my way home"
        assert last_msg.attributes["event_id"] == "$msg42"

        # Mark room read using latest synced event_id automatically.
        await hass.services.async_call(
            DOMAIN,
            SERVICE_MARK_READ,
            {ATTR_ROOM_NAME: "Family Group"},
            blocking=True,
        )
        mark_read_mock.assert_awaited_once_with("!wa1:example.com", "$msg42")

        # Unload cleanly removes services.
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert not hass.services.has_service(DOMAIN, SERVICE_SEND_MESSAGE)


async def test_event_omits_body_when_option_disabled(hass: HomeAssistant) -> None:
    """With event_include_body off, events carry metadata but no message text.

    The recorder persists event data by default, so this keeps full message
    bodies out of the HA database. The last_message sensor preview is
    unaffected.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="@alice:example.com",
        title="Confluo (@alice:example.com)",
        data={
            CONF_HOMESERVER_URL: "https://matrix.example.com",
            CONF_USER_ID: "@alice:example.com",
            CONF_ACCESS_TOKEN: "tok123",
            CONF_VERIFY_SSL: True,
        },
        options={CONF_EVENT_INCLUDE_BODY: False},
    )
    entry.add_to_hass(hass)

    second_sync = SyncResult(
        next_batch="s2",
        left_rooms=[],
        room_updates={},
        messages=[
            IncomingMessage(
                room_id="!wa1:example.com",
                event_id="$msg42",
                sender="@whatsapp_39111:example.com",
                body="On my way home",
                msgtype="m.text",
                origin_server_ts=1700000000000,
            )
        ],
    )

    with (
        patch(
            "custom_components.confluo.api.ConfluoClient.async_server_versions",
            return_value=ServerVersions(versions=["v1.12"], sliding_sync_supported=True),
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_sync",
            side_effect=[_initial_sync(), second_sync],
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        received: list[Event] = []
        hass.bus.async_listen(EVENT_MESSAGE_RECEIVED, received.append)

        coordinator = hass.data[DOMAIN][entry.entry_id]
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert len(received) == 1
        assert "body" not in received[0].data
        assert received[0].data["room_id"] == "!wa1:example.com"
        assert received[0].data["event_id"] == "$msg42"
        assert received[0].data["sender"] == "@whatsapp_39111:example.com"

        # The last_message sensor preview still works.
        last_msg = hass.states.get("sensor.confluo_alice_example_com_last_message")
        assert last_msg is not None
        assert last_msg.state == "On my way home"
