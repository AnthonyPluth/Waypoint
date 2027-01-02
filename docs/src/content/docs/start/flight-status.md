---
title: Live flight status
description: Delays, gates, baggage claims and cancellations on a flight’s card, and a push when they change, from FlightAware’s AeroAPI and AeroDataBox, each within its own monthly call budget.
sidebar:
  order: 5
---

Waypoint can show a flight’s live status (on time, delayed, departed, landed, cancelled or diverted), its gate and terminal, and its expected times, beside the booked times on the flight’s card. The booking stays the record: a status is shown next to what you booked and never written over it. Times are the airports’ own clocks, as everywhere in Waypoint (see [Trips](/Waypoint/start/trips/)).

On Upcoming, the next flight becomes a small card from a day before departure until it lands: the route with a plane on its line, the status, the times (amber when late), the terminal and gate, and when the status was last updated. A **Flights today** list under it shows each of today’s flights as a row with its route, flight number, time and status, and a flight in the day-by-day list opens the flight’s live status view directly. Each of them opens that view in one tap, and none of them has a Refresh button: they show what Waypoint holds.

Once a flight has landed, the card shows which **baggage claim** to go to (“Bag claim 7”) as soon as the airport assigns one, and Waypoint can tell you by push notification when something changes (see [Flight alerts](#flight-alerts)).

The status comes from [FlightAware’s AeroAPI](https://www.flightaware.com/commercial/aeroapi/), from [AeroDataBox](https://rapidapi.com/aedbx-aedbx/api/aerodatabox) through [RapidAPI](https://rapidapi.com), or from both. It is off until you give Waypoint a key, and then only a flight number and a date (or a window of time around its departure) ever leave your server.

**Which one is asked.** AeroAPI gives gates, terminals and baggage claim hours ahead, including for US domestic flights where AeroDataBox often has none, but it only answers for flights leaving within about two days. So when both are set up, Waypoint asks AeroAPI for a flight that leaves within that window, and asks AeroDataBox when AeroAPI has no such flight or fails, and for every flight further out. With only one set up, only that one is asked, and a flight AeroAPI can’t answer yet is simply not checked. Each has its own monthly budget (see [The call budget](#the-call-budget)).

:::caution[Before you set up both]
FlightAware’s [Personal licence](https://www.flightaware.com/commercial/aeroapi/AeroAPI_Personal_License_Jul2026_v2.pdf) doesn’t allow its data to be used with, or as a backfill to, another live flight service without FlightAware’s written permission. Ask them first, or use one.
:::

## Set it up with FlightAware

1. Make an account at [flightaware.com/aeroapi](https://www.flightaware.com/commercial/aeroapi/) and create an AeroAPI key. AeroAPI is paid per request, with a monthly free allowance; check FlightAware’s current prices and its personal-use terms before you rely on it.
2. Give Waypoint the key as `WAYPOINT_FLIGHTAWARE_KEY` ([how](#where-the-keys-go)) and restart it.
3. In **Settings → Account → Flight status**, set the **monthly limit** to the number of requests you are willing to spend (the default is 100, about what the free allowance covers at its per-request price).

## Set it up with AeroDataBox

1. Make an account at [rapidapi.com](https://rapidapi.com) and open the **AeroDataBox** API.
2. Subscribe to a plan. At the time of writing the free **Basic** plan allows [400 units a month](https://aerodatabox.com/pricing); a bigger plan works too.
3. Copy your key: the `X-RapidAPI-Key` value in the API’s code samples.
4. Give Waypoint the key as `WAYPOINT_AERODATABOX_KEY` ([how](#where-the-keys-go)) and restart it.
5. Set the **monthly limit** in **Settings → Account → Flight status** (the default is 400). Waypoint counts calls, and one status check [takes two units](https://api.market/blog/aedbx/aerodatabox/aerodatabox-flight-data-api-tutorial), so set it to 200 on the free plan, or to half your plan’s units.

This key turns on [flight alerts](#flight-alerts) too, when Waypoint has a public `https://` address. They use the same plan and the same monthly limit.

## Where the keys go

Waypoint reads both keys from its environment, in `.env` or [from Infisical](/Waypoint/start/docker/#secrets-from-infisical):

| Variable | Key |
|---|---|
| `WAYPOINT_FLIGHTAWARE_KEY` | FlightAware AeroAPI |
| `WAYPOINT_AERODATABOX_KEY` | AeroDataBox (RapidAPI) |

Set either, or both. Settings takes no key and doesn’t show one: only the monthly limits are changed there. A service with no key says there that it is off and which variable turns it on, and one that refused its key says which variable to correct. To turn a service off, remove its variable and restart Waypoint.

**Changing a key.** Change it on the server and restart Waypoint. That ends a pause that came from the service refusing the old key. For AeroDataBox, Waypoint also cancels the alert subscriptions it made, with the old key if it still has it and otherwise with the new one, and subscribes again with the new key. A subscription it can’t cancel (it belongs to another RapidAPI account) stays at AeroDataBox and can use up credits there; Waypoint gives itself a new secret address, so nothing it still sends is accepted. The same goes for every subscription Waypoint still had when you remove the variable. To notice a change, Waypoint keeps a hash of the key, made with your `WAYPOINT_SECRET_KEY`, never the key.

**A key you saved in Settings before.** Earlier versions kept the keys in Waypoint. A key saved then keeps working. Settings doesn’t mention it, but the log names the variable to move it to at each start. Move it when you like: set the variable and restart Waypoint, which deletes the saved copy when it starts, so new backups don’t hold it. (A backup you restore can bring an old copy back. It isn’t used while the variable is set, and the next start deletes it.) Waypoint can’t show you a saved key, so copy it from FlightAware or RapidAPI. To turn off a service that still uses a saved key, move the key first, then remove the variable and restart again. Any alert subscriptions it made then stay at AeroDataBox, as above, and can use up credits there.

**`RAPIDAPI_KEY`**, which much earlier versions read, isn’t read any more. If it is set and Waypoint has no AeroDataBox key, the log says so at each start: rename it to `WAYPOINT_AERODATABOX_KEY`.

## Flight alerts

Checking on a schedule can’t know that a gate changed ten minutes ago or that a belt has just been assigned. For that, Waypoint can ask AeroDataBox to tell it, and then tells you.

**What you get.** A push notification, wherever you already get your [reminders](/Waypoint/start/reminders/) (your devices or [ntfy](/Waypoint/start/reminders/#through-ntfy)) and for the people on the flight, when:

- a baggage claim is first assigned, or changes (“Baggage claim for AA 102: belt 7”);
- the departure or arrival terminal or gate changes (“AA 102 gate changed: B14 → C3”);
- the flight becomes delayed, its estimated departure moves by 15 minutes or more (or its arrival, once it is in the air), or it is back on time;
- it is cancelled, diverted, has departed or has landed.

A change is told once, whether a scheduled check or an alert brought it, and only to someone who can see that flight and has the check-in or day-of reminders switched on. A message holds the flight number, airports, times, gates and belt, and nothing else: no confirmation code, loyalty number or other traveller’s details.

**What it needs.**

1. **An AeroDataBox key**, [set up as above](#set-it-up-with-aerodatabox). With only FlightAware there are just the scheduled checks. There is no second key and no switch: with the key and a public address, alerts are on.
2. **The current version of an AeroDataBox plan.** AeroDataBox’s alerts need a plan subscribed to in 2026 or later. If you subscribed before, the scheduled checks keep working but alerts don’t start and the log points at an outdated plan: on RapidAPI, unsubscribe from AeroDataBox and subscribe again.
3. **Waypoint reachable from the internet over HTTPS.** AeroDataBox pushes each alert to a web address, so `WAYPOINT_PUBLIC_URL` must be an `https://` address that works from outside your home network (behind a reverse proxy with a certificate). Without one, Waypoint creates no subscriptions, says so once in its log, and carries on with the scheduled checks.

**How it works.** On the morning of a flight (the departure airport’s local midnight, or the first check after it) Waypoint subscribes to that flight number. AeroDataBox then posts each update to a secret address on your Waypoint (`/hooks/flight-status/…`), which Waypoint stores like a polled status without asking the service again. Waypoint keeps the subscription until 30 minutes after the flight arrives at the gate, or after it lands if no gate time arrives, then deletes it. A cancellation or a diversion ends it at once, and if neither time ever comes, a safety limit of three and a half hours after the estimated arrival does. A subscription is by flight number only, so it also fires for that number’s other days and legs: Waypoint uses the update for the right date and departure airport and ignores the rest. Two bookings of one flight share one subscription. The scheduled checks keep running as the fallback, and a problem with the alerts never pauses them: Waypoint logs it once and tries again later.

**The trade-off.** AeroDataBox’s alerts are not signed, so Waypoint can’t prove an update came from them. What protects the address is that it contains a long random secret that Waypoint made and keeps encrypted: a request without it gets the same “not found” as any page that doesn’t exist, a body is limited to 256 KB, and the secret is never logged. Anyone who learned the address could post a made-up status for a flight, so treat it like a password. A restore onto another machine makes a new one. Waypoint trusts an update that reaches the address.

**What it costs.** Alerts run on AeroDataBox *credits*: one for each flight an alert carries, spent whether or not delivery works, shared by all subscriptions, and paused for all of them at zero. Waypoint buys credits in small batches of 10 from your monthly API units when the balance gets low (each credit costs one unit) and counts them in the same monthly total as the scheduled checks, so the household stays inside the 400. Alerts share your plan’s units this way without asking first: to keep them small, lower the monthly limit. Creating and deleting subscriptions and reading the balance are free. At 90% of the limit Waypoint stops buying credits and alerts run on what is left; at zero credits the scheduled checks carry on alone. A flight can send many updates between its departure morning and its baggage claim, so on the free plan watch the counter in Settings.

**If you had an API.Market key.** Alerts used to need a second key, from [API.Market](https://api.market). They use the AeroDataBox key now. The first time it starts, Waypoint cancels the subscriptions the API.Market key still had, deletes that key and gives itself a new secret address; it never contacts API.Market again, unless a restored backup brings the key back. If the log says that some couldn’t be cancelled, delete them in your API.Market account. You can end that plan, and remove `AERODATABOX_API_MARKET_KEY` from your environment.

## Delays at US airports

While live status is on, a flight’s live status view also says what the US aviation authority, the FAA, reports about the flight’s US airports, in a small card under the main one:

- “Ground stop for flights to ATL until 12:30 pm EST: thunderstorms”: flights to that airport may not leave for now.
- “Flights to SAN are held about 37 minutes, up to 1 hour 11 minutes: airport volume”: a ground delay, which holds flights at the airport they leave from.
- “Departures from MIA are running 46 minutes to 1 hour late, and it’s getting worse: thunderstorms”, or the same for arrivals.

Under them it says when the FAA’s list is from, and that **your flight may not be affected**: the list is about an airport, not about your flight, and Waypoint never says it is why a flight is late. The card shows only when there is something to say: for the departure airport its departure delays, for the arrival airport its arrival delays, and for both their ground stops and ground delays. There is no notification.

- **When:** from 6 hours before the flight is expected to leave until it lands. If no landed status ever arrives, it stops 6 hours after the flight should have landed.
- **Where:** airports in the US and its territories. The FAA’s list has no others.
- **What is asked:** your server reads the FAA’s [public list of every delayed airport](https://nasstatus.faa.gov/) (`nasstatus.faa.gov`) at most once every 10 minutes, and only while somebody’s flight is in that window. It is the same request every time, for the whole list, with no key: it says nothing about you, your flight or its airports. The FAA sees your server’s address, and can tell that somebody there has a flight to or from the US about then. Opening the page never causes a request.
- **What is kept:** the last list, in memory only, until it is 30 minutes old. After that nothing is shown. When a request fails, the list Waypoint has keeps showing with its time until then, and Waypoint tries again 10 minutes later.

It costs no calls from the [budget](#the-call-budget) and needs no setup. It goes off with live status.

## When your phone says it has landed

The airlines’ status can run late. In the [iPhone app](/Waypoint/start/ios/#flights-that-have-landed), a phone that is at a flight’s arrival airport tells your server so, and the flight then reads **Landed · seen by a phone on this trip** on the flight page, Upcoming, the trip page, the lounges and the trip’s progress, in place of the countdown. The estimated landing time stops showing, and no landing time is made up.

- **Who can send it:** only a traveller on that flight. For a member of the trip who isn’t on the flight, the server answers 409 and stores nothing, and the phone watches only the flights its signed-in person travels on. A phone signed out by the server (a 401 or 403 on the request) deletes its saved trips and everything it holds, the same as any other request does.
- **When it is accepted:** for a flight that is not cancelled, from its expected departure plus half its scheduled flight time until 6 hours after its booked arrival. Outside that, or for a cancelled flight, the server answers 409 and stores nothing; for a trip you can’t see it answers 404. Telling it twice changes nothing. Assistants can’t send it.
- **What it replaces, and what replaces it:** it stands in only until a real landed, cancelled or diverted status arrives, which then wins. The normal landed notification still comes once, from the real status; the phone’s signal sends none of its own.
- **One check:** the signal triggers one immediate status check of the flight, counted in the same monthly budget and held back by the same pauses and reduced mode as any other.
- **What is stored:** the booking’s id, the flight’s number and date it was heard for, and the time the server heard, and nothing about the phone or its owner. It applies to that booking only, not to another leg or another trip’s booking of the same flight, and it stops applying if the booking’s flight number or date is changed. It goes with the flight’s other check records, seven days after the flight, and is not part of a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine).

## What a request carries

One request asks for one flight with your key in a header: AeroDataBox by its number and local departure date, AeroAPI (`aeroapi.flightaware.com`) by its number and a window of 12 hours either side of its booked departure. For [alerts](#flight-alerts), AeroDataBox also gets the flight’s number with the secret address to post updates to, and requests for credits, all through RapidAPI. It carries nothing else: no traveller’s name, confirmation code, loyalty number or other segment. RapidAPI and AeroDataBox, or FlightAware, see that your key asked about that flight. The request for the FAA’s [airport delays](#delays-at-us-airports) carries no flight and no key.

## The call budget

A plan allows few calls a month, so Waypoint spends them carefully. The two services are counted separately, each for its own month and with its own limit and its own pauses; the rest of this section applies to each. When AeroAPI fails or has no such flight and AeroDataBox is asked next, both calls are counted. Each service’s 90% rule is its own: a service near its limit is asked only for the one-hour check, and is not asked as the fallback for any other check, while the other service answers the rest:

- **One call answers for everyone on a flight.** Answers are held by flight number and date, so a family of four, or two bookings of the same flight, cost one call.
- **Scheduled checks**, about 7 days, 24 hours, 3 hours, 1 hour and 20 minutes before the booked departure, then at the booked departure time and at the arrival time. The 7-day check shows the scheduled terminal (and the gate, if the airline has one) a week ahead; it is made once, never sends a push, and a flight booked less than 7 days out gets it at the next check instead. An on-time flight costs seven calls, so about 57 flights a month on 400 calls. Nothing else is fetched for a flight more than 24 hours away, or once it has landed, been cancelled or been diverted.
- **A late flight keeps being checked.** When an answer says the flight will leave later, Waypoint also checks 1 hour and 20 minutes before the new time, and at the new arrival time instead of the booked one. Once a flight should have left (or landed) and the last answer doesn’t say it has, it is checked every 15 minutes for two hours, then every hour, until it does or until 6 hours after its arrival. A delay announced after the last check before departure is picked up at the booked departure time. A typical delayed flight costs 8 or 9 calls; one the service never reports as departed or landed costs at most about 20 (a one-hour flight) to 35 (a twelve-hour flight).
- **What the web app shows updates itself.** While a flight is within a day of departure, in the air or up to 6 hours after landing, an open trip page or Upcoming re-reads the status Waypoint holds every minute, and again when you come back to the app or the window. This reads only what Waypoint already has: the browser never asks the status service, and it costs no calls.
- **Outages cost nothing extra.** The 15-minute and hourly checks follow a good answer. Once a call fails, or when none is held (the service doesn’t know the flight, or Waypoint restarted), only the scheduled checks are made (with a known delay, the ones before the new time too) until one of them gets an answer, and the card keeps showing the last answer meanwhile. After downtime Waypoint makes up only the latest check it missed, and a failed call still uses up its check, so an outage never causes repeated retries.
- **Refresh** (a small refresh icon at the top right of the card) on the flight’s card on Upcoming (before the day it leaves, and after it lands, when Upcoming shows the full booking card), and on the flight’s [live status view](/Waypoint/start/trips/) (opened from its card on the trip page), fetches now (the flight card on a trip page shows what Waypoint holds and has no Refresh, and shows a quiet “Live updates paused” line while fetching is paused), unless the answer it holds is under 15 minutes old or the flight’s final status is already kept. A Refresh that fetches counts against the budget.
- **A monthly counter** (reset on the 1st, in Waypoint’s time zone `TZ`) shows in **Settings** as “Flight status: N of 400 calls used this month” (with both services set up, each one’s count: “AeroDataBox 12 of 400, FlightAware 5 of 100 calls used this month”, and each one’s also under its section in Settings). At 90% of the limit, every check stops except the one-hour check (no late-flight checks either), and Refresh still works. At 100%, nothing is fetched and the card says “Live status paused until <date> (monthly limit)” on Upcoming’s flight line and “Live updates paused until <date> (monthly limit)” on a trip page and on Upcoming’s flight card.
- **A 429 from RapidAPI or FlightAware** (too many requests), or a key it refuses, pauses fetching from that service for an hour, and the card says so (“… paused until <time> (rate limit)” or “… (the status service didn’t accept the key)” on a trip page) once no service is left to ask. Restarting with a changed key [on the server](#where-the-keys-go) ends a refused-key pause at once.

## What is stored

- **Final statuses only.** A flight’s final status (landed, cancelled or diverted) is written to the database and kept for good, and the flight is never asked about again. It is stored by flight number and date, with the times, gates and terminals the airline gave, and holds no personal data. It isn’t tied to a booking, so it stays after the booking is removed.
- **Anything that can still change** (scheduled, delayed, departed, or unknown to the service) is never kept as a final status. It is held in memory, with the time it was fetched (“as of 6:40 PM”), until the next answer replaces it or 6 hours after the flight’s arrival, so the card can show “Delayed 50 min”. The latest answer’s public flight facts (times, terminals, gates, state, aircraft) are also saved with the flight’s other check records, so after a restart the card keeps showing it, including the terminal a week ahead, until the next check; they are cleared 7 days after the flight.
- **A baggage claim and the last status told.** A landed flight’s final status is updated when a claim is assigned afterwards. For each flight it has watched, Waypoint also stores which subscription it made and the last status it announced (by flight number and date, no personal data), so a change isn’t told twice; both go seven days after the flight.
- **Schedule bookkeeping.** For each flight it has asked about, Waypoint stores the time it last asked, by flight number and date and nothing about the answer, until seven days after the flight. Each service’s monthly call count and any pause are stored too, and each service’s limit. Of a [key](#where-the-keys-go), Waypoint stores only a hash; one saved by an earlier version is kept encrypted until you move it.
- **A phone’s arrival signal.** The time the server heard that a phone was at a flight’s arrival airport, for one booking (with its flight number and date), with no sender, until seven days after the flight (see [above](#when-your-phone-says-it-has-landed)).
- **Airport delays** are never written to the database: the FAA’s last list is held in memory, for 30 minutes at most.
- **Aircraft model.** If an answer includes one and the booking has none, it is kept on the flight, to tell window, aisle and middle seats apart and to show beside the flight number. It never replaces an aircraft already there or a booking you have edited, and costs no extra request.

None of this, apart from the alerts’ secret address and a key saved by an earlier version (both encrypted), is part of a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine): it is fetched again.
