from ..providers import ntfy

# ok: waypoint-ntfy-caller
ntfy.send(ntfy.Destination(server, topic, token), title, text, click)
