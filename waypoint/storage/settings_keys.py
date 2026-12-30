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
RETIRED_MARKET_KEY = "aerodatabox_alerts_key"
AERODATABOX_KEY_MARK = "aerodatabox_key_mark"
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

SECRETS = frozenset({VAPID_PRIVATE_KEY, FLIGHT_ALERT_TOKEN, FLIGHTAWARE_KEY, AERODATABOX_KEY, RETIRED_MARKET_KEY})

HOUSEHOLD = frozenset({LAST_BACKUP, DISTANCE_UNIT, SHOW_COSTS, HOME, AI_OLLAMA_URL, AI_OLLAMA_MODEL, LOUNGES_SEARXNG_URL, LOUNGES_NETWORKS, MCP_ALLOW_WRITES})

PER_LIBRARY = frozenset({PHOTOS_LAST_RELIST, PHOTOS_RELIST_STARTED, PHOTOS_RELIST_GEN})

SERVER = frozenset({FLIGHT_STATUS_MONTH, FLIGHT_STATUS_CALLS, FLIGHT_STATUS_PAUSED, FLIGHT_STATUS_ENV_ADOPTED, AERODATABOX_KEY, RETIRED_MARKET_KEY,
                    AERODATABOX_KEY_MARK, AERODATABOX_LIMIT, FLIGHTAWARE_KEY, FLIGHTAWARE_KEY_MARK, FLIGHTAWARE_LIMIT, FLIGHTAWARE_MONTH,
                    FLIGHTAWARE_CALLS, FLIGHTAWARE_PAUSED, FLIGHT_ALERT_TOKEN, FLIGHT_ALERT_CREDITS, VAPID_PRIVATE_KEY})

SUPPLIED_BY = {FLIGHTAWARE_KEY: "WAYPOINT_FLIGHTAWARE_KEY", AERODATABOX_KEY: "WAYPOINT_AERODATABOX_KEY"}


def supplied(key: str) -> str | None:
    return (os.environ.get(SUPPLIED_BY.get(key, "")) or "").strip() or None
