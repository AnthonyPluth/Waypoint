---
version: 1
slug: "frontend-src-pages-upcoming-svelte"
primary_target: "frontend/src/pages/Upcoming.svelte"
related_targets: ["frontend/src/pages/Trip.svelte"]
---

# Upcoming and Trip (redesign)

Scope: Upcoming and the Trip itinerary, phone first, desktop second. Mode: Operate.
Audience and job: a household member on travel day, on a phone, needing the next booking, its local time and its confirmation code in under a second.
Constraints: dark only; no travellers or cost on the Upcoming card; tracker only while under way and subtle; offline copy works.

## Direction contract

THESIS: A travel day app at the craft of Flighty, Apple Wallet and the best airline apps; refuses both the dark SaaS dashboard of cards and any themed costume.
OWN-WORLD: True-black ground, iOS dark grouped greys (#1C1C1E surfaces, #2C2C2E fills), a light-grey text hierarchy, one system blue for actions, green/orange/red only for states. Inter as the SF-like workhorse with tabular numerals. Grouped inset lists, large titles, hairline separators.
STORY: Open the app, see what's next and when in local time, show or copy the code, act (directions, check-in), then glance down the rest of the day and trip.
FIRST VIEWPORT: Phone: large title "Upcoming" with offline state; the next-booking module (kind, name, local time at 48px+ with its city, countdown, the confirmation code in a large copy field, kind-specific facts like gate, terminal, seats, then Directions/Copy); the rest of today begins above the tab bar. Desktop: sidebar, next-booking module beside the day list.
FORM: canon (the category standard, standing exit), chosen by the owner after mockups of four directions; seed:20c5d18c1ba3b550
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
