"""Sensor platform for Confluo."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import ConfluoCoordinator
from .entity import ConfluoEntity

NETWORK_DISPLAY_NAMES: dict[str, str] = {
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "signal": "Signal",
    "meta": "Messenger",
    "instagram": "Instagram",
    "discord": "Discord",
    "linkedin": "LinkedIn",
    "gmessages": "Google Messages",
    "slack": "Slack",
    "subito": "Subito",
    "vinted": "Vinted",
    "ebay": "eBay",
    "wallapop": "Wallapop",
    "airbnb": "Airbnb",
    "ai": "AI Assistants",
    "matrix": "Matrix",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Confluo sensors."""
    coordinator: ConfluoCoordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        ConfluoUnreadMessagesSensor(coordinator),
        ConfluoActiveRoomsSensor(coordinator),
        ConfluoActiveBridgesSensor(coordinator),
        ConfluoLastMessageSensor(coordinator),
    ]

    tracked_networks: set[str] = set()
    if coordinator.data is not None:
        for net in coordinator.data.detected_bridges:
            tracked_networks.add(net)
            entities.append(ConfluoNetworkUnreadSensor(coordinator, net))

    async_add_entities(entities)

    @callback
    def _async_add_new_network_sensors() -> None:
        if coordinator.data is None:
            return
        new_entities: list[SensorEntity] = []
        for net in coordinator.data.detected_bridges:
            if net not in tracked_networks:
                tracked_networks.add(net)
                new_entities.append(ConfluoNetworkUnreadSensor(coordinator, net))
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_network_sensors))


class ConfluoUnreadMessagesSensor(ConfluoEntity, SensorEntity):
    """Total unread messages across all Confluo networks."""

    _attr_translation_key = "unread_messages"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "messages"

    def __init__(self, coordinator: ConfluoCoordinator) -> None:
        super().__init__(coordinator, "unread_messages")

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return self.coordinator.data.total_unread

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None:
            return {}
        rooms_with_unread = [
            {
                "room_id": r.room_id,
                "name": r.name,
                "network": r.network,
                "unread_count": r.unread_count,
            }
            for r in data.rooms.values()
            if not r.is_bridge_bot and r.unread_count > 0
        ]
        rooms_with_unread.sort(key=lambda item: (-item["unread_count"], item["name"]))
        return {
            "highlights": data.total_highlights,
            "by_network": data.unread_by_network,
            "rooms_with_unread": rooms_with_unread[:25],
        }


class ConfluoActiveRoomsSensor(ConfluoEntity, SensorEntity):
    """Number of active (non-bot) joined rooms."""

    _attr_translation_key = "active_rooms"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "rooms"

    def __init__(self, coordinator: ConfluoCoordinator) -> None:
        super().__init__(coordinator, "active_rooms")

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return self.coordinator.data.active_rooms_count


class ConfluoActiveBridgesSensor(ConfluoEntity, SensorEntity):
    """Number of active bridged networks detected from joined rooms."""

    _attr_translation_key = "active_bridges"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "bridges"

    def __init__(self, coordinator: ConfluoCoordinator) -> None:
        super().__init__(coordinator, "active_bridges")

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return len(self.coordinator.data.detected_bridges)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        return {"bridges": data.detected_bridges if data else []}


class ConfluoLastMessageSensor(ConfluoEntity, SensorEntity):
    """Preview and metadata of the most recent incoming message."""

    _attr_translation_key = "last_message"

    def __init__(self, coordinator: ConfluoCoordinator) -> None:
        super().__init__(coordinator, "last_message")

    @property
    def native_value(self) -> str | None:
        data = self.coordinator.data
        if data is None or not data.last_message:
            return None
        body = str(data.last_message.get("body") or "")
        return body[:200] if len(body) > 200 else body

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None or not data.last_message:
            return {}
        msg = data.last_message
        full_body = str(msg.get("body") or "")
        return {
            "room_id": msg.get("room_id"),
            "room_name": msg.get("room_name"),
            "network": msg.get("network"),
            "sender": msg.get("sender"),
            "event_id": msg.get("event_id"),
            "origin_server_ts": msg.get("origin_server_ts"),
            "body": full_body[:4000] if len(full_body) > 4000 else full_body,
        }


class ConfluoNetworkUnreadSensor(ConfluoEntity, SensorEntity):
    """Unread message count for a specific detected Confluo bridge network."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "messages"
    _attr_icon = "mdi:message-badge-outline"

    def __init__(self, coordinator: ConfluoCoordinator, network: str) -> None:
        super().__init__(coordinator, f"unread_{network}")
        self._network = network
        label = NETWORK_DISPLAY_NAMES.get(network, network.title())
        self._attr_name = f"Unread {label}"

    @property
    def native_value(self) -> int:
        if self.coordinator.data is None:
            return 0
        return int(self.coordinator.data.unread_by_network.get(self._network, 0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None:
            return {"network": self._network, "rooms": []}
        rooms = [
            {
                "room_id": r.room_id,
                "name": r.name,
                "unread_count": r.unread_count,
            }
            for r in data.rooms.values()
            if not r.is_bridge_bot and r.network == self._network and r.unread_count > 0
        ]
        rooms.sort(key=lambda item: (-item["unread_count"], item["name"]))
        return {
            "network": self._network,
            "rooms": rooms[:20],
        }
