# waypoint/providers/searxng.py: the one module that builds the household's SearXNG search request.

# ok: waypoint-lounge-search-host
URL = f"{address}/search?q=lounges&format=json"
# ok: waypoint-lounge-search-host
REQUEST = f"{address}/search?{urllib.parse.urlencode({'q': query_for(iata), 'format': 'json'})}"
