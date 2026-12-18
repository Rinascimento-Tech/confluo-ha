"""The Confluo integration for Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import ConfluoApiError, ConfluoClient
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_HOMESERVER_URL,
    CONF_VERIFY_SSL,
    DEFAULT_VERIFY_SSL,
    PLATFORMS,
)
from .coordinator import ConfluoCoordinator
from .services import async_register_services

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register Confluo services once, independent of config entries."""
    async_register_services(hass)
    return True


def _client_for_entry(hass: HomeAssistant, entry: ConfigEntry) -> ConfluoClient:
    verify_ssl = bool(entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
    session = async_get_clientsession(hass, verify_ssl=verify_ssl)
    return ConfluoClient(
        session,
        entry.data[CONF_HOMESERVER_URL],
        access_token=entry.data.get(CONF_ACCESS_TOKEN),
        verify_ssl=verify_ssl,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Confluo from a config entry."""
    client = _client_for_entry(hass, entry)
    coordinator = ConfluoCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Confluo config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Log out of Matrix when the entry is removed, dropping its device."""
    if not entry.data.get(CONF_ACCESS_TOKEN):
        return
    client = _client_for_entry(hass, entry)
    try:
        await client.async_logout()
    except ConfluoApiError as err:
        # Removal must not be blocked by an unreachable homeserver or an
        # already-invalid token; the device can be removed manually there.
        _LOGGER.warning("Could not log out of Matrix while removing Confluo entry: %s", err)
