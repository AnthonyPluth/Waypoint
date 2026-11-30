# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

(The iOS app is a Capacitor wrapper around the same web app; it does not have its own native design language.)

## Users

A household (typically two adults, children, occasional guests) that travels several times a year. The primary use is on phones on the day of travel: at the airport, the hotel desk or the rental counter, each person needs to see what's next, its local time, and the confirmation code to show. One member usually also plans and maintains bookings on a desktop, but that is secondary.

## Product Purpose

Waypoint shows each person the trips they're on, keeps the family's loyalty and Known Traveler numbers in one place so anyone can book for anyone, and reads booking emails on the household's own server to build trips automatically. Success: on travel day nobody digs through email; the next thing and its code are on screen in a second, even offline.

## Positioning

Self-hosted and private for one household: email is read on the household's own server and never stored in the clear; nothing is sent to analytics or hosted services; loyalty numbers are encrypted and masked. A family's shared travel record rather than a single traveller's booking console.

## Operating Context

- Day of travel, on a phone, often one-handed, walking, in bright or dim terminals, sometimes offline (upcoming trips are cached encrypted on the device).
- Times are always shown in the zone where they happen (the airport's or hotel's own time).
- Booking kinds: flights, stays, rental cars, trains, cruises, parking.
- Emails Waypoint couldn't read wait in Review.
- Past trips keep photos, a route replay and stats (distance, nights, places).

## Capabilities and Constraints

- Pages: Upcoming, Trips (past and future), Trip, booking details, Stats, People, Review, Settings, live flight status.
- Optional: live flight status, reminders, calendar feed, local Ollama AI fallback, MCP access, MapKit maps.
- Dark mode only (owner requirement).
- AGENTS.md "Waypoint's promises" are binding: privacy of email, trip visibility per person, masked loyalty numbers.
- Design changes need the owner's sign-off (see `.claude/skills/fleet-design-signoff`); merging a design PR is the sign-off.

## Brand Commitments

- Name: Waypoint.
- Dark mode only.
- Everything else (logo, colour, type) is open to replacement.
- Visual direction: the category standard, played straight (grey-on-black, system-native feel). Quality bar: Flighty, Apple Wallet / iOS, and airline day-of-travel apps (Delta, United).
- Upcoming's next booking shows what, local time, confirmation code and kind-specific facts; not travellers or cost.
- The progress tracker (flight arc, stay progress) appears only while a booking is under way, and stays subtle.

## Evidence on Hand

- Demo data under `demo/` (London, San Francisco, Auckland, Chicago, Seattle, Denver trips; household Jane, Sam, Mia Doe and guest Grace Jones).
- Current UI screenshots in `docs/src/assets/screenshots/`; earlier signed-off designs in `docs/design/`.

## Product Principles

1. The next thing first: on a phone, the next booking, its local time and its code read in under a second.
2. Local time, always labelled with where it is.
3. Private by default: show the minimum, mask what's sensitive until asked.
4. One household, many people: always clear who is on what.
5. Works offline on travel day.

## Accessibility & Inclusion

Readable at a glance while walking: large type for times and codes, contrast at least WCAG AA, touch targets of at least 44px, reduced motion respected. Used by children as well as adults.
