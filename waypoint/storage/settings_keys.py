from __future__ import annotations

import os

LAST_BACKUP = "last_backup"

DISTANCE_UNIT = "distance_unit"

SHOW_COSTS = "show_costs"

HOME = "home"

FLIGHT_STATUS_MONTH = "flight_status_month"
FLIGHT_STATUS_CALLS = "flight_status_calls"
FLIGHT_STATUS_PAUSED = "flight_status_paused"
FLIGHT_STATUS_ENV_ADOPTED = "flight_status_env_adopted"
AERODATABOX_KEY = "aerodatabox_key"
AERODATABOX_ALERTS_KEY = "aerodatabox_alerts_key"
AERODATABOX_KEY_MARK = "aerodatabox_key_mark"
AERODATABOX_ALERTS_KEY_MARK = "aerodatabox_alerts_key_mark"
AERODATABOX_LIMIT = "aerodatabox_limit"
FLIGHTAWARE_KEY = "flightaware_key"
FLIGHTAWARE_KEY_MARK = "flightaware_key_mark"
FLIGHTAWARE_LIMIT = "flightaware_limit"
FLIGHTAWARE_MONTH = "flightaware_month"
FLIGHTAWARE_CALLS = "flightaware_calls"
FLIGHTAWARE_PAUSED = "flightaware_paused"
FLIGHT_ALERT_TOKEN = "flight_alert_token"
FLIGHT_ALERT_CREDITS = "flight_alert_credits"

AI_OLLAMA_URL = "ai_ollama_url"
AI_OLLAMA_MODEL = "ai_ollama_model"

LOUNGES_SEARXNG_URL = "lounges_searxng_url"
LOUNGES_NETWORKS = "lounges_networks"

MCP_ALLOW_WRITES = "mcp_allow_writes"

PHOTOS_LAST_RELIST = "photos_last_relist"
PHOTOS_RELIST_STARTED = "photos_relist_started"
PHOTOS_RELIST_GEN = "photos_relist_gen"


VAPID_PRIVATE_KEY = "vapid_private_key"

SECRETS = frozenset({VAPID_PRIVATE_KEY, FLIGHT_ALERT_TOKEN, FLIGHTAWARE_KEY, AERODATABOX_KEY, AERODATABOX_ALERTS_KEY})

SUPPLIED_BY = {FLIGHTAWARE_KEY: "WAYPOINT_FLIGHTAWARE_KEY", AERODATABOX_KEY: "WAYPOINT_AERODATABOX_KEY",
               AERODATABOX_ALERTS_KEY: "WAYPOINT_AERODATABOX_ALERTS_KEY"}


def supplied(key: str) -> str | None:
    return (os.environ.get(SUPPLIED_BY.get(key, "")) or "").strip() or None
