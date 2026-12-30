---
title: Airport lounges
description: The lounges at each airport on a trip, which ones your household can get into and which is nearest the gate. Off until the addresses of your own Ollama and SearXNG are set on the server; only an airport’s code and a fixed list of lounge network names go to it, and no key or paid service is needed.
sidebar:
  order: 7
---

A flight’s page lists the lounges at the airport it leaves from, and at a connection airport when the next flight leaves the same airport within a day: the lounges your household can get into first, each with its terminal, whether it is before or after security, where it is, its nearest gates, the networks that let you in and its hours. A building icon marks a lounge in a different terminal from the one your flight leaves from (“In Terminal B — not your terminal”), and a shield icon marks one that needs going through security again (“Needs security again”): a lounge before security, or one in another terminal that isn’t connected to yours past security. Hover or long-press an icon, or use a screen reader, for its label. Neither icon hides a lounge; marked lounges are listed after the others, and are never the nearest. Nothing is marked when the flight’s terminal or the lounge’s is unknown, and a lounge in another terminal is only marked for security when the web pages said which terminals are connected. On Upcoming, once a flight’s gate is known, the nearest lounge you can get into shows under the flight with a link to the full list. Every list says when it was read (“as of” a date) and which web pages it came from.

The departure airport’s lounges stop showing once the flight is boarding or has left, on the flight’s page, on Upcoming, on the trip page and in the copy saved for offline use. Boarding starts 40 minutes before departure once the gate is known from [live flight status](/Waypoint/start/flight-status/); a flight the status says has departed or landed is past it, and with no live status the booked departure time is the cut-off (the departure time the status gives, if it differs, replaces it, so a delayed flight keeps its lounges). A cancelled or diverted flight keeps them. The lounges where you change planes, and the lounges of the next flight at that airport, stay. The Boarding pass button stays.

Above the departure airport’s list there are up to two buttons, side by side; once the departure lounges have stopped showing, they sit above the first connection airport’s list instead, under its heading, and only once for the flight. **Boarding pass** opens the flight in the airline’s app on a phone, or the airline’s booking page on a computer, using the same link as the flight’s pass; it is hidden when the flight has no airline link. **Priority Pass card** opens the Priority Pass app, where your membership QR is; it shows only on a phone, and only when your household ticked Priority Pass. Waypoint only links there: nothing about you or the trip goes to Priority Pass. With neither button to show, there is no row.

### Correcting a lounge

Waypoint reads lounges from web pages through your own AI model, so it can get a lounge’s networks wrong. In the bottom-right corner of each lounge, a small pencil (**Correct access**) opens a list of the same networks as Settings (Amex Centurion, Admirals Club, Chase Sapphire Lounge, Priority Pass, Capital One Lounge, Delta Sky Club and United Club), ticked as the pages said. Tick the ones that really let you in and press **Save**. The lounge then shows “Access corrected by your household”, and “You can get in with …”, the order of the list, the nearest lounge on Upcoming, the lounge alerts and the copy saved for offline use all follow your answer. **Back to what was read** (shown on a corrected lounge) removes it.

It is one answer for the whole household, like the list of networks you belong to, so anyone signed in can correct a lounge and everyone sees it. It is kept for that airport and lounge by name (and terminal, when two lounges at an airport share a name) and survives a new reading of the airport. If the airport is read again and the lounge is gone, the correction simply stops applying, and it comes back if the lounge does. A name that the pages gave in another network, such as “Plaza Premium”, stays as it was read; only the seven networks above can be ticked, and nothing is typed in. A correction is stored in Waypoint only (it is part of a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine)); nothing about it goes to SearXNG, your Ollama or anywhere else, and AI assistants can’t see or change lounges.

There is no list of lounges inside Waypoint: lounges change too often for a list that ships with the app. Waypoint reads them from the web when a trip needs them, keeps the result for that airport in its database, and shows the date.

## Turn it on

It is off until both of these are set as ordinary variables of Waypoint’s container: in `.env` with Docker Compose, then `docker compose up -d`, or [in the container’s settings on Unraid](/Waypoint/start/ai/#adding-a-variable-on-unraid). With either missing nothing is sent anywhere and the lounges are hidden:

1. An Ollama address and model, in `WAYPOINT_OLLAMA_URL` and `WAYPOINT_OLLAMA_MODEL` (see [AI suggestions](/Waypoint/start/ai/#your-ollama-server)). The model that reads the web pages is your own, on your own network.
2. The address of your own [SearXNG](https://docs.searxng.org/), in `WAYPOINT_SEARXNG_URL`, such as `http://searxng.local:8080`. SearXNG is a free search engine you run yourself, on your household’s server. Nothing is paid for and no key is needed. Like the Ollama address, it is a web address on your own network, so `http` is fine, and it can’t hold a sign-in.

**Settings → Travel preferences → Airport lounges** takes no address. It says whether lounges are on, or which variable is missing or wrong. A variable that isn’t a usable address turns lounges off, and the log says so at each start. A SearXNG address saved in Settings by an earlier version keeps working until you set the variable; Waypoint deletes the saved copy when it starts with it.

In that section, tick the lounge networks your household belongs to: Amex Centurion, Admirals Club, Chase Sapphire Lounge, Priority Pass, Capital One Lounge, Delta Sky Club and United Club. It is one list for the whole household. A lounge shows “You can get in with Priority Pass” when one of its networks is ticked, and is listed after the others when none is.

### Running SearXNG

If you don’t have one yet, this is the smallest setup, next to Waypoint on the same server. Add the service to the same `compose.yaml` as Waypoint (so the two share a Docker network) and put `settings.yml` beside it. It publishes no port, so nothing outside the server can reach it:

```yaml
services:
  searxng:
    image: searxng/searxng:latest
    restart: unless-stopped
    volumes:
      - ./settings.yml:/etc/searxng/settings.yml:ro
```

```yaml
use_default_settings: true
server:
  secret_key: "change-this-to-a-long-random-string"
  limiter: false
search:
  formats:
    - html
    - json
```

Start it with `docker compose up -d`, then set `WAYPOINT_SEARXNG_URL` to `http://searxng:8080` (the service’s name on the shared network) and run `docker compose up -d` again. If Waypoint doesn’t run in Docker, publish the port on the loopback address only, with `ports: ["127.0.0.1:8080:8080"]`, and use `http://127.0.0.1:8080`. Waypoint asks for the `json` format; SearXNG answers 403 when it isn’t enabled, which is what the `search.formats` lines above fix. Keep SearXNG private: it has no sign-in, so never publish its port on every interface, where anyone who can reach your server could use it as a search proxy.

### Turning it off

Remove `WAYPOINT_SEARXNG_URL` from `.env` or the container’s variables, and recreate the container (`docker compose up -d`, or **Apply** on Unraid). Nothing is searched for or downloaded from then on, and the lounges are hidden. If lounges are on and you never set the variable, Waypoint is using a SearXNG address saved in Settings by an earlier version (the log says so at each start): set the variable to that address, which deletes the saved copy when Waypoint starts, then remove the variable again. An older [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine) can bring a saved address back, as it can [the Ollama one](/Waypoint/start/ai/#an-address-you-saved-in-settings-before).

## What is sent

Only an airport’s three-letter code goes to your SearXNG, in a fixed set of eight sentences: one general one, `lounges at ORD airport terminals`, and one for each of the seven lounge networks Waypoint knows (Amex Centurion, Admirals Club, Chase Sapphire Lounge, Priority Pass, Capital One Lounge, Delta Sky Club and United Club), such as `Priority Pass lounges at ORD airport`, `Capital One Lounge at ORD airport` and `Amex Centurion lounge at ORD airport`. Each goes as its own `GET /search?q=...&format=json`. All eight are always sent, whichever networks your household picked, so the searches reveal nothing about which memberships you hold. The searches are made by Waypoint, not by the model, and each sentence is built from the code and a fixed network name alone, so a trip’s name, its dates, a person, a flight number, a confirmation code or anything else about a booking cannot be in it. A test holds that rule. SearXNG then asks the search engines it is set up to use for the same sentences, so those engines can see that someone at your address searched for lounges at that airport.

Waypoint then downloads up to ten of the pages those searches listed, itself (the top three of the general search and the top page of each network’s search, each page once even when several searches list it, and the search carries on if one network’s search fails while the others answered): only `https` pages, only at public internet addresses (a result that points at an address on your own network is refused, so a search result can never make your server open something internal), with no cookies, no sign-in and nothing about your household, within a size limit and a time limit. Each page is turned into plain text, with scripts and styles dropped. Those pages see your server’s IP address and the request for the page.

The text of those pages goes to your own Ollama server, with the airport’s code, and nowhere else. Nothing goes to ollama.com. The model is asked to list the lounges, and which terminals of the airport are connected past security, as structured data and told to treat the page text as untrusted. What it answers is checked strictly before it is kept: each lounge needs a name, text fields are limited in length, networks are matched to the known list (anything else is kept as “other: …”), gates must look like gates, the terminals the pages say are connected past security must be short plain names, anything malformed is dropped, and the result is always shown as plain text, never as a web page. A lounge the model gets wrong is still the model’s reading of a web page: check the sources before relying on a lounge, and its hours.

## When lounges are read

Once a day a background job looks at the flights leaving within the next 7 days that haven’t had their lounges looked up yet. For each one it reads the airport the flight leaves from, and the airport where you change planes if the next flight leaves from it, then marks the flight done: a flight is looked up once and never again. If another flight already had the same airport read in the last year, that reading is reused and nothing is sent. A day with no such flight makes no calls at all. At most five airports are read in a run; any left over are read the next day. If a read fails, the earlier lounges stay, the page says the last try failed and why, and the flight is tried again the next day. The reason is one of a fixed few, kept as a short code and never as the text of an error: “Waypoint couldn’t reach your SearXNG.”, “Your SearXNG refused the search. Enable json under search.formats in its settings.yml.”, “Your SearXNG couldn’t answer.”, “The search found no pages Waypoint could read.”, “Your AI server couldn’t be reached or didn’t answer in time.” and “The AI’s answer wasn’t a usable list of lounges.” What a server said are never kept or logged for this; the server’s log line for a failed run names only the reasons.

### Look up lounges now

Under **Settings → Travel preferences → Airport lounges**, **Look up lounges now** runs that same job straight away instead of waiting for the daily one, for the flights leaving in the next 7 days. It behaves like the daily run: an airport read in the last year is skipped, and one whose last read failed is tried again. It starts in the background and answers at once; a second press while a lookup is running is told one is already running. The button is off while lounges are off, and Settings says which variables are missing. Anyone signed in can press it.

## Nearest the gate

Once a flight’s gate is known (from [live flight status](/Waypoint/start/flight-status/)), the lounges you can get into in the flight’s terminal are ordered by how close their nearest gates are to the departure gate: the same concourse letter first, then the nearer number, then other concourses. A lounge before security, or one that needs security again, is never picked as the nearest. This is a rough guide from gate names alone, not a walking distance, and the page says “approximate”. With no gate known, the list is ordered by terminal, then name.

## Not in a backup

The lounges Waypoint has read are public facts about an airport, with no personal data, and they are not part of a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine): after a restore they are read again when a trip needs them. The household’s networks and its lounge corrections are. `WAYPOINT_SEARXNG_URL` isn’t in one; a SearXNG address still saved by an earlier version is.

## Testing its accuracy

Waypoint comes with a command that tries the lounge lookup on ten large US airports (ATL, DFW, DEN, ORD, LAX, JFK, LAS, SEA, SAN and BNA), so you can compare what it finds with the lounges that are really there. You don’t need it to use lounges. Waypoint never starts it, and it changes nothing in Waypoint: it needs the same [Ollama and SearXNG](#turn-it-on) as the lookup, reads nothing about your trips or the lounges already saved, and writes one file.

A full run takes 15 readings:

- **Search:** each of the ten airports, with the same eight searches as [the daily lookup](#what-is-sent). It leaves out results from seven sites (aa.com, delta.com, united.com, upgradedpoints.com, prioritypass.com, loungereview.com and airportloungelist.com), to see how the lookup does without them.
- **Airport page:** DFW, DEN, ORD, SEA and SAN again, this time from nothing but the lounge page on the airport’s own website, with no search.

A reading waits up to 15 minutes for your model, so a full run can take about four hours. Your Ollama server is busy for most of that time, so reading booking emails can be slower or be tried again later. Updating or restarting Waypoint stops the run.

```bash
docker compose exec waypoint python with_secrets.py python -m waypoint.domain.lounge_trial
```

With the addresses as ordinary variables of the container, the `python with_secrets.py` part changes nothing. It is there for [Infisical](/Waypoint/start/docker/#running-commands): without it, the command doesn’t see what comes from there.

The command prints a line as each reading finishes. To read only some of the ten airports, add their codes at the end, such as `BNA SAN`. To let it run after you close the terminal, start it detached:

```bash
docker compose exec -d waypoint python with_secrets.py python -m waypoint.domain.lounge_trial
```

Started that way it prints nothing, errors included. If the file below doesn’t appear, use the first command to see why.

The results are in `lounge-trial.jsonl` in Waypoint’s data folder (`/data` in the container), one line for each finished reading: the airport, the method, the model, the seconds it took, and the lounges and web pages it found, or [why it failed](#when-lounges-are-read). A full run is finished at 15 lines. Each run replaces the file of the one before, so copy it out first:

```bash
docker compose cp waypoint:/data/lounge-trial.jsonl .
```
