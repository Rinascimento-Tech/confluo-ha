"""Tests for the Confluo config and options flow."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.confluo.api import (
    ConfluoAuthError,
    ConfluoConnectionError,
    LoginResult,
    ServerVersions,
)
from custom_components.confluo.const import (
    CONF_ACCESS_TOKEN,
    CONF_DEFAULT_ROOM,
    CONF_EMIT_EVENTS,
    CONF_EVENT_INCLUDE_BODY,
    CONF_HOMESERVER_URL,
    CONF_NOTIFY_ROOMS,
    CONF_SCAN_INTERVAL,
    CONF_USER_ID,
    CONF_VERIFY_SSL,
    DOMAIN,
)


async def test_user_flow_password_success(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with (
        patch(
            "custom_components.confluo.api.ConfluoClient.async_server_versions",
            return_value=ServerVersions(versions=["v1.12"], sliding_sync_supported=True),
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_login",
            return_value=LoginResult(
                user_id="@alice:example.com",
                access_token="syt_abc",
                device_id="HA1",
            ),
        ),
        patch("custom_components.confluo.async_setup_entry", return_value=True),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOMESERVER_URL: "https://matrix.example.com",
                CONF_USERNAME: "alice",
                CONF_PASSWORD: "secret",
                CONF_VERIFY_SSL: True,
            },
        )

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["title"] == "Confluo (@alice:example.com)"
    assert result2["data"][CONF_USER_ID] == "@alice:example.com"
    assert result2["data"][CONF_ACCESS_TOKEN] == "syt_abc"
    assert CONF_PASSWORD not in result2["data"]


async def test_user_flow_access_token_success(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with (
        patch(
            "custom_components.confluo.api.ConfluoClient.async_server_versions",
            return_value=ServerVersions(versions=["v1.12"], sliding_sync_supported=True),
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_whoami",
            return_value="@bob:example.com",
        ),
        patch("custom_components.confluo.async_setup_entry", return_value=True),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOMESERVER_URL: "http://local-confluo-synapse:8008",
                CONF_ACCESS_TOKEN: "syt_direct",
            },
        )

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["data"][CONF_USER_ID] == "@bob:example.com"


async def test_user_flow_errors(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    with patch(
        "custom_components.confluo.api.ConfluoClient.async_server_versions",
        side_effect=ConfluoConnectionError("down"),
    ):
        res_conn = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOMESERVER_URL: "http://bad.local:8008",
                CONF_USERNAME: "alice",
                CONF_PASSWORD: "pw",
            },
        )
    assert res_conn["errors"] == {"base": "cannot_connect"}

    with (
        patch(
            "custom_components.confluo.api.ConfluoClient.async_server_versions",
            return_value=ServerVersions(versions=["v1.12"], sliding_sync_supported=True),
        ),
        patch(
            "custom_components.confluo.api.ConfluoClient.async_login",
            side_effect=ConfluoAuthError("bad pw"),
        ),
    ):
        res_auth = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOMESERVER_URL: "http://local-confluo-synapse:8008",
                CONF_USERNAME: "alice",
                CONF_PASSWORD: "wrong",
            },
        )
    assert res_auth["errors"] == {"base": "invalid_auth"}


async def test_options_flow(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="@alice:example.com",
        data={
            CONF_HOMESERVER_URL: "https://matrix.example.com",
            CONF_USER_ID: "@alice:example.com",
            CONF_ACCESS_TOKEN: "syt_tok",
            CONF_VERIFY_SSL: True,
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_SCAN_INTERVAL: 60,
            CONF_EMIT_EVENTS: False,
            CONF_EVENT_INCLUDE_BODY: False,
            CONF_DEFAULT_ROOM: "!wa1:example.com",
            CONF_NOTIFY_ROOMS: ["!tg1:example.com"],
        },
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["data"] == {
        CONF_SCAN_INTERVAL: 60,
        CONF_EMIT_EVENTS: False,
        CONF_EVENT_INCLUDE_BODY: False,
        CONF_DEFAULT_ROOM: "!wa1:example.com",
        CONF_NOTIFY_ROOMS: ["!tg1:example.com"],
    }
