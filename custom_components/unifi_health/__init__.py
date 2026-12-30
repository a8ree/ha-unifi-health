"""UniFi Health: channel use, cable speed and client signal from UniFi."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import HealthCoordinator

PLATFORMS = [Platform.SENSOR]

type HealthConfigEntry = ConfigEntry[HealthCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: HealthConfigEntry) -> bool:
    """Set up UniFi Health for one controller."""
    coordinator = HealthCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HealthConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: HealthConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
