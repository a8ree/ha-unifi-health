"""Constants for UniFi Health."""

from datetime import timedelta

DOMAIN = "unifi_health"

CONF_UNIFI_ENTRY = "unifi_entry_id"
CONF_CLIENTS = "clients"

UPDATE_INTERVAL = timedelta(seconds=60)
