"""Turn UniFi device and client records into plain health readings.

No Home Assistant imports, so this can be tested on its own. Only the fields
named here leave this module: the raw records also hold device keys.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

BANDS = {"ng": "2.4 GHz", "na": "5 GHz", "6e": "6 GHz"}
CONNECTED = 1
GIGABIT = 1000


@dataclass(frozen=True)
class Radio:
    """One radio of an access point."""

    band: str
    busy: int | None
    channel: int | None
    width: int | None
    clients: int | None


@dataclass(frozen=True)
class AccessPoint:
    """One access point and the cable that feeds it."""

    mac: str
    name: str
    online: bool
    clients: int | None
    radios: dict[str, Radio] = field(default_factory=dict)
    link_speed: int | None = None
    link_max: int | None = None
    link_slow: bool = False
    switch: str | None = None
    switch_port: int | None = None
    port_errors: int | None = None


@dataclass(frozen=True)
class Client:
    """One connected client."""

    mac: str
    name: str
    signal: int | None
    access_point: str | None
    retries: float | None


def normalize_mac(value: Any) -> str:
    """'AA-BB-CC-DD-EE-FF' -> 'aa:bb:cc:dd:ee:ff', or '' when it is no MAC."""
    digits = re.sub(r"[:\-.\s]", "", str(value or "")).lower()
    if not re.fullmatch(r"[0-9a-f]{12}", digits):
        return ""
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _radio(raw: dict[str, Any]) -> Radio:
    busy = _int(raw.get("cu_total"))
    return Radio(
        band=str(raw["radio"]),
        busy=busy if busy is not None and 0 <= busy <= 100 else None,
        channel=_int(raw.get("channel")),
        width=_int(raw.get("bw")),
        clients=_int(raw.get("num_sta")),
    )


def access_points(devices: list[dict[str, Any]]) -> dict[str, AccessPoint]:
    """Read every adopted access point from /stat/device."""
    by_mac = {normalize_mac(d.get("mac")): d for d in devices if isinstance(d, dict)}
    result = {}
    for mac, raw in by_mac.items():
        if not mac or raw.get("type") != "uap" or raw.get("adopted") is False:
            continue
        name = str(raw.get("name") or raw.get("model") or mac)
        if raw.get("state") != CONNECTED:
            # The controller keeps the last readings of a lost device: drop them.
            result[mac] = AccessPoint(mac=mac, name=name, online=False, clients=None)
            continue
        radios = {
            r["radio"]: _radio(r)
            for r in raw.get("radio_table_stats") or []
            if isinstance(r, dict) and r.get("radio") in BANDS
        }
        uplink = raw.get("uplink") or {}
        wired = uplink.get("type") == "wire" and uplink.get("up") is not False
        speed = _int(uplink.get("speed")) if wired else None
        top = _int(uplink.get("max_speed")) if wired else None
        switch = by_mac.get(normalize_mac(uplink.get("uplink_mac"))) if wired else None
        port_no = _int(uplink.get("uplink_remote_port")) if wired else None
        port = next(
            (p for p in (switch or {}).get("port_table") or [] if _int(p.get("port_idx")) == port_no),
            {},
        )
        result[mac] = AccessPoint(
            mac=mac,
            name=name,
            online=True,
            clients=_int(raw.get("num_sta")),
            radios=radios,
            link_speed=speed or None,
            link_max=top or None,
            link_slow=bool(speed and top and speed < GIGABIT <= top),
            switch=str(switch.get("name") or switch.get("model") or "") or None if switch else None,
            switch_port=port_no,
            port_errors=_int(port.get("rx_errors")),
        )
    return result


def clients(stations: list[dict[str, Any]], aps: dict[str, AccessPoint]) -> dict[str, Client]:
    """Read every connected client from /stat/sta."""
    result = {}
    for raw in stations:
        if not isinstance(raw, dict) or not (mac := normalize_mac(raw.get("mac"))):
            continue
        ap = aps.get(normalize_mac(raw.get("ap_mac")))
        signal = None if raw.get("is_wired") else _int(raw.get("signal"))
        result[mac] = Client(
            mac=mac,
            name=str(raw.get("name") or raw.get("hostname") or mac),
            signal=signal if signal is not None and signal < 0 else None,
            access_point=ap.name if ap else None,
            retries=_float(raw.get("wifi_tx_retries_percentage")),
        )
    return result
