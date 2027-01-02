# waypoint/providers/faa.py: the one module that asks the FAA for its list of airport delays.
# ok: waypoint-faa-hosts
HOST = "nasstatus.faa.gov"
# ok: waypoint-faa-hosts
ADDRESS = f"https://{HOST}/api/airport-status-information"
