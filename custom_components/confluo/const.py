"""Constants for the Confluo integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "confluo"

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.NOTIFY,
    Platform.SENSOR,
]

CONF_HOMESERVER_URL = "homeserver_url"
CONF_ACCESS_TOKEN = "access_token"
CONF_USER_ID = "user_id"
CONF_DEVICE_ID = "device_id"
CONF_VERIFY_SSL = "verify_ssl"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_EMIT_EVENTS = "emit_events"
CONF_EVENT_INCLUDE_BODY = "event_include_body"
CONF_DEFAULT_ROOM = "default_room"
CONF_NOTIFY_ROOMS = "notify_rooms"

DEFAULT_HOMESERVER_URL = "http://local-confluo-synapse:8008"
DEFAULT_VERIFY_SSL = True
DEFAULT_SCAN_INTERVAL = 30
DEFAULT_EMIT_EVENTS = True
DEFAULT_EVENT_INCLUDE_BODY = True

EVENT_MESSAGE_RECEIVED = "confluo_message_received"

SERVICE_SEND_MESSAGE = "send_message"
SERVICE_REPLY_MESSAGE = "reply_message"
SERVICE_REACT = "react"
SERVICE_MARK_READ = "mark_read"
SERVICE_LIST_ROOMS = "list_rooms"

ATTR_ROOM_ID = "room_id"
ATTR_ROOM_NAME = "room_name"
ATTR_NETWORK = "network"
ATTR_MESSAGE = "message"
ATTR_FORMATTED_MESSAGE = "formatted_message"
ATTR_MSGTYPE = "msgtype"
ATTR_MEDIA_PATH = "media_path"
ATTR_CAMERA_ENTITY_ID = "camera_entity_id"
ATTR_FILENAME = "filename"
ATTR_EVENT_ID = "event_id"
ATTR_EMOJI = "emoji"
ATTR_ONLY_UNREAD = "only_unread"
ATTR_INCLUDE_BOTS = "include_bots"
ATTR_SEARCH = "search"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"

# Prefix / exact localpart heuristics aligned with Confluo Android's BridgeNetworkDetector.
BRIDGE_BOT_LOCALPARTS: dict[str, str] = {
    "whatsappbot": "whatsapp",
    "telegrambot": "telegram",
    "signalbot": "signal",
    "metabot": "meta",
    "messengerbot": "meta",
    "instagrambot": "instagram",
    "discordbot": "discord",
    "linkedinbot": "linkedin",
    "gmessagesbot": "gmessages",
    "slackbot": "slack",
    "subitobot": "subito",
    "vintedbot": "vinted",
    "ebaybot": "ebay",
    "wallapopbot": "wallapop",
    "airbnbbot": "airbnb",
    "claudebot": "ai",
    "chatgptbot": "ai",
    "grokbot": "ai",
    "musebot": "ai",
}

BRIDGE_GHOST_PREFIXES: tuple[tuple[str, str], ...] = (
    ("whatsapp_", "whatsapp"),
    ("telegram_", "telegram"),
    ("signal_", "signal"),
    ("meta_", "meta"),
    ("messenger_", "meta"),
    ("instagram_", "instagram"),
    ("discord_", "discord"),
    ("linkedin_", "linkedin"),
    ("gmessages_", "gmessages"),
    ("slack_", "slack"),
    ("subito_", "subito"),
    ("vinted_", "vinted"),
    ("ebay_", "ebay"),
    ("wallapop_", "wallapop"),
    ("airbnb_", "airbnb"),
)
