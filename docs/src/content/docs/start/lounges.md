---
title: Airport lounges
description: The lounges at each airport on a trip, which ones your household can get into and which is nearest the gate. Off until you save an Ollama address and an ollama.com key; only an airport’s code goes to ollama.com.
sidebar:
  order: 7
---

A flight’s page lists the lounges at the airport it leaves from, and at a connection airport when the next flight leaves the same airport within a day: the lounges your household can get into first, each with its terminal, whether it is before or after security, where it is, its nearest gates, the networks that let you in and its hours. On Upcoming, once a flight’s gate is known, the nearest lounge you can get into shows under the flight with a link to the full list. Every list says when it was read (“as of” a date) and which web pages it came from.

Above the departure airport’s list (not a connection airport’s) there are up to two buttons, side by side. **Boarding pass** opens the flight in the airline’s app on a phone, or the airline’s booking page on a computer, using the same link as the flight’s pass; it is hidden when the flight has no airline link. **Priority Pass card** opens the Priority Pass app, where your membership QR is; it shows only on a phone, and only when a lounge in the list is one you can get into with Priority Pass. Waypoint only links there: nothing about you or the trip goes to Priority Pass. With neither button to show, there is no row.

There is no list of lounges inside Waypoint: lounges change too often for a list that ships with the app. Waypoint reads them from the web when a trip needs them, keeps the result for that airport in its database, and shows the date.

## Turn it on

It is off until both of these are set, and with either missing nothing is sent anywhere and the lounges are hidden:

1. An Ollama address and model, under **Settings → Mail & review → AI** (see [AI suggestions](/Waypoint/start/ai/)). The model that reads the web pages is your own, on your own network.
2. An [ollama.com](https://ollama.com) API key, under **Settings → Travel preferences → Airport lounges**. It is used for Ollama’s hosted web search and web fetch. It is saved encrypted with `WAYPOINT_SECRET_KEY`, never shown again (the page says only that one is saved), left out of logs and sealed in a backup like a mailbox token.

In the same section, tick the lounge networks your household belongs to: Amex Centurion, Admirals Club, Chase Sapphire Lounge, Priority Pass, Capital One Lounge, Delta Sky Club and United Club. It is one list for the whole household. A lounge shows “You can get in with Priority Pass” when one of its networks is ticked, and is listed after the others when none is.

## What goes to ollama.com

Only an airport’s three-letter code, in one fixed sentence: `lounges at ORD airport terminals`. The search is made by Waypoint, not by the model, and the sentence is built from the code alone, so a trip’s name, its dates, a person, a flight number, a confirmation code or anything else about a booking cannot be in it. A test holds that rule. Waypoint then asks ollama.com to fetch up to three of the web pages the search returned, which sends only those pages’ addresses (which ollama.com itself listed), with your key in the `Authorization` header as Ollama’s documentation asks. ollama.com also learns that your Waypoint asked about that airport, and your IP address.

The text of those pages goes to your own Ollama server, with the airport’s code, and nowhere else. The model is asked to list the lounges as structured data and told to treat the page text as untrusted. What it answers is checked strictly before it is kept: each lounge needs a name, text fields are limited in length, networks are matched to the known list (anything else is kept as “other: …”), gates must look like gates, anything malformed is dropped, and the result is always shown as plain text, never as a web page. A lounge the model gets wrong is still the model’s reading of a web page: check the sources before relying on a lounge, and its hours.

## When lounges are read

Once a day a background job looks at the flights leaving within the next 7 days that haven’t had their lounges looked up yet. For each one it reads the airport the flight leaves from, and the airport where you change planes if the next flight leaves from it, then marks the flight done: a flight is looked up once and never again. If another flight already had the same airport read in the last year, that reading is reused and nothing is sent to ollama.com. A day with no such flight makes no calls at all. At most five airports are read in a run; any left over are read the next day. If a read fails, the earlier lounges stay, the page says the last try failed and why, and the flight is tried again the next day. The reason is one of a fixed few, kept as a short code and never as the text of an error: “Waypoint couldn’t reach ollama.com.”, “ollama.com didn’t accept the key.”, “ollama.com wants a paid plan or more credit for web search on this key’s account.”, “The ollama.com key is over its limit.”, “ollama.com couldn’t answer.”, “The search found no pages to read.”, “Your AI server couldn’t be reached or didn’t answer in time.” and “The AI’s answer wasn’t a usable list of lounges.” The key, the pages’ addresses and what a server said are never kept or logged for this; the server’s log line for a failed run names only the reasons.

### Look up lounges now

Under **Settings → Travel preferences → Airport lounges**, next to the key, **Look up lounges now** runs that same job straight away instead of waiting for the daily one, for the flights leaving in the next 7 days. It behaves like the daily run: an airport read in the last year is skipped, and one whose last read failed is tried again. It starts in the background and answers at once; a second press while a lookup is running is told one is already running. The button is off until an ollama.com key is saved, and Waypoint says what is missing when there is no Ollama address and model either. Anyone signed in can press it, as anyone signed in can save the key.

## Nearest the gate

Once a flight’s gate is known (from [live flight status](/Waypoint/start/flight-status/)), the lounges you can get into in the flight’s terminal are ordered by how close their nearest gates are to the departure gate: the same concourse letter first, then the nearer number, then other concourses. A lounge before security is never picked as the nearest. This is a rough guide from gate names alone, not a walking distance, and the page says “approximate”. With no gate known, the list is ordered by terminal, then name.

## Not in a backup

The lounges Waypoint has read are public facts about an airport, with no personal data, and they are not part of a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine): after a restore they are read again when a trip needs them. The household’s networks and the sealed key are.
