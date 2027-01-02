---
title: Privacy policy
description: What the Waypoint iPhone app and a Waypoint server do with your data. The developer collects none of it.
sidebar:
  order: 0
---

This policy covers the Waypoint iPhone app, listed on the App Store as Waypoint Travel Tracking, with its widgets and share extension. It also explains what the Waypoint server software can do with your data. “The developer” is the publisher named on the app’s App Store page.

## In short

- **The developer collects nothing from you.** The app has no analytics, advertising or tracking, and the developer runs no server that receives your data.
- **Your data goes to the Waypoint server you choose.** You, or someone you know, run that server. Whoever runs it decides who can sign in and which outside services it uses.
- **The app never sends your location to anyone.**
- **Nothing is sold,** and nothing is used for advertising.

## What the app sends, and to whom

**Your Waypoint server.** The app connects to the address you type in. It signs you in there, shows your trips and sends what you enter, so the server holds your account and your travel details. Two features send something more:

- **Sharing to Waypoint.** When you share text, a link or a file from another app, Waypoint sends it to your server so a booking can be read from it.
- **Flights that have landed.** When your phone is at the arrival airport of a flight you are on, the app tells your server that you have arrived at that flight’s airport. It sends no location.

**Apple.** If you allow location access, the app sends the address of a parking, rental car or hotel booking to Apple’s address lookup, to find it on the map. It never sends your location with it. If whoever runs your server has turned on Apple Maps, the app also loads Apple’s map code when you open it. Apple then receives your IP address, your server’s address and the area of each map you see. Maps show upcoming and current trips as well as past ones, and your home when it is part of the route. When you look back at a trip, Apple also receives the start and end of each drive, to trace the road. That code is given the places to draw on your maps. It runs inside Waypoint’s page, so it could also read what the page shows, and the page can ask the app whether you are at one of your bookings. What you ask Siri goes through Apple as your Siri settings describe. Apple handles this data under [its own privacy policy](https://www.apple.com/legal/privacy/), which protects it at least as well as this one does.

If you choose in your iPhone’s settings to share analytics with app developers, or you test the app through TestFlight, Apple gives the developer crash reports and usage figures. TestFlight also passes on any feedback you send. They are used only to fix and improve the app.

The app shares your data with no one else.

## What stays on your phone

- **Your sign-in,** in the iPhone’s Keychain.
- **Saved trips,** so they open without a connection: trips under way or starting within a week, and your next one. They include times, places, travellers’ names, confirmation codes, booking emails without their pictures, and parking QR codes. They never include loyalty or Known Traveler numbers. Your widgets, the flight on your Lock Screen and Siri answers are made from this copy, and Siri is given the names and destinations of the saved trips so you can ask for one.
- **The flight on your Lock Screen** (a Live Activity), from 3 hours before it leaves. It shows the route, flight number and times, and, when your server has them, the live times and status, terminal, gate and baggage claim. Those come from your own server, are kept only in the Live Activity, and go when it does. Anyone who can see your iPhone can read it, locked or not. It never shows a confirmation code, seat, loyalty number or traveller’s name.
- **Places to watch for,** if you allow location access: where your booked parking, rental pickups, hotels and airports are, and when you were last alerted about each. The app compares your location with them on the phone and keeps no track of where you have been. It does keep a list of the flights it has told your server you landed on, until that trip is no longer saved on the phone or you sign out.
- **Things you shared** that haven’t reached your server yet.

Other apps can’t read these files. The saved trips and places can be part of your iCloud or computer backups.

## How long the phone keeps it

- Signing out deletes your sign-in, the saved trips, the places and anything not yet sent. Signing out in **Settings** needs a connection, and says so if there isn’t one. If you choose **Use another Waypoint** while your server can’t be reached, the app keeps what it needs to end that sign-in, and tries again each time you open it.
- Each saved trip is deleted 3 days after it ends, the next time the app reads it.
- Something you shared that can’t be sent is deleted after 7 days, the next time you open the app.
- Turning off **Save my upcoming trips**, in **Settings → Offline & notifications**, deletes the saved trips and places at once.
- Turning off **Flight on the Lock Screen**, in **Settings → Offline & notifications**, takes the flight off your Lock Screen at once and shows no more.

To stop location or notifications, open the iPhone’s **Settings → Waypoint**. The rest of the app works without them.

## What your Waypoint server holds

The server keeps your account, trips and bookings, and any loyalty and Known Traveler numbers you add. If you connect a Gmail mailbox, the server reads it with read-only access to find bookings, and keeps an email only while a booking or a review needs it. [Email scanning](/Waypoint/privacy/email-scanning/) has the details. Everyone who can sign in to your server can see the loyalty and Known Traveler numbers. A trip is shown only to the people on it, whoever booked it, and whoever received its confirmation.

The server contacts other services only for features that you or whoever runs it turn on:

| Feature | Who receives what |
| --- | --- |
| Signing in | The sign-in service that whoever runs Waypoint chose, such as Google: that you are signing in to Waypoint |
| Gmail | Google, to read the mailbox you connected. When an email is kept, the server also downloads its pictures once from the sender’s site |
| Live flight status | FlightAware and AeroDataBox (through RapidAPI): the flight number and its date or time |
| Airport delays, part of live flight status | The US aviation authority (the FAA): a request for its public list of delays at all US airports, which says nothing about you or your flight |
| Maps | Apple: the start and end of drives on past trips |
| Notifications | Your browser’s push service (Apple’s, Google’s, Microsoft’s or Mozilla’s), or the ntfy server you choose: the alert |
| Photos | The Immich photo library you connect |
| AI | An Ollama server that whoever runs Waypoint provides: the text of booking emails, trip names and places, and sometimes pictures that may be a parking QR code |
| Airport lounges | A search server that whoever runs Waypoint provides: an airport’s code. The server also opens public web pages that the search finds |
| AI assistants | An assistant you connect yourself: the trips you can see, and email text only if you allow that too |

Each of these services handles the data under its own privacy policy. None of it passes through the developer.

## Seeing, correcting or deleting your data

You can see and correct your trips in the app. The developer holds no copy of your data, so can’t look it up or delete it for you.

**Deleting your account.** Choose **Settings → Account → Delete account**, in the app or a browser. Your server then deletes:

- your profile, loyalty and Known Traveler numbers, reminders, calendar feed and every sign-in
- your connected mailboxes, with the emails kept from them, and your photo library connection (the photos stay in your library)
- trips that no other member would see without you

It keeps trips that another member would still see, with you and any flight or other personal booking that was only yours taken off. On a trip you can’t see yourself, only your name and seat are removed. It also keeps emails about shared bookings that came to another member’s mailbox. Trip names and notes that other people typed stay as they are. If you are the only member, all trips and household data are deleted.

The copy on the phone or browser you use is deleted at the same time. Copies on your other devices go the next time Waypoint opens on them with a connection. Backups made earlier still hold your data: ask whoever runs your server how long they are kept. Your account with the sign-in service is separate, and isn’t deleted.

**Disconnecting Gmail.** You can disconnect a mailbox in **Settings → Mail & review**, which deletes the emails kept from it. You can also withdraw access in your Google account.

## Changes

Changes to this policy are posted on this page. Every earlier version is in the [page’s history](https://github.com/AnthonyPluth/Waypoint/commits/main/docs/src/content/docs/privacy/policy.md).

## Contact

For questions about this policy or your privacy, write to [anthony.pluth@icloud.com](mailto:anthony.pluth@icloud.com).
