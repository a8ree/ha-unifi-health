"""Access point and client sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfDataRate,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import HealthConfigEntry
from .const import DOMAIN
from .coordinator import HealthCoordinator
from .health import BANDS, AccessPoint


async def async_setup_entry(
    hass: HomeAssistant, entry: HealthConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add sensors now, and for access points that appear later."""
    coordinator = entry.runtime_data
    seen: set[tuple[str, str]] = set()

    @callback
    def add_access_points() -> None:
        new: list[SensorEntity] = []
        for mac, ap in coordinator.data.aps.items():
            if (mac, "link") not in seen:
                seen.add((mac, "link"))
                new.append(LinkSpeedSensor(coordinator, ap))
            for band in ap.radios:
                if (mac, band) not in seen:
                    seen.add((mac, band))
                    new.append(ChannelUseSensor(coordinator, ap, band))
        if new:
            async_add_entities(new)

    add_access_points()
    entry.async_on_unload(coordinator.async_add_listener(add_access_points))
    async_add_entities(ClientSignalSensor(coordinator, mac) for mac in coordinator.watched)


class HealthSensor(CoordinatorEntity[HealthCoordinator], SensorEntity):
    """Sensor on the UniFi Health service device."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HealthCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="UniFi Health",
            manufacturer="UniFi Health",
            entry_type=DeviceEntryType.SERVICE,
        )


class AccessPointSensor(HealthSensor):
    """Sensor about one access point."""

    def __init__(self, coordinator: HealthCoordinator, ap: AccessPoint, key: str) -> None:
        super().__init__(coordinator, f"{ap.mac}_{key}")
        self._mac = ap.mac

    @property
    def ap(self) -> AccessPoint | None:
        """The access point, when the controller can reach it."""
        ap = self.coordinator.data.aps.get(self._mac)
        return ap if ap and ap.online else None

    @property
    def available(self) -> bool:
        return super().available and self.ap is not None


class ChannelUseSensor(AccessPointSensor):
    """Share of time a radio's channel is busy, from any source."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:access-point"

    def __init__(self, coordinator: HealthCoordinator, ap: AccessPoint, band: str) -> None:
        super().__init__(coordinator, ap, f"busy_{band}")
        self._band = band
        self._attr_name = f"{ap.name} {BANDS[band]} channel use"

    @property
    def native_value(self) -> int | None:
        radio = self.ap.radios.get(self._band) if self.ap else None
        return radio.busy if radio else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        radio = self.ap.radios.get(self._band) if self.ap else None
        if self.ap is None or radio is None:
            return {}
        return {
            "channel": radio.channel,
            "channel_width": radio.width,
            "radio_clients": radio.clients,
            "access_point_clients": self.ap.clients,
        }


class LinkSpeedSensor(AccessPointSensor):
    """Speed of the access point's network cable."""

    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: HealthCoordinator, ap: AccessPoint) -> None:
        super().__init__(coordinator, ap, "link")
        self._attr_name = f"{ap.name} cable speed"

    @property
    def native_value(self) -> int | None:
        return self.ap.link_speed if self.ap else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if (ap := self.ap) is None:
            return {}
        return {
            "slow": ap.link_slow,
            "supported_speed": ap.link_max,
            "switch": ap.switch,
            "switch_port": ap.switch_port,
            "receive_errors": ap.port_errors,
        }


class ClientSignalSensor(HealthSensor):
    """Wi-Fi signal of one chosen client; unknown while it is offline."""

    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT

    def __init__(self, coordinator: HealthCoordinator, mac: str) -> None:
        super().__init__(coordinator, f"{mac}_signal")
        self._mac = mac
        self._attr_name = f"{coordinator.client_name(mac)} signal"

    @property
    def native_value(self) -> int | None:
        client = self.coordinator.data.clients.get(self._mac)
        return client.signal if client else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        client = self.coordinator.data.clients.get(self._mac)
        return {
            "connected": client is not None,
            "access_point": client.access_point if client else None,
            "retries": client.retries if client else None,
        }
