"""Notify platform for Confluo."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import ConfluoApiError
from .coordinator import ConfluoCoordinator
from .entity import ConfluoEntity
from .sensor import NETWORK_DISPLAY_NAMES
from .services import _resolve_room_id


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Confluo notify entities."""
    coordinator: ConfluoCoordinator = entry.runtime_data
    entities: list[NotifyEntity] = [ConfluoNotifyEntity(coordinator)]

    seen: set[str] = set()
    for target in coordinator.notify_rooms:
        if target not in seen:
            seen.add(target)
            entities.append(ConfluoRoomNotifyEntity(coordinator, target))

    async_add_entities(entities)


class ConfluoNotifyEntity(ConfluoEntity, NotifyEntity):
    """Send notifications to the default Confluo room via Home Assistant notify."""

    _attr_translation_key = "notify"
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, coordinator: ConfluoCoordinator) -> None:
        super().__init__(coordinator, "notify")

    def _resolve_default_room_id(self) -> str:
        target = self.coordinator.default_room
        if not target:
            raise ServiceValidationError(
                "No default room is configured in Confluo options. "
                "Select a default room in integration options or use confluo.send_message."
            )
        if target.startswith("!"):
            return target
        return _resolve_room_id(
            self.coordinator,
            room_id=None,
            room_name=target,
            network=None,
        )

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Send a notification message to the default Confluo room."""
        room_id = self._resolve_default_room_id()
        body = f"{title}\n{message}" if title else message
        try:
            await self.coordinator.client.async_send_message(room_id, body)
        except ConfluoApiError as err:
            raise HomeAssistantError(f"Failed to send Confluo notification: {err}") from err


class ConfluoRoomNotifyEntity(ConfluoEntity, NotifyEntity):
    """Dedicated notify entity bound to a specific Confluo chat selected in options."""

    _attr_supported_features = NotifyEntityFeature.TITLE
    _attr_icon = "mdi:message-arrow-right"

    def __init__(self, coordinator: ConfluoCoordinator, target: str) -> None:
        super().__init__(coordinator, f"notify_{target}")
        self._target = target
        room = (coordinator.data.rooms if coordinator.data else {}).get(target)
        if room is not None:
            net_label = NETWORK_DISPLAY_NAMES.get(room.network, room.network.title())
            self._attr_name = f"Notify {room.name} ({net_label})"
        else:
            self._attr_name = f"Notify {target}"

    @property
    def extra_state_attributes(self) -> dict[str, str]:
        room = (self.coordinator.data.rooms if self.coordinator.data else {}).get(self._target)
        if room is not None:
            return {
                "room_id": room.room_id,
                "room_name": room.name,
                "network": room.network,
            }
        return {"target": self._target}

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Send a notification message to this specific Confluo room."""
        room_id = (
            self._target
            if self._target.startswith("!")
            else _resolve_room_id(
                self.coordinator,
                room_id=None,
                room_name=self._target,
                network=None,
            )
        )
        body = f"{title}\n{message}" if title else message
        try:
            await self.coordinator.client.async_send_message(room_id, body)
        except ConfluoApiError as err:
            raise HomeAssistantError(f"Failed to send Confluo notification: {err}") from err
