# UniFi Health

A Home Assistant custom integration that adds the UniFi Network readings the
built-in integration leaves out: how busy each access point's channels are,
the speed of the cable feeding it, and the Wi-Fi signal of devices you choose.

It reuses the connection of Home Assistant's built-in **UniFi Network**
integration, so it needs no extra controller login. It only reads.

## Sensors

| Sensor | Value | Attributes |
|---|---|---|
| `<access point> <band> channel use` | Share of time the channel is busy, % | channel, width, devices on the radio and on the access point |
| `<access point> cable speed` | Uplink speed, Mbit/s | `slow` (below gigabit on gigabit hardware), supported speed, switch, switch port, receive errors on that port |
| `<device> signal` | Wi-Fi signal, dBm; unknown while offline | connected, access point, retries (%) |

Readings refresh once a minute. An offline access point's sensors become
unavailable instead of repeating its last readings.

## Install

Needs Home Assistant 2026.12 or later with the UniFi Network integration set up.

1. Add this repository as a custom repository (type: Integration).
2. Download **UniFi Health** and restart Home Assistant.
3. Add the integration and choose the devices to follow. Change them later
   under **Configure**.

## Caveat

It reads the UniFi integration's runtime data, which is not a public
interface. If a Home Assistant update changes it, the sensors go unavailable
rather than reporting wrong numbers.
