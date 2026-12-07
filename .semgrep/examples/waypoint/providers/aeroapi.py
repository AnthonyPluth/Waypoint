# waypoint/providers/aeroapi.py: the one module that talks to FlightAware's AeroAPI.
# ok: waypoint-flightaware-hosts
HOST = "aeroapi.flightaware.com"
# ok: waypoint-flightaware-hosts
BASE = f"https://{HOST}/aeroapi"
# ok: waypoint-flightaware-hosts
headers = {"x-apikey": key}
