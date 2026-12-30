# waypoint/domain/lounges.py: the one caller of webpage.fetch, and of searxng.search beside lounge_trial.py.

# ok: waypoint-lounge-search-caller
found = searxng.search(address, iata)
# ok: waypoint-lounge-web-caller
page = webpage.fetch(url)
# ok: waypoint-ai-ask-text-caller
ask = ai.ask_text
# ok: waypoint-ai-ask-text-caller
said = ai.ask_text(cfg, page, SYSTEM)
