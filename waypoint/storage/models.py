from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase, Mapped

from . import schema


class Base(DeclarativeBase):
    metadata = schema.metadata


class AuthPending(Base):
    __table__ = schema.auth_pending
    state: Mapped[str]
    nonce: Mapped[str | None]
    verifier: Mapped[str | None]
    next: Mapped[str | None]
    created: Mapped[float | None]


class AuthSession(Base):
    __table__ = schema.auth_sessions
    token_hash: Mapped[str]
    sub: Mapped[str | None]
    email: Mapped[str | None]
    name: Mapped[str | None]
    created: Mapped[float | None]
    expires: Mapped[float | None]
    id_token: Mapped[str | None]
    grant_id: Mapped[int | None]


class User(Base):
    __table__ = schema.users
    sub: Mapped[str]
    email: Mapped[str | None]
    name: Mapped[str | None]
    first_name: Mapped[str | None]
    last_seen: Mapped[float | None]


class Person(Base):
    __table__ = schema.people
    id: Mapped[int]
    display_name: Mapped[str]
    first_name: Mapped[str | None]
    legal_name: Mapped[str | None]
    aliases: Mapped[str | None]
    user_sub: Mapped[str | None]
    links: Mapped[str | None]
    claim_dismissed: Mapped[bool | None]


class Airport(Base):
    __table__ = schema.airports
    code: Mapped[str]
    name: Mapped[str]
    city: Mapped[str]
    country: Mapped[str]
    zone: Mapped[str]
    latitude: Mapped[float]
    longitude: Mapped[float]


class Airline(Base):
    __table__ = schema.airlines
    code: Mapped[str]
    icao: Mapped[str | None]
    name: Mapped[str]
    country: Mapped[str | None]


class BrandLogo(Base):
    __table__ = schema.brand_logos
    key: Mapped[str]
    name: Mapped[str]
    logo: Mapped[bytes | None]
    logo_type: Mapped[str | None]
    checked: Mapped[str | None]
    source: Mapped[str | None]


class Trip(Base):
    __table__ = schema.trips
    id: Mapped[int]
    name: Mapped[str]
    start_date: Mapped[str | None]
    end_date: Mapped[str | None]
    destination: Mapped[str | None]
    destination_manual: Mapped[bool]
    notes: Mapped[str | None]
    auto: Mapped[bool]
    booked_by: Mapped[int | None]
    done_at: Mapped[float | None]


class TripPerson(Base):
    __table__ = schema.trip_people
    id: Mapped[int]
    trip_id: Mapped[int]
    person_id: Mapped[int]


class TripExclusion(Base):
    __table__ = schema.trip_exclusions
    id: Mapped[int]
    trip_id: Mapped[int]
    person_id: Mapped[int]


class SegmentExclusion(Base):
    __table__ = schema.segment_exclusions
    id: Mapped[int]
    segment_id: Mapped[int]
    person_id: Mapped[int]


class Segment(Base):
    __table__ = schema.segments
    id: Mapped[int]
    trip_id: Mapped[int]
    kind: Mapped[str]
    status: Mapped[str]
    confirmation: Mapped[str | None]
    provider: Mapped[str | None]
    start_local: Mapped[str]
    start_zone: Mapped[str]
    end_local: Mapped[str]
    end_zone: Mapped[str]
    origin: Mapped[str | None]
    destination: Mapped[str | None]
    details: Mapped[str | None]
    manage_url: Mapped[str | None]
    source: Mapped[str]
    booked_by: Mapped[int | None]
    locked_fields: Mapped[str | None]
    check_times: Mapped[bool]
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    geo_precision: Mapped[str | None]
    travelers_from_trip: Mapped[bool]
    price_minor: Mapped[int | None]
    price_currency: Mapped[str | None]
    price_source: Mapped[str | None]
    email_updated: Mapped[float | None]
    email_update: Mapped[str | None]


class SegmentTraveler(Base):
    __table__ = schema.segment_travelers
    id: Mapped[int]
    segment_id: Mapped[int]
    person_id: Mapped[int | None]
    name: Mapped[str | None]
    seat: Mapped[str | None]


class SegmentPort(Base):
    __table__ = schema.segment_ports
    id: Mapped[int]
    segment_id: Mapped[int]
    position: Mapped[int]
    name: Mapped[str]
    zone: Mapped[str]
    arrive_local: Mapped[str | None]
    depart_local: Mapped[str | None]


class SegmentRecipient(Base):
    __table__ = schema.segment_recipients
    id: Mapped[int]
    segment_id: Mapped[int]
    person_id: Mapped[int]


class LoyaltyId(Base):
    __table__ = schema.loyalty_ids
    id: Mapped[int]
    person_id: Mapped[int]
    kind: Mapped[str]
    program: Mapped[str]
    number: Mapped[str]
    expiry: Mapped[str | None]
    notes: Mapped[str | None]


class FlightCheck(Base):
    __table__ = schema.flight_checks
    flight_number: Mapped[str]
    date: Mapped[str]
    checked_at: Mapped[float]


class FlightArrival(Base):
    __table__ = schema.flight_arrivals
    segment_id: Mapped[int]
    flight_number: Mapped[str]
    date: Mapped[str]
    seen_at: Mapped[float]


class FlightStatus(Base):
    __table__ = schema.flight_status
    flight_number: Mapped[str]
    date: Mapped[str]
    state: Mapped[str]
    origin: Mapped[str | None]
    destination: Mapped[str | None]
    dep_scheduled: Mapped[str | None]
    dep_estimated: Mapped[str | None]
    dep_actual: Mapped[str | None]
    dep_zone: Mapped[str | None]
    dep_terminal: Mapped[str | None]
    dep_gate: Mapped[str | None]
    arr_scheduled: Mapped[str | None]
    arr_estimated: Mapped[str | None]
    arr_actual: Mapped[str | None]
    arr_zone: Mapped[str | None]
    arr_terminal: Mapped[str | None]
    arr_gate: Mapped[str | None]
    arr_baggage: Mapped[str | None]
    dep_check_in: Mapped[str | None]
    fetched_at: Mapped[float]


class FlightAlert(Base):
    __table__ = schema.flight_alerts
    flight_number: Mapped[str]
    date: Mapped[str]
    subscription_id: Mapped[str | None]
    subscribed_at: Mapped[float | None]
    ended_at: Mapped[float | None]
    seen: Mapped[str | None]
    made_through: Mapped[str | None]


class AirportLounges(Base):
    __table__ = schema.airport_lounges
    iata: Mapped[str]
    fetched_at: Mapped[float | None]
    attempted_at: Mapped[float | None]
    failed: Mapped[bool]
    sources: Mapped[str]
    lounges: Mapped[str]
    failure: Mapped[str | None]
    airside_groups: Mapped[str | None]


class LoungeCorrection(Base):
    __table__ = schema.lounge_corrections
    iata: Mapped[str]
    name_key: Mapped[str]
    terminal_key: Mapped[str]
    networks: Mapped[str]


class LoungeCheck(Base):
    __table__ = schema.lounge_checks
    segment_id: Mapped[int]
    checked_at: Mapped[float]


class Setting(Base):
    __table__ = schema.settings
    key: Mapped[str]
    value: Mapped[str | None]


class Mailbox(Base):
    __table__ = schema.mailboxes
    id: Mapped[int]
    owner_sub: Mapped[str]
    address: Mapped[str]
    token: Mapped[str]
    history_id: Mapped[str | None]
    last_scan: Mapped[float | None]
    status: Mapped[str]
    last_error: Mapped[str | None]
    created: Mapped[float | None]
    scan_error: Mapped[str | None]
    scan_summary: Mapped[str | None]
    scan_labels: Mapped[str | None]
    share_review: Mapped[bool]


class MailboxPending(Base):
    __table__ = schema.mailbox_pending
    state: Mapped[str]
    owner_sub: Mapped[str]
    verifier: Mapped[str]
    created: Mapped[float]


class ScannedMessage(Base):
    __table__ = schema.scanned_messages
    id: Mapped[int]
    mailbox_id: Mapped[int]
    message_id: Mapped[str]
    outcome: Mapped[str]
    scanned: Mapped[float]
    sender_domain: Mapped[str | None]
    segment_id: Mapped[int | None]


class ReviewItem(Base):
    __table__ = schema.review_items
    id: Mapped[int]
    mailbox_id: Mapped[int]
    message_id: Mapped[str]
    sender_domain: Mapped[str]
    received: Mapped[str | None]
    reason: Mapped[str]
    created: Mapped[float]
    suggestion: Mapped[str | None]
    suggestion_error: Mapped[str | None]
    gap: Mapped[str | None]
    matches: Mapped[str | None]
    reference: Mapped[str | None]
    auto_state: Mapped[str | None]
    auto_tries: Mapped[int]
    parking: Mapped[int | None]


class StoredMessage(Base):
    __table__ = schema.stored_messages
    id: Mapped[int]
    mailbox_id: Mapped[int]
    message_id: Mapped[str]
    content: Mapped[str]
    subject: Mapped[str | None]
    created: Mapped[float]


class SegmentMessage(Base):
    __table__ = schema.segment_messages
    segment_id: Mapped[int]
    stored_message_id: Mapped[int]


class SegmentCode(Base):
    __table__ = schema.segment_codes
    segment_id: Mapped[int]
    mailbox_id: Mapped[int]
    content: Mapped[str | None]
    day: Mapped[str | None]
    created: Mapped[float]
    opened_by: Mapped[int | None]


class IgnoredSender(Base):
    __table__ = schema.ignored_senders
    id: Mapped[int]
    mailbox_id: Mapped[int]
    domain: Mapped[str]


class TrustedSender(Base):
    __table__ = schema.trusted_senders
    id: Mapped[int]
    mailbox_id: Mapped[int]
    domain: Mapped[str]


class PushDevice(Base):
    __table__ = schema.push_devices
    id: Mapped[int]
    owner_sub: Mapped[str]
    endpoint: Mapped[str]
    p256dh: Mapped[str]
    auth: Mapped[str]
    created: Mapped[float]


class AppDevice(Base):
    __table__ = schema.app_devices
    id: Mapped[int]
    owner_sub: Mapped[str]
    token: Mapped[str]
    environment: Mapped[str]
    created: Mapped[float]


class NtfyDestination(Base):
    __table__ = schema.ntfy_destinations
    owner_sub: Mapped[str]
    server: Mapped[str]
    topic: Mapped[str]
    token: Mapped[str | None]
    details: Mapped[bool]
    problem: Mapped[str | None]
    created: Mapped[float]


class ReminderPrefs(Base):
    __table__ = schema.reminder_prefs
    owner_sub: Mapped[str]
    check_in: Mapped[bool]
    day_of: Mapped[bool]
    review: Mapped[bool]
    lounge: Mapped[bool]


class ReminderSent(Base):
    __table__ = schema.reminders_sent
    id: Mapped[int]
    owner_sub: Mapped[str]
    kind: Mapped[str]
    ref: Mapped[str]
    sent: Mapped[float]


class CalendarFeed(Base):
    __table__ = schema.calendar_feeds
    owner_sub: Mapped[str]
    key_hash: Mapped[str]
    created: Mapped[float]


class OAuthClient(Base):
    __table__ = schema.oauth_clients
    id: Mapped[str]
    name: Mapped[str | None]
    redirect_uris: Mapped[str]
    auth_method: Mapped[str]
    secret_hash: Mapped[str | None]
    kind: Mapped[str]
    metadata_url: Mapped[str | None]
    created: Mapped[float]
    last_used: Mapped[float | None]


class OAuthGrant(Base):
    __table__ = schema.oauth_grants
    id: Mapped[int]
    client_id: Mapped[str]
    sub: Mapped[str | None]
    email: Mapped[str | None]
    scope: Mapped[str]
    resource: Mapped[str]
    created: Mapped[float]
    last_used: Mapped[float | None]
    revoked: Mapped[float | None]
    revoked_reason: Mapped[str | None]


class OAuthCode(Base):
    __table__ = schema.oauth_codes
    code_hash: Mapped[str]
    client_id: Mapped[str]
    grant_id: Mapped[int]
    redirect_uri: Mapped[str]
    code_challenge: Mapped[str]
    resource: Mapped[str]
    created: Mapped[float]
    used: Mapped[float | None]


class OAuthToken(Base):
    __table__ = schema.oauth_tokens
    token_hash: Mapped[str]
    kind: Mapped[str]
    grant_id: Mapped[int]
    created: Mapped[float]
    expires: Mapped[float]
    consumed: Mapped[float | None]
    replaced_by: Mapped[str | None]


class OAuthConsent(Base):
    __table__ = schema.oauth_consents
    token_hash: Mapped[str]
    params: Mapped[str]
    created: Mapped[float]


class PhotoSource(Base):
    __table__ = schema.photo_sources
    id: Mapped[int]
    person_id: Mapped[int]
    owner_sub: Mapped[str]
    url: Mapped[str]
    immich_user_id: Mapped[str]
    api_key: Mapped[str]
    label: Mapped[str | None]
    status: Mapped[str]
    last_sync: Mapped[float | None]
    last_error: Mapped[str | None]
    created: Mapped[float]


class Photo(Base):
    __table__ = schema.photos   # nosemgrep: waypoint-photo-access -- the table's mapping, the one place models.py names it
    id: Mapped[int]
    source_id: Mapped[int]
    asset_id: Mapped[str]
    asset_updated: Mapped[str]
    kind: Mapped[str]
    taken_utc: Mapped[str]
    taken_local: Mapped[str]
    taken_offset: Mapped[int | None]
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    location_source: Mapped[str | None]
    state: Mapped[str | None]
    country: Mapped[str | None]
    trip_id: Mapped[int | None]
    segment_id: Mapped[int | None]
    match: Mapped[str]
    distance_km: Mapped[float | None]
    decided_by: Mapped[str | None]
    seen: Mapped[float]
    decided_at: Mapped[float | None]


class PhotoTripSync(Base):
    __table__ = schema.photo_trip_syncs
    source_id: Mapped[int]
    trip_id: Mapped[int]
    window_start: Mapped[str]
    window_end: Mapped[str]
    cursor: Mapped[str | None]
    resume_after: Mapped[str | None]
    inputs: Mapped[str | None]
    fetch_started: Mapped[str | None]
    synced: Mapped[float | None]
    relist_gen: Mapped[int | None]


class PhotoGrant(Base):
    __table__ = schema.photo_grants
    person_id: Mapped[int]
    trip_id: Mapped[int]
    scope: Mapped[str]
    revoked: Mapped[float | None]
    changed: Mapped[float]
    granted_by: Mapped[str]
    ask_again: Mapped[bool]


class PhotoExclusion(Base):
    __table__ = schema.photo_exclusions
    person_id: Mapped[int]
    asset_id: Mapped[str]
    trip_id: Mapped[int]
    created: Mapped[float]
    was_trip_id: Mapped[int | None]


class PhotoSharingPrefs(Base):
    __table__ = schema.photo_sharing_prefs
    person_id: Mapped[int]
    default_scope: Mapped[str]
    share_all: Mapped[bool]
    set_by: Mapped[str | None]
    share_all_since: Mapped[float | None]
    steward_sub: Mapped[str | None]


class DrivingRoute(Base):
    __table__ = schema.driving_routes
    trip_id: Mapped[int]
    from_lat: Mapped[int]
    from_lon: Mapped[int]
    to_lat: Mapped[int]
    to_lon: Mapped[int]
    path: Mapped[str]
    stored: Mapped[float]
