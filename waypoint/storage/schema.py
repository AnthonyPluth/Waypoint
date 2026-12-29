from sqlalchemy import Boolean, CheckConstraint, Column, Float, ForeignKey, Index, Integer, LargeBinary, MetaData, Table, Text, UniqueConstraint, false, func, text, true
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import FunctionElement

metadata = MetaData()


def refers(table: str, column: str, target: str, ondelete: str) -> ForeignKey:
    return ForeignKey(target, name=f"fk_{table}_{column}", ondelete=ondelete, deferrable=True, initially="IMMEDIATE")


class now_text(FunctionElement):
    type = Text()
    inherit_cache = True

    def __init__(self, local: bool = False):
        self.local = local
        super().__init__()


@compiles(now_text, "postgresql")
def _now_postgres(element, compiler, **kw):
    return "to_char(now()%s, 'YYYY-MM-DD HH24:MI:SS')" % ("" if element.local else " at time zone 'utc'")

auth_pending = Table(
    'auth_pending', metadata,
    Column('state', Text, primary_key=True),
    Column('nonce', Text),
    Column('verifier', Text),
    Column('next', Text),
    Column('created', Float),
    info={'doc': 'sign-ins in progress at the OIDC provider'},
)

auth_sessions = Table(
    'auth_sessions', metadata,
    Column('token_hash', Text, primary_key=True),
    Column('sub', Text),
    Column('email', Text),
    Column('name', Text),
    Column('created', Float),
    Column('expires', Float),
    Column('id_token', Text),
    Column('grant_id', Integer, refers('auth_sessions', 'grant_id', 'oauth_grants.id', 'CASCADE'), doc='the iPhone app grant that asked for this session; such a session ends with the grant and is never renewed'),
    info={'doc': 'signed-in browsers (only a hash of each session token is kept)'},
)

users = Table(
    'users', metadata,
    Column('sub', Text, primary_key=True),
    Column('email', Text),
    Column('name', Text),
    Column('first_name', Text),
    Column('last_seen', Float),
    info={'doc': 'people who have signed in (the household)'},
)

people = Table(
    'people', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('display_name', Text, nullable=False),
    Column('first_name', Text),
    Column('legal_name', Text),
    Column('aliases', Text),
    Column('user_sub', Text, refers('people', 'user_sub', 'users.sub', 'SET NULL')),
    Column('links', Text),
    Column('claim_dismissed', Boolean),
    Index('ux_people_user_sub', 'user_sub', unique=True),
    info={'doc': 'everyone who travels: household members (linked to their sign-in) and guests with no login'},
)

airports = Table(
    'airports', metadata,
    Column('code', Text, primary_key=True),
    Column('name', Text, nullable=False),
    Column('city', Text, nullable=False),
    Column('country', Text, nullable=False),
    Column('zone', Text, nullable=False),
    Column('latitude', Float, nullable=False),
    Column('longitude', Float, nullable=False),
    info={'doc': 'airports by IATA code, with their IANA time zone (seeded from waypoint/storage/airports.tsv.gz; reference data, not part of a backup)'},
)

Index('ix_airports_city_lower', func.lower(airports.c.city))

airlines = Table(
    'airlines', metadata,
    Column('code', Text, primary_key=True),
    Column('icao', Text),
    Column('name', Text, nullable=False),
    Column('country', Text),
    info={'doc': 'airlines by IATA code (seeded from waypoint/storage/airlines.tsv.gz, from OpenFlights under the ODbL; reference data, not part of a backup)'},
)

brand_logos = Table(
    'brand_logos', metadata,
    Column('key', Text, primary_key=True, doc='the brand as a booking names it, lowercased with single spaces (waypoint/domain/logos.py key())'),
    Column('name', Text, nullable=False, doc='the brand as first seen'),
    Column('logo', LargeBinary, doc='the logo itself (downloaded once, served by Waypoint); NULL when there is none'),
    Column('logo_type', Text, doc='image/png, ...'),
    Column('checked', Text, doc='when Waypoint last asked for it (ISO, UTC); NULL: not yet'),
    Column('source', Text, doc="where a cached logo came from; bundled assets are read from disk"),
    info={'doc': "legacy cached logos; bundled brand assets are read from disk and are not part of a backup"},
)

trips = Table(
    'trips', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('name', Text, nullable=False),
    Column('start_date', Text),
    Column('end_date', Text),
    Column('destination', Text),
    Column('notes', Text),
    Column('auto', Boolean, nullable=False),
    Column('booked_by', Integer, refers('trips', 'booked_by', 'people.id', 'SET NULL')),
    Column('destination_manual', Boolean, nullable=False, server_default=false()),
    Column('done_at', Float),
    Index('ix_trips_booked_by', 'booked_by'),
    info={'doc': 'a journey: its segments, grouped by Waypoint (auto) or made by hand; its dates are its local dates; its destination is worked out from its bookings unless destination_manual says a person set it; done_at is when a member finalized it with Done (epoch seconds), empty until then'},
)

trip_people = Table(
    'trip_people', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('trip_id', Integer, refers('trip_people', 'trip_id', 'trips.id', 'CASCADE'), nullable=False),
    Column('person_id', Integer, refers('trip_people', 'person_id', 'people.id', 'CASCADE'), nullable=False),
    UniqueConstraint('trip_id', 'person_id', name='uq_trip_people_trip_person'),
    Index('ix_trip_people_person_id', 'person_id'),
    info={'doc': "who a trip is for, as chosen: always everyone named on any of its bookings' own lists, and it may hold more; people only, never a name as printed"},
)

segments = Table(
    'segments', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('trip_id', Integer, refers('segments', 'trip_id', 'trips.id', 'CASCADE'), nullable=False),
    Column('kind', Text, nullable=False),
    Column('status', Text, nullable=False),
    Column('confirmation', Text),
    Column('provider', Text),
    Column('start_local', Text, nullable=False),
    Column('start_zone', Text, nullable=False),
    Column('end_local', Text, nullable=False),
    Column('end_zone', Text, nullable=False),
    Column('origin', Text),
    Column('destination', Text),
    Column('details', Text),
    Column('manage_url', Text),
    Column('source', Text, nullable=False),
    Column('booked_by', Integer, refers('segments', 'booked_by', 'people.id', 'SET NULL')),
    Column('locked_fields', Text),
    Column('check_times', Boolean, nullable=False, server_default=false()),
    Column('latitude', Float),
    Column('longitude', Float),
    Column('geo_precision', Text),
    Column('travelers_from_trip', Boolean, nullable=False, server_default=false(),
           doc='set for hotel, car and parking bookings made from an email, when everyone it names already sees the trip. true: the booking is for everyone on its trip and has no traveller rows of its own; false: its rows are its list, possibly empty'),
    Column('price_minor', Integer, doc="the booking's total in the currency's smallest unit, never converted; null when no cost is known"),
    Column('price_currency', Text, doc='the ISO 4217 code of price_minor; null exactly when price_minor is'),
    Column('price_source', Text, doc="'email' (read from a confirmation or receipt, an email may replace it) or 'manual' (set by a person, an email never replaces it); null exactly when price_minor is"),
    Column('email_updated', Float, doc='when a newer email last changed this booking (epoch seconds); null when none has'),
    Column('email_update', Text, doc="JSON with the names of the fields that newer email changed ('updated') and of the locked fields it disagreed with ('disagreed'), never their values; null exactly when email_updated is"),
    Index('ix_segments_trip_id', 'trip_id'),
    Index('ix_segments_booked_by', 'booked_by'),
    info={'doc': "one flight leg, hotel stay, car rental or train; times are local wall-clock times with the place's IANA zone"},
)

segment_travelers = Table(
    'segment_travelers', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('segment_id', Integer, refers('segment_travelers', 'segment_id', 'segments.id', 'CASCADE'), nullable=False),
    Column('person_id', Integer, refers('segment_travelers', 'person_id', 'people.id', 'CASCADE')),
    Column('name', Text),
    Column('seat', Text),
    Index('ix_segment_travelers_segment_id', 'segment_id'),
    Index('ix_segment_travelers_person_id', 'person_id'),
    info={'doc': 'who a segment is for: a person, or until matched to one, the name as printed on the booking'},
)

segment_ports = Table(
    'segment_ports', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('segment_id', Integer, refers('segment_ports', 'segment_id', 'segments.id', 'CASCADE'), nullable=False),
    Column('position', Integer, nullable=False),
    Column('name', Text, nullable=False),
    Column('zone', Text, nullable=False),
    Column('arrive_local', Text),
    Column('depart_local', Text),
    Index('ix_segment_ports_segment_id', 'segment_id'),
    info={'doc': "a cruise's ports of call in order: the port's name and IANA zone, and the local times the ship arrives and leaves (none for a port without times)"},
)

trip_exclusions = Table(
    'trip_exclusions', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('trip_id', Integer, refers('trip_exclusions', 'trip_id', 'trips.id', 'CASCADE'), nullable=False),
    Column('person_id', Integer, refers('trip_exclusions', 'person_id', 'people.id', 'CASCADE'), nullable=False),
    UniqueConstraint('trip_id', 'person_id', name='uq_trip_exclusions_trip_person'),
    Index('ix_trip_exclusions_person_id', 'person_id'),
    info={'doc': "who was taken off a trip's people: they don't see the trip however they came by it (as its booker, a traveller on a booking or the one a confirmation came to), and a later scan or edit does not give it back; putting them on the trip's people again deletes the row"},
)

segment_exclusions = Table(
    'segment_exclusions', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('segment_id', Integer, refers('segment_exclusions', 'segment_id', 'segments.id', 'CASCADE'), nullable=False),
    Column('person_id', Integer, refers('segment_exclusions', 'person_id', 'people.id', 'CASCADE'), nullable=False),
    UniqueConstraint('segment_id', 'person_id', name='uq_segment_exclusions_segment_person'),
    Index('ix_segment_exclusions_person_id', 'person_id'),
    info={'doc': "a booking that left a trip someone was taken off, into a trip they don't see: what they had on it as its booker, a traveller or the one its confirmation came to no longer shows them anything, and no later email or scan ties them to it again; putting them on its trip's people deletes the row"},
)

segment_recipients = Table(
    'segment_recipients', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('segment_id', Integer, refers('segment_recipients', 'segment_id', 'segments.id', 'CASCADE'), nullable=False),
    Column('person_id', Integer, refers('segment_recipients', 'person_id', 'people.id', 'CASCADE'), nullable=False),
    UniqueConstraint('segment_id', 'person_id', name='uq_segment_recipients_segment_person'),
    Index('ix_segment_recipients_person_id', 'person_id'),
    info={'doc': "who got a booking's confirmation in their own mailbox without being on it (the same email in two household members' mailboxes): they see its trip"},
)

loyalty_ids = Table(
    'loyalty_ids', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('person_id', Integer, refers('loyalty_ids', 'person_id', 'people.id', 'CASCADE'), nullable=False),
    Column('kind', Text, nullable=False),
    Column('program', Text, nullable=False),
    Column('number', Text, nullable=False),
    Column('expiry', Text),
    Column('notes', Text),
    Index('ix_loyalty_ids_person_id', 'person_id'),
    info={'doc': "loyalty and Known Traveler numbers, one row per membership; the number is encrypted (waypoint/storage/secretbox.py)"},
)

flight_status = Table(
    'flight_status', metadata,
    Column('flight_number', Text, primary_key=True),
    Column('date', Text, primary_key=True),
    Column('state', Text, nullable=False),
    Column('origin', Text),
    Column('destination', Text),
    Column('dep_scheduled', Text),
    Column('dep_estimated', Text),
    Column('dep_actual', Text),
    Column('dep_zone', Text),
    Column('dep_terminal', Text),
    Column('dep_gate', Text),
    Column('arr_scheduled', Text),
    Column('arr_estimated', Text),
    Column('arr_actual', Text),
    Column('arr_zone', Text),
    Column('arr_terminal', Text),
    Column('arr_gate', Text),
    Column('fetched_at', Float, nullable=False),
    Column('arr_baggage', Text),
    Column('dep_check_in', Text),
    info={'doc': "the final status (landed, cancelled or diverted) of a flight number on a local departure date, kept for good (a cache shared by everyone on the flight, with no personal data; not part of a backup); a status that can still change is never stored"},
)

flight_checks = Table(
    'flight_checks', metadata,
    Column('flight_number', Text, primary_key=True),
    Column('date', Text, primary_key=True),
    Column('checked_at', Float, nullable=False),
    info={'doc': "when a flight number on a local departure date was last asked about, so the call budget and the check schedule survive a restart; holds no status (a cache shared by everyone on the flight, with no personal data; not part of a backup)"},
)

flight_arrivals = Table(
    'flight_arrivals', metadata,
    Column('segment_id', Integer, primary_key=True, autoincrement=False),
    Column('flight_number', Text, nullable=False),
    Column('date', Text, nullable=False),
    Column('seen_at', Float, nullable=False),
    info={'doc': "when a phone first told the server it was at the arrival airport of one flight booking (a segment), kept with its flight number and local departure date only so it is purged with the flight's check records, so another leg or another trip's booking of the same number and day is not marked: a time and nothing else (not who sent it); replaced by a real status of landed, cancelled or diverted, and removed with the flight's other check records; not part of a backup"},
)

flight_alerts = Table(
    'flight_alerts', metadata,
    Column('flight_number', Text, primary_key=True),
    Column('date', Text, primary_key=True),
    Column('subscription_id', Text),
    Column('subscribed_at', Float),
    Column('ended_at', Float),
    Column('seen', Text),
    Column('made_through', Text),
    info={'doc': "the flight alert subscription made for a flight number on a local departure date (its id at the flight data service, when it was made and when it was deleted, and which marketplace's key made it: RapidAPI, or API.Market before that key was retired) and the last status announced for it, so a change is told once whether a poll or an alert brought it (a cache shared by everyone on the flight, with no personal data; not part of a backup)"},
)

airport_lounges = Table(
    'airport_lounges', metadata,
    Column('iata', Text, primary_key=True),
    Column('fetched_at', Float),
    Column('attempted_at', Float),
    Column('failed', Boolean, nullable=False, server_default=false()),
    Column('sources', Text, nullable=False),
    Column('lounges', Text, nullable=False),
    Column('failure', Text),
    Column('airside_groups', Text),
    info={'doc': "the lounges read for an airport by its IATA code, when they were last read, when a read was last tried, whether that try failed and why (one of a fixed list of reason kinds, never an error text), the web addresses the reading came from and the validated lounges (JSON) and which of its terminals are connected past security (JSON lists of plain terminal names, or empty); public facts about an airport with no personal data, the only store of lounges (not part of a backup)"},
)

lounge_corrections = Table(
    'lounge_corrections', metadata,
    Column('iata', Text, primary_key=True),
    Column('name_key', Text, primary_key=True),
    Column('terminal_key', Text, primary_key=True),
    Column('networks', Text, nullable=False),
    info={'doc': "the household's correction of which lounge networks let you into one lounge, by the airport's IATA code and the lounge's name and terminal normalised to letters and digits, and the chosen networks (JSON list of the fixed network names, never free text); one answer for the whole household, applied over each reading of the airport and kept when the airport is read again"},
)

lounge_checks = Table(
    'lounge_checks', metadata,
    Column('segment_id', Integer, refers('lounge_checks', 'segment_id', 'segments.id', 'CASCADE'), primary_key=True),
    Column('checked_at', Float, nullable=False),
    info={'doc': "the flights whose airports' lounges have been looked up, and when, so each flight is looked up once and never again; holds no lounges and nothing about the booking (not part of a backup)"},
)

settings = Table(
    'settings', metadata,
    Column('key', Text, primary_key=True),
    Column('value', Text),
)

mailboxes = Table(
    'mailboxes', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('owner_sub', Text, nullable=False),
    Column('address', Text, nullable=False),
    Column('token', Text, nullable=False),
    Column('history_id', Text),
    Column('last_scan', Float),
    Column('status', Text, nullable=False),
    Column('last_error', Text),
    Column('created', Float),
    Column('scan_error', Text),
    Column('share_review', Boolean, nullable=False, server_default=false()),
    Column('scan_summary', Text),
    Column('scan_labels', Text),
    UniqueConstraint('owner_sub', 'address', name='uq_mailboxes_owner_address'),
    info={'doc': "Gmail accounts members connected (read-only); each belongs to the member who connected it, its refresh token is kept encrypted; scan_summary is the counts of its last scan (found, read, bookings, review, skipped, capped) and nothing of any message; scan_labels is the list of Gmail label ids its owner chose to scan in full"},
)

mailbox_pending = Table(
    'mailbox_pending', metadata,
    Column('state', Text, primary_key=True),
    Column('owner_sub', Text, nullable=False),
    Column('verifier', Text, nullable=False),
    Column('created', Float, nullable=False),
    info={'doc': 'Gmail connections in progress at Google'},
)

scanned_messages = Table(
    'scanned_messages', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('mailbox_id', Integer, refers('scanned_messages', 'mailbox_id', 'mailboxes.id', 'CASCADE'), nullable=False),
    Column('message_id', Text, nullable=False),
    Column('outcome', Text, nullable=False),
    Column('scanned', Float, nullable=False),
    Column('sender_domain', Text, doc="for an ignored message, its sender's domain, so stopping the ignore brings that sender's mail back; empty for older records"),
    Column('segment_id', Integer, refers('scanned_messages', 'segment_id', 'segments.id', 'SET NULL'), doc='for a follow-up, the booking it was about; empty once that booking is removed'),
    UniqueConstraint('mailbox_id', 'message_id', name='uq_scanned_messages_mailbox_message'),
    info={'doc': "each Gmail message id a scan has looked at and what came of it (booking, unreadable, ignored, skipped, follow-up), so nothing is read twice; holds no content"},
)

review_items = Table(
    'review_items', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('mailbox_id', Integer, refers('review_items', 'mailbox_id', 'mailboxes.id', 'CASCADE'), nullable=False),
    Column('message_id', Text, nullable=False),
    Column('sender_domain', Text, nullable=False),
    Column('received', Text),
    Column('reason', Text, nullable=False),
    Column('created', Float, nullable=False),
    Column('suggestion', Text),
    Column('suggestion_error', Text),
    Column('matches', Text, doc='for a "match" item: the bookings in the message that could be more than one of the segments added by hand (JSON, a list of {booking, candidates}), for the person to settle'),
    Column('gap', Text, doc='for an "incomplete" item: the commonest missing piece, one of a few fixed labels (waypoint/domain/mail/glance.py), never text from the message'),
    Column('reference', Text, doc="a keyed hash of the reservation code the message names, so items about one reservation show as one row; never the code itself; empty when the message names none or several"),
    Column('auto_state', Text, doc='"waiting" while the scan has yet to ask the AI about this item on its own, "read" once its suggestion was made that way; empty otherwise'),
    Column('auto_tries', Integer, nullable=False, server_default='0', doc='how many times asking the AI on its own failed or ended without an answer for this item, reset when the AI answers; the scan stops asking at CAP (waypoint/domain/mail/autoask.py), which is also what a message the scan would not send is set to'),
    Column('parking', Integer, doc='the most parking bookings the message was found to hold when it was read, however many were later dropped or could not be filed; never lowered; empty for an item made before this was kept'),
    UniqueConstraint('mailbox_id', 'message_id', name='uq_review_items_mailbox_message'),
    info={'doc': "mail that looked like a booking but couldn't be read (\"Couldn't read\"), for its mailbox's owner (and the household, when they share it); the message itself is in stored_messages; `suggestion` is the booking's fields (JSON) the optional AI read from it, for the person to confirm or edit, and `suggestion_error` why it couldn't (fixed text)"},
)

stored_messages = Table(
    'stored_messages', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('mailbox_id', Integer, refers('stored_messages', 'mailbox_id', 'mailboxes.id', 'CASCADE'), nullable=False),
    Column('message_id', Text, nullable=False),
    Column('content', Text, nullable=False, doc='the subject, sender, day, text and cleaned HTML of the message (JSON), encrypted (waypoint/storage/secretbox.py)'),
    Column('subject', Text, doc='the subject again, encrypted on its own, so a list of items shows it without opening whole messages'),
    Column('created', Float, nullable=False),
    UniqueConstraint('mailbox_id', 'message_id', name='uq_stored_messages_mailbox_message'),
    info={'doc': "a message kept while a review item waits for it or a booking was made from it (waypoint/storage/stored_mail.py), so it can be read without Gmail; encrypted; deleted when neither holds, and with its mailbox"},
)

segment_messages = Table(
    'segment_messages', metadata,
    Column('segment_id', Integer, refers('segment_messages', 'segment_id', 'segments.id', 'CASCADE'), primary_key=True),
    Column('stored_message_id', Integer, refers('segment_messages', 'stored_message_id', 'stored_messages.id', 'CASCADE'), primary_key=True),
    info={'doc': "which stored messages a booking was made from (an email that made or updated it, or the one a person added it from by hand)"},
)

segment_codes = Table(
    'segment_codes', metadata,
    Column('segment_id', Integer, refers('segment_codes', 'segment_id', 'segments.id', 'CASCADE'), primary_key=True),
    Column('mailbox_id', Integer, refers('segment_codes', 'mailbox_id', 'mailboxes.id', 'CASCADE'), nullable=False),
    Column('content', Text, doc="the picture of a parking booking's gate code (its type and bytes, JSON), encrypted (waypoint/storage/secretbox.py); empty while several pictures qualify and none is chosen"),
    Column('day', Text, doc='the day of the email the picture came from'),
    Column('created', Float, nullable=False),
    Column('opened_by', Integer, refers('segment_codes', 'opened_by', 'stored_messages.id', 'SET NULL'), doc='the stored message that opened, or last reopened, the choice between several pictures: the only message whose pictures may go to the local AI to pick one; empty once a picture is chosen, when that message is deleted and for a choice opened before this was kept'),
    info={'doc': "the gate code's picture kept with a parking booking (waypoint/storage/gate_codes.py); deleted with the booking and with the mailbox it came from; never read, only shown"},
)

ignored_senders = Table(
    'ignored_senders', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('mailbox_id', Integer, refers('ignored_senders', 'mailbox_id', 'mailboxes.id', 'CASCADE'), nullable=False),
    Column('domain', Text, nullable=False),
    UniqueConstraint('mailbox_id', 'domain', name='uq_ignored_senders_mailbox_domain'),
    info={'doc': "sender domains a mailbox's owner chose to stop reviewing: their mail is skipped by later scans"},
)

trusted_senders = Table(
    'trusted_senders', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('mailbox_id', Integer, refers('trusted_senders', 'mailbox_id', 'mailboxes.id', 'CASCADE'), nullable=False),
    Column('domain', Text, nullable=False),
    UniqueConstraint('mailbox_id', 'domain', name='uq_trusted_senders_mailbox_domain'),
    info={'doc': "sender domains whose first generically-read booking its mailbox's owner confirmed: later ones from that sender are filed without review; holds no content"},
)

push_devices = Table(
    'push_devices', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('owner_sub', Text, nullable=False),
    Column('endpoint', Text, nullable=False),
    Column('p256dh', Text, nullable=False),
    Column('auth', Text, nullable=False),
    Column('created', Float, nullable=False),
    UniqueConstraint('endpoint', name='uq_push_devices_endpoint'),
    Index('ix_push_devices_owner', 'owner_sub'),
    info={'doc': "browsers and phones a member turned notifications on for; each ends when its owner can no longer sign in, and doesn't travel in a backup"},
)

app_devices = Table(
    'app_devices', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('owner_sub', Text, nullable=False),
    Column('token', Text, nullable=False, doc="the phone's APNs device token; only the key held by whoever runs this Waypoint can push to it"),
    Column('environment', Text, nullable=False, doc='production or sandbox (a development build of the app)'),
    Column('created', Float, nullable=False),
    UniqueConstraint('token', name='uq_app_devices_token'),
    Index('ix_app_devices_owner', 'owner_sub'),
    info={'doc': "iPhones a member turned notifications on for in the app; each ends when its owner can no longer sign in, and doesn't travel in a backup"},
)

ntfy_destinations = Table(
    'ntfy_destinations', metadata,
    Column('owner_sub', Text, primary_key=True),
    Column('server', Text, nullable=False, doc="the ntfy server's address (scheme, host, any port and path), with no sign-in in it"),
    Column('topic', Text, nullable=False, doc='the topic alerts are published to, encrypted (waypoint/storage/secretbox.py): whoever knows it can usually read it'),
    Column('token', Text, doc='an ntfy access token, encrypted (waypoint/storage/secretbox.py); empty when the server needs none'),
    Column('details', Boolean, nullable=False, server_default=false(), doc='whether an alert carries its own words; off, it only says to open Waypoint'),
    Column('problem', Text, doc='why the last alert failed: unreachable, refused, limited or failed, never text from ntfy; empty once one gets through'),
    Column('created', Float, nullable=False),
    info={'doc': "where a member gets their alerts through ntfy, at most one each; it ends when its owner can no longer sign in, and doesn't travel in a backup"},
)

reminder_prefs = Table(
    'reminder_prefs', metadata,
    Column('owner_sub', Text, primary_key=True),
    Column('check_in', Boolean, nullable=False),
    Column('day_of', Boolean, nullable=False),
    Column('review', Boolean, nullable=False, server_default=true()),
    Column('lounge', Boolean, nullable=False, server_default=true()),
    info={'doc': "which reminders a member gets: \"Check-in opens\" 24 hours before a flight, the day-of summary, a count of booking emails that need review, and the airport lounge alerts (on the iPhone app)"},
)

reminders_sent = Table(
    'reminders_sent', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('owner_sub', Text, nullable=False),
    Column('kind', Text, nullable=False),
    Column('ref', Text, nullable=False),
    Column('sent', Float, nullable=False),
    UniqueConstraint('owner_sub', 'kind', 'ref', name='uq_reminders_sent_owner_kind_ref'),
    info={'doc': "each reminder already sent (a flight's check-in, a day's summary, a booking email waiting for review), so none goes out twice; holds no content"},
)

calendar_feeds = Table(
    'calendar_feeds', metadata,
    Column('owner_sub', Text, primary_key=True),
    Column('key_hash', Text, nullable=False),
    Column('created', Float, nullable=False),
    UniqueConstraint('key_hash', name='uq_calendar_feeds_key_hash'),
    info={'doc': "a member's private calendar feed: only the hash of the random key in its address is kept; ends when its owner can no longer sign in, and doesn't travel in a backup"},
)

oauth_clients = Table(
    'oauth_clients', metadata,
    Column('id', Text, primary_key=True, doc='wpc_...'),
    Column('name', Text),
    Column('redirect_uris', Text, nullable=False, doc='JSON list'),
    Column('auth_method', Text, nullable=False, doc='none | client_secret_post | client_secret_basic'),
    Column('secret_hash', Text, doc='sha256 of the client secret, for the two secret methods'),
    Column('kind', Text, nullable=False, server_default=text("'dcr'"), doc='dcr: registered at /oauth/register'),
    Column('metadata_url', Text, doc='reserved for client ID metadata documents; unused'),
    Column('created', Float, nullable=False),
    Column('last_used', Float),
    info={'doc': 'AI assistants registered to connect to /mcp with OAuth; not in a backup'},
)

oauth_grants = Table(
    'oauth_grants', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('client_id', Text, refers('oauth_grants', 'client_id', 'oauth_clients.id', 'CASCADE'), nullable=False),
    Column('sub', Text, doc='the member who approved it: the assistant sees what they see'),
    Column('email', Text),
    Column('scope', Text, nullable=False, doc='space-separated: read, write'),
    Column('resource', Text, nullable=False, doc='the /mcp address its tokens are for'),
    Column('created', Float, nullable=False),
    Column('last_used', Float),
    Column('revoked', Float),
    Column('revoked_reason', Text),
    Index('ix_oauth_grants_client_id', 'client_id'),
    info={'doc': 'one approval of an assistant on the consent page; its codes and tokens die with it, and it ends when its approver can no longer sign in; not in a backup'},
)

oauth_codes = Table(
    'oauth_codes', metadata,
    Column('code_hash', Text, primary_key=True),
    Column('client_id', Text, refers('oauth_codes', 'client_id', 'oauth_clients.id', 'CASCADE'), nullable=False),
    Column('grant_id', Integer, refers('oauth_codes', 'grant_id', 'oauth_grants.id', 'CASCADE'), nullable=False),
    Column('redirect_uri', Text, nullable=False),
    Column('code_challenge', Text, nullable=False, doc='PKCE, S256'),
    Column('resource', Text, nullable=False),
    Column('created', Float, nullable=False),
    Column('used', Float),
    Index('ix_oauth_codes_grant_id', 'grant_id'),
    info={'doc': 'authorization codes (only a hash of each is kept), single use, for 10 minutes; not in a backup'},
)

oauth_tokens = Table(
    'oauth_tokens', metadata,
    Column('token_hash', Text, primary_key=True),
    Column('kind', Text, nullable=False, doc='access | refresh'),
    Column('grant_id', Integer, refers('oauth_tokens', 'grant_id', 'oauth_grants.id', 'CASCADE'), nullable=False),
    Column('created', Float, nullable=False),
    Column('expires', Float, nullable=False),
    Column('consumed', Float, doc='refresh: when it was traded for a new one'),
    Column('replaced_by', Text, doc='refresh: the hash of the one it was traded for'),
    Index('ix_oauth_tokens_grant_id', 'grant_id'),
    info={'doc': 'access and refresh tokens (only a hash of each is kept); not in a backup'},
)

oauth_consents = Table(
    'oauth_consents', metadata,
    Column('token_hash', Text, primary_key=True),
    Column('params', Text, nullable=False, doc='JSON: the checked authorization request, and who was signed in'),
    Column('created', Float, nullable=False),
    info={'doc': 'consent pages shown and not yet answered (10 minutes); not in a backup'},
)

photo_sources = Table(
    'photo_sources', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('person_id', Integer, refers('photo_sources', 'person_id', 'people.id', 'CASCADE'), nullable=False),
    Column('owner_sub', Text, nullable=False, doc='the member who connected it (users.sub, or "local" without sign-in)'),
    Column('url', Text, nullable=False, doc='the Immich base address: scheme, host and port, no path, no credentials'),
    Column('immich_user_id', Text, nullable=False, doc='the Immich user the key belonged to when connected; a new key must answer the same id'),
    Column('api_key', Text, nullable=False, doc='the Immich API key, encrypted (waypoint/storage/secretbox.py)'),
    Column('label', Text),
    Column('status', Text, nullable=False, doc='ok | refused | unreachable | off'),
    Column('last_sync', Float, doc='epoch seconds of the last completed sync'),
    Column('last_error', Text, doc='one of a few fixed sentences, never text from Immich'),
    Column('created', Float, nullable=False),
    UniqueConstraint('person_id', 'url', 'immich_user_id', name='uq_photo_sources_person_url_user'),
    info={'doc': "an Immich library Waypoint reads photos from, for one person in People; the key is encrypted and never leaves the server"},
)

photos = Table(
    'photos', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('source_id', Integer, refers('photos', 'source_id', 'photo_sources.id', 'CASCADE'), nullable=False),
    Column('asset_id', Text, nullable=False, doc='the Immich asset id'),
    Column('asset_updated', Text, nullable=False, doc="Immich's updatedAt when last seen"),
    Column('kind', Text, nullable=False, doc='image | video'),
    Column('taken_utc', Text, nullable=False, doc="ISO instant in UTC, from Immich's fileCreatedAt"),
    Column('taken_local', Text, nullable=False, doc="YYYY-MM-DDTHH:MM, the wall clock where it was taken (Immich's localDateTime)"),
    Column('taken_offset', Integer, doc='minutes from UTC when Immich gives one; display only'),
    Column('latitude', Float),
    Column('longitude', Float),
    Column('location_source', Text, doc='exif | inferred; empty without a location'),
    Column('state', Text),
    Column('country', Text),
    Column('trip_id', Integer, refers('photos', 'trip_id', 'trips.id', 'SET NULL')),
    Column('segment_id', Integer, refers('photos', 'segment_id', 'segments.id', 'SET NULL')),
    Column('match', Text, nullable=False, doc='place | time | far | ambiguous | home | none'),
    Column('distance_km', Float),
    Column('decided_by', Text, doc='auto | owner; the sync never overwrites the trip of an owner row'),
    Column('seen', Float, nullable=False, doc='epoch seconds the sync last saw it in Immich'),
    Column('decided_at', Float, doc='epoch seconds of the owner placement, set with decided_by = owner and cleared with it; Undo must name it, so an older request never reverses a newer choice on the same trip'),
    UniqueConstraint('source_id', 'asset_id', name='uq_photos_source_asset'),
    Index('ix_photos_trip_id', 'trip_id'),
    Index('ix_photos_segment_id', 'segment_id'),
    Index('ix_photos_source_id_taken_utc', 'source_id', 'taken_utc'),
    info={'doc': "a reference to one Immich asset inside a granted trip's window and how it matched: no pixels, file names or camera data; a row exists only for a trip its person shared, and its person's choice of trip lives here"},
)

photo_grants = Table(
    'photo_grants', metadata,
    Column('person_id', Integer, refers('photo_grants', 'person_id', 'people.id', 'CASCADE'), primary_key=True),
    Column('trip_id', Integer, refers('photo_grants', 'trip_id', 'trips.id', 'CASCADE'), primary_key=True),
    Column('scope', Text, nullable=False, server_default=text("'only_me'"), doc='only_me | trip: who sees the photos the person shared on this trip'),
    Column('revoked', Float, doc='null while the grant is active; epoch seconds when sharing was stopped or the prompt declined'),
    Column('changed', Float, nullable=False, doc='epoch seconds of the last grant, scope change or revoke'),
    Column('granted_by', Text, nullable=False, doc='the member accountable for the grant (users.sub): the person, their steward, or who set Share on all my trips'),
    Column('ask_again', Boolean, nullable=False, server_default=false(), doc="set when someone else's change made the trip longer and dropped this grant from Trip to Only me; the trip asks the person again"),
    CheckConstraint("scope IN ('only_me', 'trip')", name='ck_photo_grants_scope'),
    Index('ix_photo_grants_trip_id', 'trip_id'),
    info={'doc': "whether a person's photos may be used on a trip, and who sees them; a revoked row grants nothing and is kept so the trip shows a reminder instead of the prompt"},
)

photo_exclusions = Table(
    'photo_exclusions', metadata,
    Column('person_id', Integer, refers('photo_exclusions', 'person_id', 'people.id', 'CASCADE'), primary_key=True),
    Column('asset_id', Text, primary_key=True, doc='the Immich asset id, so the exclusion outlives the photo row and a re-sync'),
    Column('trip_id', Integer, refers('photo_exclusions', 'trip_id', 'trips.id', 'CASCADE'), primary_key=True),
    Column('created', Float, nullable=False),
    Column('was_trip_id', Integer, refers('photo_exclusions', 'was_trip_id', 'trips.id', 'SET NULL'), doc='where the row was when removed, if its person had placed it by hand; Put back restores it there'),
    Index('ix_photo_exclusions_trip_id', 'trip_id'),
    info={'doc': "a photo its person took off a trip (Remove from this trip): never shown, counted or pinned there for anyone, whatever a sync brings back"},
)

driving_routes = Table(
    'driving_routes', metadata,
    Column('trip_id', Integer, refers('driving_routes', 'trip_id', 'trips.id', 'CASCADE'), primary_key=True),
    Column('from_lat', Integer, primary_key=True, doc="the drive's start latitude in ten-thousandths of a degree (the 4-decimal rounding the web app keys a drive by)"),
    Column('from_lon', Integer, primary_key=True),
    Column('to_lat', Integer, primary_key=True),
    Column('to_lon', Integer, primary_key=True),
    Column('path', Text, nullable=False, doc='JSON list of [latitude, longitude] pairs, as the browser computed them'),
    Column('stored', Float, nullable=False),
    info={'doc': "the path MapKit drew for a drive (a car leg between two stops) of a trip, kept so any device of the people who can see that trip reuses it; only ever read or written through that trip, and removed with it"},
)

photo_sharing_prefs = Table(
    'photo_sharing_prefs', metadata,
    Column('person_id', Integer, refers('photo_sharing_prefs', 'person_id', 'people.id', 'CASCADE'), primary_key=True),
    Column('default_scope', Text, nullable=False, server_default=text("'only_me'"), doc='the scope the prompt preselects and Share on all my trips shares with'),
    Column('share_all', Boolean, nullable=False, server_default=false(), doc='Share on all my trips: every trip the person is on, including ones joined later, is shared without asking'),
    Column('set_by', Text, doc='the member who last turned share_all on (users.sub); the setting ends with their access'),
    Column('share_all_since', Float, doc='epoch seconds share_all was last turned on; null while off. A revoked row older than this was declined before the setting'),
    Column('steward_sub', Text, doc='for a person without a sign-in, the member who shares for them (users.sub), set with their first library; null for a person with a sign-in'),
    CheckConstraint("default_scope IN ('only_me', 'trip')", name='ck_photo_sharing_prefs_default_scope'),
    info={'doc': "a person's photo sharing preferences: the default scope and the standing Share on all my trips setting"},
)

photo_trip_syncs = Table(
    'photo_trip_syncs', metadata,
    Column('source_id', Integer, refers('photo_trip_syncs', 'source_id', 'photo_sources.id', 'CASCADE'), primary_key=True),
    Column('trip_id', Integer, refers('photo_trip_syncs', 'trip_id', 'trips.id', 'CASCADE'), primary_key=True),
    Column('window_start', Text, nullable=False),
    Column('window_end', Text, nullable=False),
    Column('cursor', Text, doc="Immich's updatedAfter for the next incremental run; moves only when a traversal completes"),
    Column('fetch_started', Text, doc='UTC time the traversal in progress began; becomes the cursor when it completes'),
    Column('synced', Float),
    Column('resume_after', Text, doc='the capture time a stopped traversal continues from (keyset paging, inclusive)'),
    Column('inputs', Text, doc="a digest of what the matcher reads for this trip and the Home point, so a change to them re-places the trip's rows"),
    Column('relist_gen', Integer, doc="the source's re-list generation this window last completed a full traversal under; null before one"),
    info={'doc': "what each photo source has fetched for each trip's window, so a changed window is fetched again and an unchanged one incrementally"},
)

AUTO_ID = {t.name for t in metadata.tables.values() if 'id' in t.c and t.c.id.autoincrement is True}
