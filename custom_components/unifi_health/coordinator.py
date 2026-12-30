"""Coordinator that reads UniFi through Home Assistant's UniFi integration."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from aiounifi.models.api import ApiRequest

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_CLIENTS, CONF_UNIFI_ENTRY, DOMAIN, UPDATE_INTERVAL
from .health import AccessPoint, Client, access_points, clients, normalize_mac

_LOGGER = logging.getLogger(__name__)


@dataclass
class HealthData:
    """What the entities show."""

    aps: dict[str, AccessPoint]
    clients: dict[str, Client]


def find_unifi_api(hass: HomeAssistant, unifi_entry_id: str) -> Any:
    """Home Assistant's own aiounifi controller for that UniFi entry.

    This reads the UniFi integration's runtime data, which is not a public
    interface; if a Home Assistant update changes it, updates fail cleanly.
    """
    entry = hass.config_entries.async_get_entry(unifi_entry_id)
    if entry is None or entry.domain != "unifi":
        raise UpdateFailed("UniFi Network integration entry not found")
    if entry.state is not ConfigEntryState.LOADED:
        raise UpdateFailed("UniFi Network integration is not loaded")
    hub = getattr(entry, "runtime_data", None)
    api = getattr(hub, "api", None)
    if api is None or not hasattr(api, "request"):
        raise UpdateFailed("UniFi Network integration has no usable connection")
    if getattr(hub, "available", True) is False:
        raise UpdateFailed("UniFi controller is unavailable")
    return api


async def _read(api: Any, path: str) -> list[dict[str, Any]]:
    response = await api.request(ApiRequest(method="get", path=path))
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, list):
        raise UpdateFailed(f"Unexpected answer from UniFi for {path}")
    return data


async def fetch_health(api: Any) -> HealthData:
    """Read devices and connected clients. Both requests only read."""
    aps = access_points(await _read(api, "/stat/device"))
    return HealthData(aps=aps, clients=clients(await _read(api, "/stat/sta"), aps))


class HealthCoordinator(DataUpdateCoordinator[HealthData]):
    """Polls the controller once a minute."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=UPDATE_INTERVAL
        )
        self._names: dict[str, str] = {}

    @property
    def watched(self) -> list[str]:
        """MAC addresses of the clients chosen in the options."""
        macs = (normalize_mac(m) for m in self.config_entry.options.get(CONF_CLIENTS, []))
        return list(dict.fromkeys(m for m in macs if m))

    def client_name(self, mac: str) -> str:
        """The client's UniFi name, also while it is offline."""
        return self._names.get(mac, mac)

    async def _async_update_data(self) -> HealthData:
        api = find_unifi_api(self.hass, self.config_entry.data[CONF_UNIFI_ENTRY])
        try:
            data = await fetch_health(api)
        except UpdateFailed:
            raise
        except Exception as err:  # noqa: BLE001 - aiounifi raises many error types
            raise UpdateFailed(f"Reading UniFi failed: {type(err).__name__}") from err
        for mac in self.watched:
            if client := data.clients.get(mac):
                self._names[mac] = client.name
            elif mac not in self._names and (name := _known_name(api, mac)):
                self._names[mac] = name
        return data


def _known_name(api: Any, mac: str) -> str:
    """Name of an offline client, from the UniFi integration's own list."""
    try:
        item = api.clients_all[mac]
        return str(item.name or item.hostname or "")
    except Exception:  # noqa: BLE001 - absent, or its shape changed
        return ""
