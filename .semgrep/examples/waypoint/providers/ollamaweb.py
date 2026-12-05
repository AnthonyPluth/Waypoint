# waypoint/providers/ollamaweb.py: the one module that names ollama.com's web search and fetch.

# ok: waypoint-ollama-web-host
SEARCH_URL = "https://ollama.com/api/web_search"
# ok: waypoint-ollama-web-host
FETCH_PATH = "/api/web_fetch"
# ok: waypoint-ollama-web-caller
found = ollamaweb.search(key, iata)
