---
title: Reminders and calendar
description: Notifications before a flight, on the day and when booking emails need review, and a private calendar feed of your trips.
sidebar:
  order: 6
---

**Settings → Offline & notifications → Reminders and calendar** is yours alone: each member chooses their own reminders, devices and calendar feed.

## Reminders

Waypoint sends five kinds of notification, and each person chooses which they get (all are on until you choose):

- **Check-in opens**, 24 hours before a flight leaves. It names the flight, the airports and the departure time at the airport. A flight moved to another time gets a new reminder.
- **Flight times changed**, when a mail scan finds a newer email that moved a flight leaving within the next 24 hours ([how](/Waypoint/start/gmail/#merging-into-your-trips)). It names the flight, the airports and the new departure time, and follows the **Check-in opens** choice. It carries nothing of the email.
- **Day-of summary**, from 7:00 on Waypoint’s clock (`TZ`) on any day something starts: your flights, hotel check-ins, car pickups, trains, cruises and parking entries, each with its own local time.
- **Booking emails to review**, after a mail scan that finds a booking email you need to settle in [Review](/Waypoint/start/review/): a booking Waypoint couldn’t finish (**Some details missing**), a match to confirm or a suggestion from the [AI](/Waypoint/start/ai/) to check. An email Waypoint couldn’t read at all, or that the AI read and found no booking in, only might be a booking, so it doesn’t send one. It says only how many (“2 booking emails need your review”) and opens Review. It is one notification per person per scan, goes to the people who can see those items, and an email is never announced twice. If sending it fails (the push service or the phone couldn’t be reached), the email stays unannounced and is counted in the next scan’s notification.

- **Lounge alerts**, in the iPhone app only: when the flight you arrive on lands where you connect, a push lists the lounges at that airport (see [the iPhone app](/Waypoint/start/ios/#lounge-alerts-and-parking-on-the-way)). On by default; turn it off here and the app stops getting lounge lists too.

Reminders cover only the trips you can see, the ones you’re on and the ones you booked. They never carry a loyalty or Known Traveler number or a confirmation code, and the one about Review carries no subject, sender or text, only a count.

To get them on a phone or computer, open Settings there and choose **Register this device**; your browser asks for permission. On an iPhone or iPad, add Waypoint to the Home Screen first (iOS 16.4 or later). **Remove device** unregisters it. A person can have up to 10 devices.

[Flight alerts](/Waypoint/start/flight-status/#flight-alerts) (a gate, a delay, a baggage claim) come to the same devices when check-in or day-of reminders are on.

Notifications go through your browser’s own push service (Google’s, Apple’s or Mozilla’s), which sees that a notification was sent to that browser, with its text encrypted so only your browser can read it.

## On the iPhone app

The iPhone app gets the same three reminders as a push from Apple, if the person who runs this Waypoint sets the four `WAYPOINT_APNS_` values (see [Configuration](/Waypoint/reference/configuration/)). It is off until then, and the app is told there is nothing to turn on. Apple only accepts pushes signed with the key of the app’s publisher, so a Waypoint run by someone else can’t push to the app.

Waypoint sends Apple the phone’s token and a fixed “Open Waypoint to see an update.” with the reminder’s tag, a short label such as `check-in-12` (a booking’s number), `day-of-2026-11-20` (the date), `flight-12` (a [flight alert](/Waypoint/start/flight-status/#flight-alerts) for a booking) or `review`. The text of the reminder never leaves this server: the app opens, asks this Waypoint what is due and shows it. Apple can’t read your trips, but the tag and the time of each push show that a member has a flight within a day, or something starting today, and the number of that booking.

The exception is the lounge alert for a landing: its push carries its own words, the airport’s code, the flight’s number and a few lounge names with their terminals, and the booking’s and trip’s numbers the app opens on a tap, because the phone never tells the server where it is and so can’t ask. Apple sees exactly this: the title “Lounges at” and the airport’s code, the flight’s number with up to three lounge names and their terminals, and those two numbers; the push expires when the connecting flight leaves (a day at most), so Apple discards it undelivered once the flight has gone. It never carries a confirmation code, a traveller’s name or a loyalty number. The owner decided in [#980](https://github.com/AnthonyPluth/Waypoint/pull/980) that this data may go to Apple (2026-12-05).

An iPhone ends when its owner can no longer sign in, and none of it is in a backup. Waypoint forgets a phone when Apple says its token is no longer valid.

## Calendar feed

**Make my calendar address** gives you a private address that your calendar app (Apple Calendar, Google Calendar, Outlook, …) can subscribe to. It holds the trips you can see, with each flight, stay, car, train, cruise and parking booking as an event. A flight booked on two reservations is one event, listing both confirmation codes. A cancelled booking isn’t in the feed, so a calendar app drops its event when it next polls. Calendar apps poll the address on their own schedule, often every few hours.

- Each event’s start and end carry the time zone of their own place, so a flight that leaves Auckland at 22:15 and lands in Los Angeles at 15:10 the same day shows exactly that, wherever your calendar is.
- The address is shown once. It holds a random key and Waypoint keeps only a hash of it, so it can’t show it again. Make a **new address** if you lose it; the old one stops working at once.
- Anyone who has the address can see your trips, so treat it like a password. **Turn off** ends it.
- With sign-in on, the address needs `WAYPOINT_PUBLIC_URL` set (see [Configuration](/Waypoint/reference/configuration/)), since that is what your calendar app fetches.

## When someone loses access

Devices and the feed end when their owner can no longer sign in, as browser sessions and [Gmail connections](/Waypoint/start/gmail/) do. Taken off `OIDC_ALLOWED_EMAILS`, they end within the hour or when anyone next opens Settings, and the feed stops the moment it is fetched. With `OIDC_ALLOWED_GROUPS`, which Waypoint can only check at sign-in, they end `WAYPOINT_SESSION_DAYS` after the person last signed in.

## In a backup

Your choice of reminders is part of a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine). Devices and calendar feeds aren’t: after a restore, turn notifications on again and make a new calendar address.
