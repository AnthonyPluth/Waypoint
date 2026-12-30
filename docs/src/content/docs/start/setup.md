---
title: Set up Waypoint, start to finish
description: "Every piece Waypoint can use, which ones you need, what each costs, the order to set them up in, which address goes where, and how to tell each one works."
sidebar:
  order: 0
tableOfContents:
  maxHeadingLevel: 2
---

Waypoint is one app on your own server. Everything around it (sign-in, Gmail, flight status, photos, maps, AI) is a separate piece that you connect with your own account and your own keys. None ship with Waypoint, and almost none are required.

This page takes you through them in the order they depend on each other. Each stage says why you’d want it, what to have ready, the steps, how to check it worked and what usually goes wrong. The pages it links to have the detail.

You should be comfortable with Docker and a terminal. You don’t need to know anything about Waypoint.

## What you’ll end up with

Waypoint on your server at an address of your own, where each person in your household signs in and sees their trips. Around that, whichever of these you want: bookings read from Gmail, live flight status, alerts on your phone, your trips in your calendar, photos from Immich, maps, airport lounges, the iPhone app, and an assistant that can answer questions about your travel.

### How far to go

| Stop after | You have |
|---|---|
| [Stage 2](#2-start-the-server) | Waypoint on one computer, no accounts, bookings added by hand. A good way to look at it. |
| [Stage 5](#5-add-people-home-and-a-first-trip) | A household app: your own address, HTTPS, sign-in, everyone’s trips. |
| [Stage 6](#6-connect-gmail) | The same, with bookings that arrive by themselves. **This is the smallest setup most households want.** |

Stages 7 to 16 each add one thing. Do them on any day, in any order (lounges need the AI first), or never. Set up [backups](#17-back-up-and-test-it) as soon as you have data you’d miss.

## Every piece at a glance

Only the server is required. Sign-in is too, as soon as anyone but you can open the address. Prices are at the time of writing; follow the link in each stage for today’s.

| Piece | What it gives you | What it takes |
|---|---|---|
| [Server](#2-start-the-server) | Waypoint and its Postgres, in Docker. **Required** | A computer that stays on. No account |
| [HTTPS address](#3-give-it-an-https-address) | Waypoint on your phone and away from home | A domain name, or a Tailscale account. Needs the server |
| [Sign-in](#4-turn-on-sign-in) | Each person sees their own trips, and strangers stay out | An OpenID Connect provider you run, or Google accounts. Needs the address |
| [Gmail](#6-connect-gmail) | Bookings read from email | A Google Cloud project, free. Needs the HTTPS address |
| [iPhone app](#7-put-it-on-an-iphone) | Arrival codes, Siri, the share sheet | A Mac to build it; for TestFlight, the Apple Developer Program at US$99 a year. Needs the address |
| [Browser alerts](#8-turn-on-alerts) | Check-in and day-of reminders | No account. Needs the HTTPS address |
| [ntfy](#8-turn-on-alerts) | The same alerts through an app on any phone | No account on ntfy.sh, or your own server. Needs nothing else |
| [Calendar feed](#9-put-trips-in-your-calendar) | Trips in the calendar you already use | No account. Needs the address |
| [FlightAware](#10-turn-on-live-flight-status) | Status, gates and baggage claims from two days out | An AeroAPI account: US$5 of use a month free, then paid per request. Needs nothing else |
| [AeroDataBox](#10-turn-on-live-flight-status) | Status further ahead, and alerts when a gate changes | A RapidAPI account: 400 units a month free. Alerts need a public HTTPS address on your own domain |
| [Immich](#11-add-photos-from-immich) | Your photos on past trips | Free software you run. Needs sign-in |
| [Apple maps](#12-add-apples-maps) | Route replays, and maps on trips and Stats | The Apple Developer Program at US$99 a year. Needs the address |
| [Ollama](#13-add-a-local-ai-with-ollama) | Fills gaps in booking emails | Free software you run, on a computer that can manage it. Needs Gmail |
| [SearXNG](#14-add-airport-lounges) | Airport lounges | Free software you run. Needs Ollama |
| [Assistants](#15-connect-an-assistant) | Claude and others can read your trips | The assistant’s own account. Needs the address |
| [Infisical](#16-keep-secrets-in-infisical) | Secrets kept outside `.env` | Your own Infisical. Needs the server |

### What has to reach Waypoint

This decides whether Waypoint needs to be on the internet at all.

- **Your own devices are enough** for the web app, sign-in, Gmail, the iPhone app, browser alerts, ntfy, photos and maps. At home or over a VPN is fine. That includes Gmail: Google sends *your browser* back to Waypoint and never connects to your server.
- **The internet has to reach it** for three things: AeroDataBox’s flight alerts, Claude on the web and in its apps, and a calendar that fetches the feed from its own servers, such as Google Calendar.

## 1. Pick the address

**Why.** The address goes into almost every later step: sign-in, Gmail, the iPhone app, the calendar and assistants. If it changes, you do those again. Choose it now, even if you start on one computer.

| Address | What works |
|---|---|
| `https://waypoint.example.com`, a name on your own domain, open to the internet | Everything |
| The same name, reachable only at home or over a VPN | Everything but the three things [above](#what-has-to-reach-waypoint) |
| `https://server.your-tailnet.ts.net`, from Tailscale | The same as the row above. Tailscale Funnel opens it to the internet, but flight alerts stay off: Waypoint counts every `.ts.net` name as private |
| `http://nas.local:8765` or `http://192.168.1.20:8765` | Waypoint itself. No Gmail (Google refuses these addresses), no browser alerts, no trips saved offline in a browser |
| `http://localhost:8765` | Everything that works on that one computer, Gmail included |

**The steps**

1. Choose the name, and write it down with `https://` in front and nothing after it: `https://waypoint.example.com`.
2. If it’s on your own domain, add its DNS record, pointing at your server (or, for a home-only name, at the server’s private address).

The rest of this page uses `https://waypoint.example.com`. Put yours wherever you see it.

## 2. Start the server

**Why.** This is Waypoint. After this stage it runs with no other account.

**Have ready.** A machine that stays on, Intel/AMD or ARM, with Git, Docker and the Compose plugin.

**The steps**

1. Get the Compose file and make your settings file:

   ```bash
   git clone https://github.com/AnthonyPluth/Waypoint.git
   cd Waypoint
   cp .env.example .env
   chmod 600 .env
   ```

2. On Linux, make the data folder and give it to user 1000, which the container runs as. If the folder is missing, [Docker creates it](https://docs.docker.com/engine/storage/bind-mounts/), usually owned by root, and Waypoint can’t write in it:

   ```bash
   mkdir -p data && sudo chown 1000:1000 data
   ```

3. Make the two secrets:

   ```bash
   openssl rand -hex 24       # the database password
   openssl rand -base64 32    # the secret key
   ```

4. Put them in `.env`, with your time zone. Waypoint’s “today” and the hour of the morning reminder follow it:

   ```ini
   POSTGRES_PASSWORD=the first one
   WAYPOINT_SECRET_KEY=the second one
   TZ=America/Denver
   ```

5. **Save a copy of `WAYPOINT_SECRET_KEY` in your password manager now.** It encrypts the mailbox access, travel numbers and keys that Waypoint stores, and a backup is only fully useful with it.
6. Start it and watch the log:

   ```bash
   docker compose up -d
   docker compose logs -f waypoint
   ```

**Check it worked**

- The log says `Waypoint is running at port 8765 on all network addresses`.
- `curl http://localhost:8765/healthz` answers `ok`.
- `http://localhost:8765`, opened on the server itself, shows **Upcoming** with **No trips yet**. If the server has no screen, run `ssh -L 8765:localhost:8765 you@your-server` on your computer and open the same address there.

**If it doesn’t**

- `Set POSTGRES_PASSWORD in .env`: Compose found no password. Check that `.env` is beside `docker-compose.yml`.
- `password authentication failed for user "waypoint"`: you changed the password after the first start, and Postgres keeps the one it was created with. Put the old one back. If there is nothing in it yet, `docker compose down -v` deletes the database so that the next start uses the new password.
- **After any change to `.env`, run `docker compose up -d`.** `docker compose restart` keeps the old values.

**What leaves your server:** nothing.

:::caution[Keep it on this machine until Stage 4]
Without sign-in, anyone who can open Waypoint sees and can change everything. The Compose file publishes the port on `127.0.0.1` only. Leave it that way.
:::

More: [Install with Docker](/Waypoint/start/docker/).

## 3. Give it an HTTPS address

**Why.** Gmail, browser alerts and trips saved offline in a browser need `https://`, and it keeps what you send private on the way.

**Have ready.** The address from Stage 1. If the internet will be able to reach it, do Stage 4 first or at the same time, and start the proxy last. Otherwise Waypoint is open to everyone in between.

**The steps**

1. Put a proxy that handles HTTPS in front of port 8765. With [Caddy](https://caddyserver.com/docs/) on the same machine, this is the whole configuration, and Caddy gets the certificate itself when the internet can reach it:

   ```
   waypoint.example.com {
       reverse_proxy 127.0.0.1:8765
   }
   ```

   With [Tailscale](https://tailscale.com/kb/1242/tailscale-serve) there is no proxy to run: `tailscale serve --bg 8765` serves Waypoint at your machine’s `https://….ts.net` name, to your own devices.

2. Set the address in `.env`, then run `docker compose up -d`:

   ```ini
   WAYPOINT_PUBLIC_URL=https://waypoint.example.com
   ```

**Check it worked.** On another device, `https://waypoint.example.com/healthz` answers `ok` with no certificate warning.

**If it doesn’t**

- **“Waypoint doesn’t recognise this address”:** the name in the browser isn’t the one in `WAYPOINT_PUBLIC_URL`. Fix it, or add the second name to `WAYPOINT_ALLOWED_HOSTS`.
- **502 or “bad gateway” from the proxy:** it can’t reach port 8765. If the proxy is itself a container, `127.0.0.1` there means the proxy, not the server: put both on one Docker network and use `waypoint:8765`.

**What leaves your server:** nothing new. Your proxy may ask a certificate authority for a certificate, which puts the name in public certificate logs.

More: [Behind a reverse proxy](/Waypoint/start/docker/#behind-a-reverse-proxy), with advice for Cloudflare, and [Putting Waypoint on the internet](/Waypoint/start/docker/#putting-waypoint-on-the-internet).

## 4. Turn on sign-in

**Why.** Sign-in keeps strangers out and gives each person their own trips. Photos need it too. Without it everyone who can open the address is the same user.

**Have ready.** An OpenID Connect provider. If you already run one ([Pocket ID](https://pocket-id.org/docs), [Authentik](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/), Authelia, Keycloak), use that. If you don’t, Google works and there’s nothing to host.

**The steps**

1. At your provider, create a **confidential** web application (one with a client secret) with this redirect address:

   ```
   https://waypoint.example.com/auth/callback
   ```

   - **Pocket ID:** create an OIDC client with that callback URL and choose the groups that may use it. Copy its client ID, client secret and issuer URL. Make sure each person’s email shows as verified.
   - **Authentik:** **Applications → Applications → New Application**, provider type **OAuth2/OpenID Connect**, redirect URI type **Strict**. The issuer is `https://auth.example.com/application/o/<slug>/`. Since version 2025.10 Authentik doesn’t mark emails as verified, so let people in by group instead (next step).
   - **Google:** in the [Google Cloud console](https://console.cloud.google.com/), make a project, set the app up and publish it as the [Gmail page](/Waypoint/start/gmail/#create-the-client) shows (Stage 6 uses the same project). Then create a client of type **Web application** with that redirect address. The issuer is `https://accounts.google.com`. Google sends no groups, so list emails.

2. Fill in `.env` with the client, and with who may come in, by email, by group or both:

   ```ini
   OIDC_ISSUER=https://auth.example.com
   OIDC_CLIENT_ID=waypoint
   OIDC_CLIENT_SECRET=the client secret
   OIDC_ALLOWED_EMAILS=ada@example.com,sam@example.com
   OIDC_ALLOWED_GROUPS=
   ```

   Some providers send groups only when asked. For those, set `OIDC_SCOPES=openid email profile groups` as well.

3. Run `docker compose up -d`.

**Check it worked**

- The log’s start-up line is followed by `sign-in via` and your issuer.
- Opening Waypoint sends you to your provider and back, and **Settings → Account** says **Signed in as** with your email.
- In a private window, an account that isn’t on your list gets a page titled **Not authorized**.

**If it doesn’t**

- **The container stops.** The log says `Sign-in (OIDC) isn't set up correctly:` and lists what to fix.
- **The provider complains about the redirect.** The address registered there must match exactly, with `https://` and no slash at the end.
- **“The provider hasn’t said … is verified”.** Your provider doesn’t vouch for the email. Mark it verified there, or use `OIDC_ALLOWED_GROUPS`. Set `OIDC_TRUST_UNVERIFIED_EMAIL=1` only if nobody can change their own email at that provider.
- **“Can’t reach sign-in”.** Waypoint itself also contacts the issuer. Check that its address works from inside the container, not only from your browser.

**What leaves your server:** your provider learns who signs in to Waypoint, and when.

More: [Optional sign-in](/Waypoint/start/docker/#optional-sign-in).

## 5. Add people, Home and a first trip

**Why.** Waypoint matches the names on bookings to people, so it needs your people first.

**The steps**

1. Ask each adult to sign in once. They then appear on **People** as members. You can’t add a member any other way.
2. On **People**, choose **Add a guest** for anyone who won’t sign in, such as a child.
3. Edit each person and fill in their **legal name**, the way it’s printed on tickets. Add [loyalty and Known Traveler numbers](/Waypoint/start/loyalty/) if you like.
4. In **Settings → Travel preferences**, set **Home** (a city, never a street address) and miles or kilometres.
5. On **Upcoming**, choose **Add a booking** and add one real one, with its travellers.

If you used Waypoint before turning on sign-in, the trips from then belong to the guests on them. Choose **This is me** beside your own name on **People** and yours come to you ([how](/Waypoint/start/people/#if-you-were-already-a-guest)). A Gmail connected back then belongs to nobody who signs in, so Waypoint disconnects it. Connect it again in the next stage.

**Check it worked.** The booking is on **Upcoming** for everyone travelling on it. A member who has nothing to do with the trip doesn’t see it.

**If it doesn’t.** Someone can’t see a trip: they aren’t on it. Open the trip and add them to its people. See [Who sees a trip](/Waypoint/start/trips/#who-sees-a-trip).

**What leaves your server:** nothing. Airports and cities come from lists inside Waypoint.

Coming from Flighty or a similar app? [Import your past flights](/Waypoint/start/import/).

## 6. Connect Gmail

**Why.** Waypoint finds the booking emails in each connected Gmail and adds the trips. It asks for read-only access.

**Have ready.** Your HTTPS address (or `http://localhost:8765`) and a Google account. The Gmail API [costs nothing](https://developers.google.com/workspace/guides/quota-pricing) at this scale and needs no billing account. One person does the Google part once; everyone then connects their own mailbox.

**The steps**

1. Follow [Create the client](/Waypoint/start/gmail/#create-the-client). In short: make a project, enable the **Gmail API**, set the app up as **External**, add the `gmail.readonly` scope, **publish** it, and create a **Web application** client with this redirect address:

   ```
   https://waypoint.example.com/api/mailboxes/callback
   ```

   It isn’t the same as the sign-in address in Stage 4, even if you sign in with Google.

2. Put the client in `.env` and run `docker compose up -d`:

   ```ini
   GOOGLE_CLIENT_ID=1234567890-example.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=GOCSPX-example
   ```

3. Each member opens **Settings → Mail & review → Gmail**, chooses **Connect Gmail** and agrees. Google warns that it hasn’t verified the app. The app is yours, so continue. If Google shows a box for reading email, it has to be ticked.
4. Choose **Scan now**. Otherwise the first scan comes by itself within about four hours.

**Check it worked.** Settings says “Gmail connected.”, the mailbox shows **Connected**, and after a scan it says **Last scanned** with counts. The first scan looks back 18 months, so a big mailbox takes a while. Trips appear on **Upcoming** and **Trips**; what Waypoint couldn’t finish waits in **Review**.

**If it doesn’t**

- **“Gmail isn’t set up”:** one of the two variables is missing, or you ran `restart` and not `up -d`.
- **Google says `redirect_uri_mismatch`:** the address at Google isn’t exactly the one above. Google can take from five minutes to a few hours to notice a change.
- **Google refuses to save the address:** it takes only `https://` names on real domains, and `http://localhost`. An IP address or a `.local` name won’t do.
- **Reconnect** comes back every week: the Google app is still in **Testing**. Publish it.
- **A Google Workspace address can’t connect:** its administrator may block apps they haven’t approved.

Google also offers a one-step [Personal](https://support.google.com/cloud/answer/15544987) setup. It lets in only the account that made it and can’t be changed to External later, so it doesn’t suit a household.

**What leaves your server:** requests to Google for your own mail. Email is read in memory on your server ([what is read and kept](/Waypoint/privacy/email-scanning/)).

## 7. Put it on an iPhone

**Why.** You have two ways, and the first takes a minute.

**The web app on the Home Screen.** Open your address in Safari, sign in, then **Share → Add to Home Screen**. It gets [browser alerts](#8-turn-on-alerts) and [saved trips](/Waypoint/start/offline/), and works on Android too. For most people this is enough.

**The iPhone app** adds arrival codes near a parking lot or hotel, Siri answers and a place in the share sheet. It isn’t in the App Store. Today you build it yourself from this repository:

1. On a Mac with Xcode 27 or later, Node 22 or later and [XcodeGen](https://github.com/yonaskolb/XcodeGen), follow [Build](https://github.com/AnthonyPluth/Waypoint/blob/main/ios/README.md#build) with your own bundle identifier and Apple team.
2. To give it to the household through TestFlight, you need the [Apple Developer Program](https://developer.apple.com/support/enrollment/) (US$99 a year at the time of writing) and [this one-time setup](https://github.com/AnthonyPluth/Waypoint/blob/main/ios/README.md#testflight) in your own fork of the repository.
3. Open the app, enter `https://waypoint.example.com` under **Your Waypoint** and choose **Connect**. Sign in, then **Allow**.

There is no redirect address to register for the app. It uses your sign-in from Stage 4 as it is, so `WAYPOINT_PUBLIC_URL` has to be set, and the address you type has to be that one. A plain `http://` address works only for an IP address, a `.local` name or a one-word name such as `http://nas:8765`.

**Check it worked.** The app shows the same Upcoming as the browser.

**If it doesn’t**

- **“This Waypoint can’t sign in apps yet”:** set `WAYPOINT_PUBLIC_URL`.
- **“…it doesn’t look like Waypoint”:** you typed another name for the same server, or a sign-in page at your proxy answered first.

**What leaves your phone:** a booking’s address goes to Apple’s geocoder, only while you allow location ([details](/Waypoint/start/ios/#finding-the-places-of-your-bookings)).

:::note
The iPhone app doesn’t receive reminders or flight alerts as pushes today. On that phone, use ntfy or the Home Screen web app for them.
:::

## 8. Turn on alerts

**Why.** Check-in opening, what’s on today, a changed gate, booking emails waiting for you. Each member sets up their own, under **Settings → Offline & notifications → Reminders and calendar**. Use either way, or both.

**In a browser.** On each device, open that page and choose **Register this device**. It needs an `https://` address (or localhost). On an iPhone, add Waypoint to the Home Screen first and do it from there (iOS 16.4 or later).

**Check it worked.** A message says **This device is registered for notifications**.

**Through ntfy**, for any phone, and the way to get alerts beside the iPhone app:

1. Install the [ntfy app](https://ntfy.sh/). On the public server you need no account.
2. Choose **Set up** beside **Alerts through ntfy**. Keep `https://ntfy.sh`, or enter your own server.
3. In the ntfy app, subscribe to the **Topic** Waypoint suggests.
4. Choose **Save and send a test**.

**Check it worked.** The test arrives in the ntfy app, titled “Waypoint”.

**If it doesn’t**

- **“Notifications are blocked”:** allow them for this address in the browser’s or phone’s settings, then register again.
- **An iPhone gets alerts from your own ntfy server late or never:** the server needs [one more line](/Waypoint/start/reminders/#an-iphone-and-your-own-server).

**What leaves your server:** browser alerts pass encrypted through the browser maker’s push service. ntfy gets “Open Waypoint to see an update.” and Waypoint’s address, and nothing about the trip unless you turn on **Include trip details**. Anyone who knows the topic can read it ([details](/Waypoint/start/reminders/#who-can-read-it)).

## 9. Put trips in your calendar

**Why.** Every booking you can see, in Apple Calendar, Google Calendar or Outlook, in its local time.

**The steps**

1. In **Settings → Offline & notifications → Reminders and calendar**, choose **Make my calendar address**.
2. Copy it straight away. It’s shown once, and anyone who has it can see your trips.
3. Subscribe to it. On an iPhone or Mac, add a calendar subscription. In Google Calendar, on a computer: **Other calendars → Add other calendars → From URL**.

**Check it worked.** Your next booking is in the calendar. Calendar apps fetch on their own schedule, often every few hours.

**If it doesn’t.** Google Calendar fetches from Google’s servers, so a home-only address never fills in. Apple’s Calendar can subscribe on the device itself, which only needs that device to reach Waypoint. If your proxy asks for a sign-in of its own, let `/feed/` through.

**What leaves your server:** your trips, to the calendar that holds the address.

## 10. Turn on live flight status

**Why.** Delays, gates and baggage claims on a flight’s card. Pick one of two services: AeroDataBox if you want alerts, or FlightAware if you mostly want gates on US domestic flights.

| | FlightAware AeroAPI | AeroDataBox |
|---|---|---|
| Good at | Gates and baggage claims, US domestic flights | Flights more than two days out; alerts the moment something changes |
| Account | [AeroAPI](https://www.flightaware.com/commercial/aeroapi/), **Personal** tier | [RapidAPI](https://rapidapi.com/aedbx-aedbx/api/aerodatabox), **Basic** plan |
| Free, at the time of writing | US$5 of requests a month, then you pay for more; personal use only | [400 units a month](https://aerodatabox.com/pricing), then it stops; a status check [takes two units](https://api.market/blog/aedbx/aerodatabox/aerodatabox-flight-data-api-tutorial) |

:::caution[Read this before you set up both]
Waypoint can use both at once, asking one when the other has no answer. FlightAware’s [Personal licence](https://www.flightaware.com/commercial/aeroapi/AeroAPI_Personal_License_Jul2026_v2.pdf) doesn’t allow its data to be used with, or as a backfill to, another live flight service without FlightAware’s written permission. Ask them first, or use one.
:::

**The steps**

1. Make the account and the key: [FlightAware](/Waypoint/start/flight-status/#set-it-up-with-flightaware), [AeroDataBox](/Waypoint/start/flight-status/#set-it-up-with-aerodatabox).
2. Add the key to `.env`, then run `docker compose up -d`. For AeroDataBox:

   ```ini
   WAYPOINT_AERODATABOX_KEY=your X-RapidAPI-Key
   ```

   For FlightAware:

   ```ini
   WAYPOINT_FLIGHTAWARE_KEY=your AeroAPI key
   ```

3. In **Settings → Account → Flight status**, check the **Monthly limit**. Waypoint starts at 100 requests for FlightAware and 400 for AeroDataBox. **On AeroDataBox’s free plan, set it to 200**, because a check takes two of the 400 units.

For **alerts** (a push when a gate changes or a bag claim is assigned) there’s nothing more to switch on. They need the AeroDataBox key, an `https://` address on your own domain that the internet can reach, and [reminders](#8-turn-on-alerts) set up. A `.ts.net` address doesn’t count.

**Check it worked.** The section says how many requests were used this month and no longer says the service is off. Open a flight that leaves within a day and choose **Refresh**: it shows a status and when it was updated.

**If it doesn’t**

- **“FlightAware didn’t accept the key”** (or AeroDataBox): the key is wrong or the plan isn’t active. Fix it and run `docker compose up -d`.
- **No alerts, but status works:** look in the log for `Flight alerts need WAYPOINT_PUBLIC_URL set to an https:// address reachable from the internet`. If your proxy asks for a sign-in of its own, let `/hooks/flight-status/` through.

**What leaves your server:** a flight’s number and its date or time window, and nothing about you ([details](/Waypoint/start/flight-status/#what-a-request-carries)).

## 11. Add photos from Immich

**Why.** Your own photos on the trips they were taken on, still stored in [Immich](https://immich.app/). It needs sign-in (Stage 4).

**The steps**

1. In Immich, open **Account Settings → API Keys**, choose **New API Key** and tick only `asset.read`, `asset.view`, `asset.download`, `user.read` and `map.read`.
2. In Waypoint, open **Settings → Photos** and choose **Connect** beside **Connect an Immich library**. Enter the address (such as `http://192.168.1.20:2283`, with nothing after the port) and the key.
3. Choose **Test**, then **Save**, then **Sync now** on the library’s card.
4. Open a past trip and choose who sees your photos on it. Nothing shows on a trip until you share it there.

**Check it worked.** Test says **Key works. It belongs to the Immich user** and your name. After the sync the card says **Up to date**, and a past trip offers the photos you took on it.

**If it doesn’t**

- **Can’t reach Immich:** the address must work from inside Waypoint’s container. `localhost` there is the container itself, and `.local` names often don’t resolve. Use the server’s IP address.
- **Key refused:** a permission is missing. Make a new key and use **Change key**.

**What leaves your server:** nothing. Waypoint asks your own Immich, and your browser never talks to Immich ([details](/Waypoint/start/photos/#what-waypoint-reads-and-keeps)).

## 12. Add Apple’s maps

**Why.** Route replays on finished trips, a map of the stops on a trip that isn’t over, a map on past trips without photos and the Stats map. Everything else works without it, and it costs an Apple Developer membership, so skip it unless you have one or want the maps.

**Before you decide,** read [what you are trusting](/Waypoint/start/trips/#apples-map-for-the-route-replay): Apple’s script then runs in Waypoint’s page.

**The steps** (from [Apple’s instructions](https://developer.apple.com/help/account/capabilities/create-a-maps-identifier-and-private-key/), as the Account Holder or an Admin):

1. In **Certificates, Identifiers & Profiles → Identifiers**, choose **+**, then **Maps IDs**. Give it a description and an identifier such as `maps.com.example.waypoint`, and register it.
2. Under **Keys**, choose **+**, name the key, tick **MapKit JS**, choose **Configure** and pick that Maps ID. Continue, **Register** and **Download**. Apple lets you download the `.p8` file once.
3. Note the key’s ten-character ID, and your Team ID from your membership details.
4. Put the file beside `docker-compose.yml` and let the container’s user read it:

   ```bash
   sudo chown 1000:1000 AuthKey_MAPKEY1234.p8 && sudo chmod 0400 AuthKey_MAPKEY1234.p8
   ```

5. Mount it, under `volumes:` of the `waypoint` service in `docker-compose.yml`:

   ```yaml
   - ./AuthKey_MAPKEY1234.p8:/run/secrets/AuthKey_MAPKEY1234.p8:ro
   ```

6. Add the settings to `.env` and run `docker compose up -d`:

   ```ini
   WAYPOINT_MAPKIT_KEY_FILE=/run/secrets/AuthKey_MAPKEY1234.p8
   WAYPOINT_MAPKIT_KEY_ID=MAPKEY1234
   WAYPOINT_MAPKIT_TEAM_ID=TEAMID5678
   ```

**Check it worked.** **Stats** shows a map once you have a finished trip, and that trip’s page has **Replay trip** when it has two or more stops.

**If it doesn’t.** Waypoint shows no map and no error when the key, its ID, the Team ID or `WAYPOINT_PUBLIC_URL` is missing or wrong. Check all four, and that the container can read the file. This prints `-----BEGIN PRIVATE KEY-----`:

```bash
docker compose exec waypoint head -c 27 /run/secrets/AuthKey_MAPKEY1234.p8
```

**What leaves your server:** a lot more than for the other pieces. Apple sees the areas you look at and the start and end of each drive, Home included. It’s all on [that page](/Waypoint/start/trips/#apples-map-for-the-route-replay).

## 13. Add a local AI with Ollama

**Why.** When a booking email leaves a gap that Waypoint couldn’t read, a model on your own network fills it in. An email Waypoint read completely never goes to it.

**Have ready.** A computer that can run a language model, and [Ollama](https://ollama.com/) on it. Running models on your own computer [is free](https://ollama.com/pricing).

**The steps**

1. Install Ollama and pull a model: `ollama pull <model>`. Pick one that fits your computer’s memory, and **not one with `cloud` in its name**: those run on [Ollama’s own servers](https://docs.ollama.com/faq), and your email text would go there.
2. Ollama listens only to its own machine at first. If Waypoint is on another machine or in a container, set `OLLAMA_HOST=0.0.0.0` for Ollama ([how](https://docs.ollama.com/faq)). It has no sign-in, so keep port 11434 off the internet.
3. Add its address and the model to `.env`, then run `docker compose up -d` ([more](/Waypoint/start/ai/#your-ollama-server)):

   ```ini
   WAYPOINT_OLLAMA_URL=http://192.168.1.30:11434
   WAYPOINT_OLLAMA_MODEL=llama3.1
   ```

**Check it worked.** **Settings → Mail & review → AI** says **On** and the model’s name. After the next scan, the mailbox’s last-scan line in **Settings → Mail & review** counts the emails the AI was asked about. It may be none, if nothing needed it.

**If it doesn’t.** When the AI section says **Off**, it names what is missing or wrong. When it says **On** but Waypoint can’t reach Ollama, look at the address: from inside a container, `localhost` isn’t the server. Use the machine’s IP address, or the service’s name if Ollama runs in the same Compose file.

**What leaves your server:** the text of those emails, to your own Ollama and nowhere else ([details](/Waypoint/start/ai/#what-is-sent)).

## 14. Add airport lounges

**Why.** The lounges at each airport you fly from, which ones you can get into and which is nearest your gate. It needs Stage 13 and your own [SearXNG](https://docs.searxng.org/), a free search engine you run.

**The steps**

1. [Run SearXNG](/Waypoint/start/lounges/#running-searxng), beside Waypoint in the same Compose file. Turn on its `json` format as shown there; it’s off by default.
2. Add its address to `.env`, then run `docker compose up -d` ([more](/Waypoint/start/lounges/#turn-it-on)):

   ```ini
   WAYPOINT_SEARXNG_URL=http://searxng:8080
   ```
3. In **Settings → Travel preferences → Airport lounges**, tick the lounge networks you belong to and choose **Look up lounges now**. Otherwise it looks once a day.

**Check it worked.** The section says **On**, and a flight that leaves within a week lists lounges on its page.

**If it doesn’t.** SearXNG answers 403 until `json` is in its `formats`. This, from the server, prints `200` when it’s right:

```bash
docker compose exec waypoint python -c "import urllib.request as u; print(u.urlopen('http://searxng:8080/search?q=test&format=json').status)"
```

**What leaves your server:** airport codes, to your SearXNG and through it to search engines, and requests for the pages they find ([details](/Waypoint/start/lounges/#what-is-sent)).

## 15. Connect an assistant

**Why.** Ask Claude, or another assistant that speaks MCP, about your trips, and let it change them if you allow that.

**The steps**

1. Copy the address from **Settings → Connected assistants**. It is `https://waypoint.example.com/mcp`.
2. Add it to the assistant:
   - **Claude Code**, from any computer that can reach Waypoint. Run this, then `/mcp` inside Claude Code to sign in:

     ```bash
     claude mcp add --transport http waypoint https://waypoint.example.com/mcp
     ```

   - **Claude on the web or desktop:** **Customize → Connectors → Add custom connector** ([Claude’s help](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)). If it asks how to identify itself, choose automatic registration.
3. Waypoint asks you to approve it. Tick what you want to allow and choose **Allow**.

**Check it worked.** The assistant is listed under **Connected assistants**. Ask it what your next trip is.

**If it doesn’t**

- **“Assistants can’t connect yet”:** set `WAYPOINT_PUBLIC_URL`.
- **Claude on the web can’t connect, and Claude Code can:** Claude connects from Anthropic’s servers, so the address must be open to the internet on port 443. If your proxy asks for a sign-in of its own, let `/mcp`, `/oauth/register`, `/oauth/token`, `/oauth/revoke` and `/.well-known/oauth-*` through.

**What leaves your server:** the trips you can see, to the assistant you approved. Never loyalty numbers, and email text only if you switch that on ([details](/Waypoint/start/mcp/#what-it-can-never-reach)).

## 16. Keep secrets in Infisical

**Why.** Only if you already run [Infisical](https://infisical.com/) and would rather not have secrets in `.env`. Otherwise skip this.

Follow [Secrets from Infisical](/Waypoint/start/docker/#secrets-from-infisical), and [Moving an existing install](/Waypoint/start/docker/#moving-an-existing-install) for the order to do it in. Use the same names as in `.env`. `POSTGRES_PASSWORD` stays in `.env`, because the database container doesn’t read Infisical. Waypoint can’t start while Infisical is down.

**Check it worked.** The log says `Secrets read from Infisical:` and how many.

**What leaves your server:** the credential you made for Waypoint, to your own Infisical.

## 17. Back up, and test it

**Why.** A backup is one file with everyone’s trips, people and settings. The secrets in it stay encrypted, so **you need two things: the file and `WAYPOINT_SECRET_KEY`.**

**The steps**

1. Choose **Download backup** in **Settings → Backup & import**, or make one on the server, which you can put in a nightly job:

   ```bash
   docker compose exec -T waypoint python run.py backup /data/waypoint-backup.json.gz
   ```

   It lands in `./data`. With Infisical, put `python with_secrets.py` before `python run.py`.

2. Copy it to another machine. Keep the secret key in your password manager, not beside the backup. If you never set one, your key is `./data/secret.key`: copy that too.
3. Keep a copy of `.env`, and of the `.p8` file if you made one. They aren’t in the backup.
4. Try it once. On another computer, repeat Stage 2 with the **same** `WAYPOINT_SECRET_KEY`, open Waypoint there and choose **Restore…** under **Settings → Backup & import**. Afterwards delete that copy with `docker compose down -v`: it holds everything.

**Check it worked.** The restored copy has your trips, and a loyalty number on **People** can be shown.

**If it doesn’t**

- **Saved numbers or Gmail can’t be read:** the key is different. Put the old one in `WAYPOINT_SECRET_KEY_OLD` and start once.
- **“Couldn’t save a copy of what’s here first”:** the container can’t write to `./data`. Run the `chown` from [Stage 2](#2-start-the-server).

Registered devices, ntfy alerts, calendar addresses and assistants aren’t in a backup. Set those up again after a restore.

## 18. Keep it up to date

```bash
docker compose pull && docker compose up -d
```

Take a backup first. The new version updates the database when it starts, so going back means restoring that backup into the old version. The version you run is in **Settings → Account**, under **Advanced: for whoever runs Waypoint**.

## Every address to register

Each one is your address from Stage 1 with this after it. The first is `https://waypoint.example.com/auth/callback`, for example.

| After your address | Where it goes |
|---|---|
| `/auth/callback` | Your sign-in provider: redirect or callback URI |
| `/auth/signed-out` | Your sign-in provider: post-logout redirect URI (optional) |
| `/api/mailboxes/callback` | Google Cloud, the Gmail client: authorized redirect URI |
| nothing | The iPhone app, under **Your Waypoint** |
| `/mcp` | Claude or another assistant |
| `/feed/….ics` | Your calendar app. Copy it from Settings: each person has their own |
| `/hooks/flight-status/…` | Nowhere. Waypoint gives it to AeroDataBox itself |

If you change your address later, change the first three at the provider and Google, then sign in to the iPhone app, add the assistants, subscribe to the calendar and register each browser again.

## A complete `.env`

Every value here is made up. Leave out the parts you don’t use. [Configuration](/Waypoint/reference/configuration/) lists every variable.

```ini
# Stage 2: the server.
POSTGRES_PASSWORD=MadeUpLettersAndDigits42
# Too short on purpose: Waypoint won't start until you replace it.
WAYPOINT_SECRET_KEY=replace-with-your-own
TZ=America/Denver

# Stage 3: the address, with nothing after the name.
WAYPOINT_PUBLIC_URL=https://waypoint.example.com

# Stage 4: sign-in. Setting the issuer turns it on.
# Who may come in: emails, groups or both, separated by commas.
OIDC_ISSUER=https://auth.example.com
OIDC_CLIENT_ID=waypoint
OIDC_CLIENT_SECRET=made-up-client-secret
OIDC_ALLOWED_EMAILS=ada@example.com,sam@example.com
OIDC_ALLOWED_GROUPS=

# Stage 6: the Google client for Gmail.
GOOGLE_CLIENT_ID=1234567890-example.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-example

# Stage 10: flight status. Pick one; read Stage 10 before setting both.
WAYPOINT_AERODATABOX_KEY=made-up-rapidapi-key
# WAYPOINT_FLIGHTAWARE_KEY=made-up-aeroapi-key

# Stage 12: Apple's maps. The path is inside the container.
WAYPOINT_MAPKIT_KEY_FILE=/run/secrets/AuthKey_MAPKEY1234.p8
WAYPOINT_MAPKIT_KEY_ID=MAPKEY1234
WAYPOINT_MAPKIT_TEAM_ID=TEAMID5678

# Stage 13: your own Ollama.
WAYPOINT_OLLAMA_URL=http://192.168.1.30:11434
WAYPOINT_OLLAMA_MODEL=llama3.1

# Stage 14: your own SearXNG. The name is its service in the Compose file.
WAYPOINT_SEARXNG_URL=http://searxng:8080
```

Alerts, the calendar, photos, assistants and backups have no settings here. You turn them on in Waypoint.

## When something doesn’t work

Start with `docker compose logs waypoint`. An error on screen that ends with a reference such as `1a2b3c4d` has its details in the log under the same reference.

| What you see | Likely cause | Stage |
|---|---|---|
| A change to `.env` has no effect | `docker compose restart` was used. Run `docker compose up -d` | [2](#2-start-the-server) |
| The container keeps restarting | A setting is missing or wrong. The log’s last lines name it | [2](#2-start-the-server), [4](#4-turn-on-sign-in) |
| `Permission denied` for `/data` in the log | `./data` isn’t owned by user 1000 | [2](#2-start-the-server) |
| “Waypoint doesn’t recognise this address” | The name in the browser isn’t the public address in `.env` | [3](#3-give-it-an-https-address) |
| The provider or Google rejects the redirect | The registered address differs, if only by a slash or `http` | [4](#4-turn-on-sign-in), [6](#6-connect-gmail) |
| **Not authorized** after signing in | The email or group isn’t on your list | [4](#4-turn-on-sign-in) |
| Someone signs in and sees no trips | They aren’t on any. Add them, or they claim their guest with **This is me** | [5](#5-add-people-home-and-a-first-trip) |
| Gmail asks to **Reconnect** every week | The Google app is still in **Testing** | [6](#6-connect-gmail) |
| Emails were read but trips are missing | Look in **Review** | [6](#6-connect-gmail) |
| The iPhone app won’t connect | The address you typed isn’t the public address in `.env` | [7](#7-put-it-on-an-iphone) |
| No button for notifications, or no offline trips | The page isn’t on `https://`, or on an iPhone it isn’t opened from the Home Screen | [8](#8-turn-on-alerts) |
| Google Calendar stays empty | Google’s servers can’t reach Waypoint | [9](#9-put-trips-in-your-calendar) |
| Flight status paused until next month | The monthly limit is used up | [10](#10-turn-on-live-flight-status) |
| Status works but no gate alerts | No AeroDataBox key, or no public address on your own domain | [10](#10-turn-on-live-flight-status) |
| No maps, and no error | One of the four map settings | [12](#12-add-apples-maps) |
| Waypoint can’t reach Immich, Ollama or SearXNG | `localhost` or a `.local` name, seen from inside a container | [11](#11-add-photos-from-immich), [13](#13-add-a-local-ai-with-ollama) |
| An assistant on the web can’t connect | The address isn’t open to the internet, or the proxy asks for its own sign-in | [15](#15-connect-an-assistant) |

Still stuck? [Open an issue](https://github.com/AnthonyPluth/Waypoint/issues). It’s public, so leave out names, confirmation codes, addresses and keys.

## Before you call it done

- `https://waypoint.example.com/healthz` answers `ok` from outside your home, if that’s what you meant it to do.
- A private window shows your provider’s sign-in, not your trips.
- Port 8765 is published on `127.0.0.1` only.
- Two-factor sign-in or passkeys are on at your provider.
- Everyone in the household has signed in once and has a legal name on **People**.
- Each Gmail shows **Connected** and a last scan, and **Review** is empty or understood.
- Everyone who wants alerts has registered a device or set up ntfy.
- `WAYPOINT_SECRET_KEY` is in your password manager.
- A backup is on another machine, and you have restored one once.
