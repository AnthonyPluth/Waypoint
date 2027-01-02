# Examples for .semgrep/waypoint.yml. Each `# ruleid: <id>` comment says the next line must be flagged by that rule, each
# `# ok: <id>` that it must not be; `make semgrep` (.semgrep/check_examples.py) checks both, and that nothing else
# is flagged. Nothing here runs; it is only parsed. The path matters: a rule only looks where its `paths` say, so the
# files beside this one (server/api/body.py, domain/mail/scan.py, providers/, tls.py, dates.py, migrations/) cover those.
import calendar
import datetime
import urllib.request
from datetime import date
from datetime import datetime as dt

import sqlalchemy as sa
from dateutil.relativedelta import relativedelta
from sqlalchemy import text

# ruleid: waypoint-raw-urlopen
urllib.request.urlopen(req, timeout=5)
# ruleid: waypoint-raw-urlopen
urllib.request.build_opener()
# ok: waypoint-raw-urlopen
tls.urlopen(req, timeout=5)

# ruleid: waypoint-raw-httpx
import httpx
# ruleid: waypoint-raw-httpx
import http.client
# ruleid: waypoint-raw-httpx
from httpx import Client
# ruleid: waypoint-raw-httpx
http.client.HTTPSConnection("api.push.apple.com")
# ok: waypoint-raw-httpx
tls.post_http2(url, headers, body, 5)

# ruleid: waypoint-sql-from-string
sa.text(f"SELECT * FROM {name}")
# ruleid: waypoint-sql-from-string
text("SELECT * FROM " + name)
# ruleid: waypoint-sql-from-string
text("SELECT * FROM %s" % name)
# ruleid: waypoint-sql-from-string
text("SELECT * FROM {}".format(name))
# ruleid: waypoint-sql-from-string
conn.exec_driver_sql(f"SELECT * FROM {name}")
# ruleid: waypoint-sql-from-string
conn.execute(f"SELECT * FROM {name}")
# ok: waypoint-sql-from-string
text("SELECT * FROM accounts WHERE id = :id")
# ok: waypoint-sql-from-string
conn.execute(text("SELECT * FROM accounts WHERE id = :id"), {"id": 1})

# ok: waypoint-today-in-jobs
start = date.today()   # only background jobs and provider modules (see domain/mail/scan.py)

# ruleid: waypoint-utcnow
stamp = dt.utcnow()
# ruleid: waypoint-utcnow
stamp = datetime.datetime.utcnow()
# ok: waypoint-utcnow
stamp = datetime.datetime.now(datetime.timezone.utc)

# ruleid: waypoint-month-arithmetic
later = today + relativedelta(months=1)
# ruleid: waypoint-month-arithmetic
later = today + relativedelta(years=1, months=2)
# ruleid: waypoint-month-arithmetic
length = calendar.monthrange(today.year, today.month)[1]
# ruleid: waypoint-month-arithmetic
gap = (a.year - b.year) * 12
# ruleid: waypoint-month-arithmetic
prev = today.month - 1
# ruleid: waypoint-month-arithmetic
following = today.month + 1
# ok: waypoint-month-arithmetic
later = dates.add_months(today, 1)
# ok: waypoint-month-arithmetic
later = today + relativedelta(days=7)

# ruleid: waypoint-print
print(f"scanned {message_id}")
# ok: waypoint-print
monitoring.log("Scanned the mailbox.")

# ruleid: waypoint-google-hosts
TOKEN_URL = "https://oauth2.googleapis.com/token"
# ruleid: waypoint-google-hosts
LIST = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
# ruleid: waypoint-google-hosts
REVOKE = "https://oauth2.googleapis.com/revoke"
# ruleid: waypoint-google-hosts
CONSENT = "https://accounts.google.com/o/oauth2/v2/auth"
# ok: waypoint-google-hosts
gmail.list_messages(conn, mailbox, query)

# ruleid: waypoint-mapkit-hosts
MAP_SCRIPT = "https://cdn.apple-mapkit.com/mk/x/mapkit.js"
# ruleid: waypoint-mapkit-hosts
MAP_CONNECT = "connect-src 'self' https://*.apple-mapkit.com"
# ok: waypoint-mapkit-hosts
policy = maps.POLICY
# ruleid: waypoint-apple-maps-server-host
DIRECTIONS = "https://maps-api.apple.com/v1/directions"
# ruleid: waypoint-apple-directions-caller
asking = mapkit.Directions(creds)
# ruleid: waypoint-apple-directions-caller
from ..providers.mapkit import Credentials, Directions
# ruleid: waypoint-apple-directions-caller
from ..providers import mapkit as kit
# ruleid: waypoint-apple-directions-caller
import waypoint.providers.mapkit as m
# ruleid: waypoint-apple-directions-caller
from ..providers.mapkit import Directions as D
# ok: waypoint-apple-directions-caller
from ..providers import mapkit

# ruleid: waypoint-flightstatus-hosts
STATUS_URL = "https://aerodatabox.p.rapidapi.com/flights/number/EX101/2026-11-20"
# ruleid: waypoint-flightstatus-hosts
HEADERS = {"X-RapidAPI-Host": "aerodatabox.p.rapidapi.com"}
# ruleid: waypoint-flightstatus-hosts
OTHER = "https://example-api.rapidapi.com/status"
# ruleid: waypoint-flightstatus-hosts
MARKET = "https://prod.api.market/api/v1/aedbx"
# ok: waypoint-flightstatus-hosts
flightstatus.fetch("EX101", "2026-11-20")

# ruleid: waypoint-flightaware-hosts
FLIGHT_URL = "https://aeroapi.flightaware.com/aeroapi/flights/EX101"
# ruleid: waypoint-flightaware-hosts
FLIGHT_HEADERS = {"x-apikey": "example-key"}
# ok: waypoint-flightaware-hosts
aeroapi.fetch("example-key", "EX101", "2026-11-20", departs, now)

# ruleid: waypoint-faa-hosts
DELAYS_URL = "https://nasstatus.faa.gov/api/airport-status-information"
# ruleid: waypoint-faa-hosts
DELAYS_HOST = "www.faa.gov"
# ok: waypoint-faa-hosts
faa.fetch()

# ruleid: waypoint-immich-hosts
SEARCH_URL = "https://photos.example.com:2283/api/search/metadata"
# ruleid: waypoint-immich-hosts
MAP = f"{base}/api/map/markers"
# ruleid: waypoint-immich-hosts
PICTURE = f"{base}/api/assets/{asset_id}/thumbnail"
# ruleid: waypoint-immich-hosts
IMMICH_HEADERS = {"X-Api-Key": key}
# ok: waypoint-immich-hosts
found = immich.search(source, after, before)

# ruleid: waypoint-infisical-hosts
SIGN_IN = f"{address}/api/v1/auth/universal-auth/login"
# ruleid: waypoint-infisical-hosts
LISTED = f"{address}/api/v4/secrets?projectId=made-up"
# ruleid: waypoint-infisical-hosts
address = os.environ["INFISICAL_DOMAIN"]
# ok: waypoint-infisical-hosts
database = os.environ["DATABASE_URL"]

# ruleid: waypoint-mail-image-fetch
picture = tls.urlopen(request, 5, public_only=True)
# ok: waypoint-mail-image-fetch
kept = extract.keep(raw, mailimages.Fetcher())

# ruleid: waypoint-ai-hosts
URL = "https://openrouter.ai/api/v1/chat/completions"
# ruleid: waypoint-ai-hosts
LOCAL = "http://127.0.0.1:11434/api/chat"
# ok: waypoint-ai-hosts
# ruleid: waypoint-lounge-search-host
SEARCH = "http://searxng.local:8080/search?q=lounges&format=json"
# ruleid: waypoint-lounge-search-host
URL = f"{address}/search?{urllib.parse.urlencode({'q': query_for(iata), 'format': 'json'})}"
# ruleid: waypoint-lounge-web-caller
found = searxng.search(address, query)
# ruleid: waypoint-lounge-web-caller
page = webpage.fetch(url)
# ruleid: waypoint-ntfy-caller
ntfy.send(ntfy.Destination(server, topic), title, text)
# ruleid: waypoint-ntfy-caller
from waypoint.providers import apns, ntfy
# ruleid: waypoint-ntfy-caller
from waypoint.providers.ntfy import send
# ok: waypoint-ntfy-caller
ntfy_push.deliver(conn, owner, message)
# ok: waypoint-ntfy-caller
from waypoint.domain import ntfy_push, reminders
# ok: waypoint-lounge-search-host
NAME = "a SearXNG address"
# ruleid: waypoint-phone-database
from waypoint.storage import phone_database
# ruleid: waypoint-phone-database
db.use_phone(found)
# ruleid: waypoint-phone-database
import sqlite3
# ruleid: waypoint-phone-database
found = sqlalchemy.create_engine(url)
# ruleid: waypoint-phone-database
URL = "sqlite+pysqlite:////data/waypoint.db"
# ruleid: waypoint-phone-database
from waypoint.server import handler, phone
# ok: waypoint-phone-database
found = db.engine()
# ok: waypoint-phone-database
ready = db.on_phone()
# ruleid: waypoint-ai-suggest-caller
suggestion = ai.suggest(conn, item)

# ruleid: waypoint-decrypt
number = secretbox.decrypt(row["number"])
# ruleid: waypoint-decrypt
open_it = secretbox.decrypt
# ruleid: waypoint-decrypt
from .storage.secretbox import decrypt
# ruleid: waypoint-decrypt
from waypoint.storage.secretbox import encrypt, decrypt as reveal
# ok: waypoint-decrypt
from .storage.secretbox import encrypt
# ok: waypoint-decrypt
number = loyalty.reveal(conn, person, loyalty_id)
