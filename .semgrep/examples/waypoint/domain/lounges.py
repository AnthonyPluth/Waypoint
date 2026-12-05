# waypoint/domain/lounges.py: the one caller of ollamaweb.search and ollamaweb.fetch.

# ok: waypoint-ollama-web-caller
found = ollamaweb.search(key, iata)
# ok: waypoint-ollama-web-caller
page = ollamaweb.fetch(key, url)
# ok: waypoint-ai-ask-text-caller
ask = ai.ask_text
# ok: waypoint-ai-ask-text-caller
said = ai.ask_text(cfg, page, SYSTEM)
