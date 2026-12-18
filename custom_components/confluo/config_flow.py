"""Config and options flow for the Confluo integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import voluptuous as vol

from .api import ConfluoApiError, ConfluoAuthError, ConfluoClient, ConfluoConnectionError
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_DEFAULT_ROOM,
    CONF_DEVICE_ID,
    CONF_EMIT_EVENTS,
    CONF_EVENT_INCLUDE_BODY,
    CONF_HOMESERVER_URL,
    CONF_NOTIFY_ROOMS,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    CONF_VERIFY_SSL,
    DEFAULT_EMIT_EVENTS,
    DEFAULT_EVENT_INCLUDE_BODY,
    DEFAULT_HOMESERVER_URL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)
from .sensor import NETWORK_DISPLAY_NAMES

_LOGGER = logging.getLogger(__name__)


def _normalize_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"https://{cleaned}"
    return cleaned


class ConfluoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Confluo."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ConfluoOptionsFlow()

    async def _async_authenticate(
        self,
        *,
        homeserver_url: str,
        username: str,
        password: str,
        access_token: str,
        verify_ssl: bool,
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        errors: dict[str, str] = {}
        url = _normalize_url(homeserver_url)
        session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)
        client = ConfluoClient(session, url, verify_ssl=verify_ssl)

        try:
            await client.async_server_versions()
            if access_token:
                client.set_access_token(access_token)
                user_id = await client.async_whoami()
                data = {
                    CONF_HOMESERVER_URL: url,
                    CONF_USER_ID: user_id,
                    CONF_ACCESS_TOKEN: access_token,
                    CONF_DEVICE_ID: "",
                    CONF_VERIFY_SSL: verify_ssl,
                }
            elif username and password:
                login = await client.async_login(username, password)
                data = {
                    CONF_HOMESERVER_URL: url,
                    CONF_USER_ID: login.user_id,
                    CONF_ACCESS_TOKEN: login.access_token,
                    CONF_DEVICE_ID: login.device_id,
                    CONF_VERIFY_SSL: verify_ssl,
                }
            else:
                errors["base"] = "missing_credentials"
                return None, errors
        except ConfluoAuthError:
            errors["base"] = "invalid_auth"
            return None, errors
        except ConfluoConnectionError:
            errors["base"] = "cannot_connect"
            return None, errors
        except ConfluoApiError:
            errors["base"] = "cannot_connect"
            return None, errors
        except Exception:
            _LOGGER.exception("Unexpected error during Confluo setup")
            errors["base"] = "unknown"
            return None, errors

        return data, errors

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_authenticate(
                homeserver_url=user_input[CONF_HOMESERVER_URL],
                username=user_input.get(CONF_USERNAME, "").strip(),
                password=user_input.get(CONF_PASSWORD, ""),
                access_token=user_input.get(CONF_ACCESS_TOKEN, "").strip(),
                verify_ssl=bool(user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
            )
            if data is not None:
                await self.async_set_unique_id(data[CONF_USER_ID])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Confluo ({data[CONF_USER_ID]})",
                    data=data,
                )

        defaults = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOMESERVER_URL,
                    default=defaults.get(CONF_HOMESERVER_URL, DEFAULT_HOMESERVER_URL),
                ): str,
                vol.Optional(
                    CONF_USERNAME,
                    default=defaults.get(CONF_USERNAME, ""),
                ): str,
                vol.Optional(
                    CONF_PASSWORD,
                    default="",
                ): str,
                vol.Optional(
                    CONF_ACCESS_TOKEN,
                    default="",
                ): str,
                vol.Optional(
                    CONF_VERIFY_SSL,
                    default=defaults.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
                ): bool,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        reauth_entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_authenticate(
                homeserver_url=reauth_entry.data[CONF_HOMESERVER_URL],
                username=user_input.get(CONF_USERNAME, "").strip(),
                password=user_input.get(CONF_PASSWORD, ""),
                access_token=user_input.get(CONF_ACCESS_TOKEN, "").strip(),
                verify_ssl=bool(reauth_entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
            )
            if data is not None:
                if data[CONF_USER_ID] != reauth_entry.data[CONF_USER_ID]:
                    errors["base"] = "wrong_account"
                else:
                    return self.async_update_reload_and_abort(
                        reauth_entry,
                        data_updates=data,
                    )

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_USERNAME,
                    default=reauth_entry.data.get(CONF_USER_ID, ""),
                ): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
                vol.Optional(CONF_ACCESS_TOKEN, default=""): str,
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "user_id": reauth_entry.data.get(CONF_USER_ID, ""),
                "homeserver_url": reauth_entry.data.get(CONF_HOMESERVER_URL, ""),
            },
        )

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        reconf_entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_authenticate(
                homeserver_url=user_input[CONF_HOMESERVER_URL],
                username=user_input.get(CONF_USERNAME, "").strip(),
                password=user_input.get(CONF_PASSWORD, ""),
                access_token=user_input.get(CONF_ACCESS_TOKEN, "").strip()
                or (
                    ""
                    if user_input.get(CONF_PASSWORD)
                    else reconf_entry.data.get(CONF_ACCESS_TOKEN, "")
                ),
                verify_ssl=bool(user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
            )
            if data is not None:
                if data[CONF_USER_ID] != reconf_entry.data[CONF_USER_ID]:
                    errors["base"] = "wrong_account"
                else:
                    return self.async_update_reload_and_abort(
                        reconf_entry,
                        data_updates=data,
                    )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOMESERVER_URL,
                    default=reconf_entry.data.get(CONF_HOMESERVER_URL, DEFAULT_HOMESERVER_URL),
                ): str,
                vol.Optional(CONF_USERNAME, default=""): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
                vol.Optional(CONF_ACCESS_TOKEN, default=""): str,
                vol.Optional(
                    CONF_VERIFY_SSL,
                    default=reconf_entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
                ): bool,
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
        )


class ConfluoOptionsFlow(OptionsFlow):
    """Handle Confluo integration options."""

    def _build_room_options(self) -> list[SelectOptionDict]:
        coordinator = (self.hass.data.get(DOMAIN) or {}).get(self.config_entry.entry_id)
        options: list[SelectOptionDict] = []
        seen: set[str] = set()

        if coordinator is not None and coordinator.data is not None:
            rooms = sorted(
                (r for r in coordinator.data.rooms.values() if not r.is_bridge_bot),
                key=lambda r: (r.name.casefold(), r.network),
            )
            for room in rooms:
                net_label = NETWORK_DISPLAY_NAMES.get(room.network, room.network.title())
                options.append(
                    SelectOptionDict(
                        value=room.room_id,
                        label=f"{room.name} ({net_label})",
                    )
                )
                seen.add(room.room_id)

        # Preserve any previously saved values not currently in the synced list.
        saved_default = str(self.config_entry.options.get(CONF_DEFAULT_ROOM, "") or "").strip()
        if saved_default and saved_default not in seen:
            options.append(SelectOptionDict(value=saved_default, label=saved_default))
            seen.add(saved_default)
        for saved in self.config_entry.options.get(CONF_NOTIFY_ROOMS) or []:
            val = str(saved).strip()
            if val and val not in seen:
                options.append(SelectOptionDict(value=val, label=val))
                seen.add(val)

        return options

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        if user_input is not None:
            data = dict(user_input)
            data[CONF_DEFAULT_ROOM] = str(data.get(CONF_DEFAULT_ROOM) or "").strip()
            raw_notify = data.get(CONF_NOTIFY_ROOMS) or []
            data[CONF_NOTIFY_ROOMS] = [str(r).strip() for r in raw_notify if str(r).strip()]
            return self.async_create_entry(title="", data=data)

        opts = self.config_entry.options
        room_options = self._build_room_options()
        room_single_selector = SelectSelector(
            SelectSelectorConfig(
                options=room_options,
                mode=SelectSelectorMode.DROPDOWN,
                custom_value=True,
                sort=True,
            )
        )
        room_multi_selector = SelectSelector(
            SelectSelectorConfig(
                options=room_options,
                mode=SelectSelectorMode.DROPDOWN,
                multiple=True,
                custom_value=True,
                sort=True,
            )
        )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=int(opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                ): vol.All(vol.Coerce(int), vol.Range(min=10, max=300)),
                vol.Required(
                    CONF_EMIT_EVENTS,
                    default=bool(opts.get(CONF_EMIT_EVENTS, DEFAULT_EMIT_EVENTS)),
                ): bool,
                vol.Required(
                    CONF_EVENT_INCLUDE_BODY,
                    default=bool(opts.get(CONF_EVENT_INCLUDE_BODY, DEFAULT_EVENT_INCLUDE_BODY)),
                ): bool,
                vol.Optional(
                    CONF_DEFAULT_ROOM,
                    description={"suggested_value": str(opts.get(CONF_DEFAULT_ROOM, "") or "")},
                ): room_single_selector,
                vol.Optional(
                    CONF_NOTIFY_ROOMS,
                    default=list(opts.get(CONF_NOTIFY_ROOMS) or []),
                ): room_multi_selector,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
