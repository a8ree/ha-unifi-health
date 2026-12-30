"""Tests with made-up devices, run against a real Home Assistant core."""

from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_component

from custom_components.unifi_health.const import DOMAIN
from custom_components.unifi_health.health import access_points, clients, normalize_mac

AP1, AP2, SW, CAM = (f"02:00:00:00:00:0{n}" for n in range(1, 5))
SECRET = "do-not-leak"


def devices():
    return [
        {
            "mac": AP1, "type": "uap", "name": "Loft", "state": 1, "adopted": True, "num_sta": 8,
            "x_authkey": SECRET,
            "radio_table_stats": [
                {"radio": "ng", "cu_total": 32, "channel": 11, "bw": 20, "num_sta": 8},
                {"radio": "na", "cu_total": 0, "channel": 161, "bw": 40, "num_sta": 0},
            ],
            "uplink": {"type": "wire", "up": True, "speed": 100, "max_speed": 1000,
                       "uplink_mac": SW, "uplink_remote_port": 2},
        },
        {
            "mac": AP2, "type": "uap", "name": "Hall", "state": 1, "num_sta": 1,
            "radio_table_stats": [{"radio": "6e", "cu_total": 2, "channel": 37, "bw": 320, "num_sta": 1}],
            "uplink": {"type": "wire", "speed": 1000, "max_speed": 2500, "uplink_mac": SW, "uplink_remote_port": 5},
        },
        {"mac": SW, "type": "usw", "name": "Switch", "state": 1,
         "port_table": [{"port_idx": 2, "rx_errors": 1833}, {"port_idx": 5, "rx_errors": 0}]},
    ]


def stations():
    return [{"mac": CAM, "name": "Yard camera", "signal": -80, "ap_mac": AP1, "wifi_tx_retries_percentage": 12.5}]


class FakeApi:
    def __init__(self):
        self.devices, self.stations, self.calls, self.fail = devices(), stations(), [], False
        self.clients_all = {}

    async def request(self, req):
        self.calls.append((req.method, req.path))
        if self.fail:
            raise RuntimeError(SECRET)
        return {"meta": {"rc": "ok"}, "data": self.devices if req.path == "/stat/device" else self.stations}


def test_parsing():
    aps = access_points(devices())
    assert set(aps) == {AP1, AP2}
    loft, hall = aps[AP1], aps[AP2]
    assert (loft.radios["ng"].busy, loft.radios["na"].busy, loft.clients) == (32, 0, 8)
    assert (loft.link_speed, loft.link_slow, loft.switch, loft.switch_port, loft.port_errors) == (100, True, "Switch", 2, 1833)
    assert not hall.link_slow
    assert SECRET not in repr(aps)
    cam = clients(stations(), aps)[CAM]
    assert (cam.signal, cam.access_point, cam.retries) == (-80, "Loft", 12.5)


def test_odd_data():
    raw = devices()
    raw[0]["state"] = 0
    raw[1] = {"mac": AP2, "type": "uap", "state": 1, "uplink": None, "radio_table_stats": None}
    aps = access_points(raw)
    assert not aps[AP1].online and not aps[AP1].radios
    assert aps[AP2].link_speed is None and aps[AP2].name == AP2
    wired = clients([{"mac": CAM, "is_wired": True, "signal": -1}, {"mac": "x"}], aps)
    assert wired[CAM].signal is None and len(wired) == 1
    assert normalize_mac("02-00-00-00-00-0A") == "02:00:00:00:00:0a"
    assert normalize_mac("nope") == ""


@pytest.fixture
def unifi(hass):
    mock_component(hass, "unifi")
    api = FakeApi()
    entry = MockConfigEntry(domain="unifi", title="Home", state=ConfigEntryState.LOADED)
    entry.runtime_data = SimpleNamespace(api=api, available=True)
    entry.add_to_hass(hass)
    return SimpleNamespace(api=api, entry=entry)


async def setup(hass, picked):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert flow["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"clients": picked})
    await hass.async_block_till_done()
    return result


async def test_end_to_end(hass, unifi):
    bad = await setup(hass, ["nope"])
    assert bad["errors"] == {"clients": "invalid_mac"}
    result = await hass.config_entries.flow.async_configure(bad["flow_id"], {"clients": [CAM.upper()]})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED

    busy = hass.states.get("sensor.unifi_health_loft_2_4_ghz_channel_use")
    assert busy.state == "32" and busy.attributes["channel"] == 11 and busy.attributes["access_point_clients"] == 8
    cable = hass.states.get("sensor.unifi_health_loft_cable_speed")
    assert cable.state == "100" and cable.attributes["slow"] and cable.attributes["receive_errors"] == 1833
    assert hass.states.get("sensor.unifi_health_yard_camera_signal").state == "-80"
    assert len(er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)) == 6
    assert {m for m, _ in unifi.api.calls} == {"get"}

    # Client leaves, one access point drops, a new one appears.
    unifi.api.stations = []
    unifi.api.devices[0]["state"] = 0
    unifi.api.devices.append({**devices()[1], "mac": "02:00:00:00:00:09", "name": "Shed"})
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    gone = hass.states.get("sensor.unifi_health_yard_camera_signal")
    assert gone.state == "unknown" and gone.attributes["connected"] is False
    assert hass.states.get("sensor.unifi_health_loft_cable_speed").state == "unavailable"
    assert hass.states.get("sensor.unifi_health_shed_cable_speed").state == "1000"

    # Controller fails, then recovers.
    unifi.api.fail = True
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.unifi_health_hall_cable_speed").state == "unavailable"
    assert SECRET not in str(entry.runtime_data.last_exception)
    unifi.api.fail = False
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.unifi_health_hall_cable_speed").state == "1000"

    # Options add a client, and reload.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    done = await hass.config_entries.options.async_configure(flow["flow_id"], {"clients": []})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_second_setup_and_missing_unifi(hass, unifi):
    await setup(hass, [])
    again = await setup(hass, [])
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_configured"


async def test_no_unifi(hass):
    mock_component(hass, "unifi")
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert flow["reason"] == "no_unifi"


async def test_waits_for_unifi(hass, unifi):
    unifi.entry.runtime_data.available = False
    entry = MockConfigEntry(domain=DOMAIN, data={"unifi_entry_id": unifi.entry.entry_id})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
