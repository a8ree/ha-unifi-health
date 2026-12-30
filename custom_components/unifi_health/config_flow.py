"""Config flow for UniFi Health."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import CONF_CLIENTS, CONF_UNIFI_ENTRY, DOMAIN
from .coordinator import fetch_health, find_unifi_api
from .health import normalize_mac


async def _client_field(hass: HomeAssistant, unifi_id: str, chosen: list[str]) -> dict[Any, Any]:
    data = await fetch_health(find_unifi_api(hass, unifi_id))
    names = {c.mac: c.name for c in data.clients.values() if c.signal is not None}
    names = {**{mac: mac for mac in chosen}, **names}
    options = [
        selector.SelectOptionDict(value=mac, label=name if name == mac else f"{name} ({mac})")
        for mac, name in sorted(names.items(), key=lambda item: item[1].lower())
    ]
    return {
        vol.Optional(CONF_CLIENTS, default=chosen): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=options, multiple=True, custom_value=True, mode=selector.SelectSelectorMode.DROPDOWN
            )
        )
    }


def _clean(values: list[str]) -> list[str] | None:
    """Normalized MAC addresses, or None when one is not a MAC address."""
    macs = [normalize_mac(v) for v in values]
    return list(dict.fromkeys(macs)) if all(macs) else None


class HealthConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry per UniFi controller."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HealthOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entries = [
            e for e in self.hass.config_entries.async_entries("unifi") if e.state is ConfigEntryState.LOADED
        ]
        if not entries:
            return self.async_abort(reason="no_unifi")
        errors: dict[str, str] = {}
        user_input_clients: list[str] = (user_input or {}).get(CONF_CLIENTS, [])
        unifi_id = (user_input or {}).get(CONF_UNIFI_ENTRY, entries[0].entry_id)
        if user_input is not None:
            await self.async_set_unique_id(unifi_id)
            self._abort_if_unique_id_configured()
            if (macs := _clean(user_input_clients)) is not None:
                title = next((e.title for e in entries if e.entry_id == unifi_id), "UniFi")
                return self.async_create_entry(
                    title=title, data={CONF_UNIFI_ENTRY: unifi_id}, options={CONF_CLIENTS: macs}
                )
            errors[CONF_CLIENTS] = "invalid_mac"
        try:
            schema = await _client_field(self.hass, unifi_id, user_input_clients)
        except Exception:  # noqa: BLE001
            return self.async_abort(reason="cannot_connect")
        if len(entries) > 1:
            schema[vol.Required(CONF_UNIFI_ENTRY, default=unifi_id)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[selector.SelectOptionDict(value=e.entry_id, label=e.title) for e in entries]
                )
            )
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema), errors=errors)


class HealthOptionsFlow(OptionsFlow):
    """Choose which clients get a signal sensor."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        chosen: list[str] = self.config_entry.options.get(CONF_CLIENTS, [])
        if user_input is not None:
            chosen = user_input.get(CONF_CLIENTS, [])
            if (macs := _clean(chosen)) is not None:
                return self.async_create_entry(data={CONF_CLIENTS: macs})
            errors[CONF_CLIENTS] = "invalid_mac"
        try:
            schema = await _client_field(self.hass, self.config_entry.data[CONF_UNIFI_ENTRY], chosen)
        except Exception:  # noqa: BLE001
            return self.async_abort(reason="cannot_connect")
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema), errors=errors)
