# waypoint/domain/lounges.py: the one caller of searxng.search and webpage.fetch.

# ok: waypoint-lounge-web-caller
found = searxng.search(address, iata)
# ok: waypoint-lounge-web-caller
page = webpage.fetch(url)
# ok: waypoint-ai-ask-text-caller
ask = ai.ask_text
# ok: waypoint-ai-ask-text-caller
said = ai.ask_text(cfg, page, SYSTEM)
