# waypoint/domain/lounge_trial.py: the trial run by hand, which searches, fetches and asks only through lounges.py.

# ok: waypoint-lounge-web-caller
search = search_leaving_out(skipped)
# ruleid: waypoint-lounge-web-caller
found = searxng.search(address, iata, network)
# ruleid: waypoint-lounge-web-caller
page = webpage.fetch(url)
# ruleid: waypoint-ai-ask-text-caller
said = ai.ask_text(cfg, page, SYSTEM)
