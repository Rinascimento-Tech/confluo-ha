"""Binary sensor platform for Confluo."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_HOMESERVER_URL, CONF_USER_ID
from .coordinator import ConfluoCoordinator
from .entity import ConfluoEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Confluo binary sensors."""
    coordinator: ConfluoCoordinator = entry.runtime_data
    async_add_entities([ConfluoConnectivityBinarySensor(coordinator)])


class ConfluoConnectivityBinarySensor(ConfluoEntity, BinarySensorEntity):
    """Connectivity sensor for the Confluo Matrix backend."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "backend_connected"

    def __init__(self, coordinator: ConfluoCoordinator) -> None:
        super().__init__(coordinator, "backend_connected")

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.last_update_success and self.coordinator.data is not None)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        entry = self.coordinator.config_entry
        data = self.coordinator.data
        return {
            "homeserver_url": entry.data.get(CONF_HOMESERVER_URL, ""),
            "user_id": entry.data.get(CONF_USER_ID, ""),
            "sliding_sync_supported": data.sliding_sync_supported if data else False,
            "detected_bridges": data.detected_bridges if data else [],
        }
