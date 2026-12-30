# waypoint/domain/lounge_trial.py: the trial run by hand, which filters what searxng.search lists.

# ok: waypoint-lounge-web-caller
found = [each for each in searxng.search(address, iata, network) if not skipped(each.url)]
# ruleid: waypoint-ai-ask-text-caller
said = ai.ask_text(cfg, page, SYSTEM)
