---
title: Configuration
description: Every environment variable Waypoint reads.
sidebar:
  order: 1
---

Anything that belongs to the app, such as Gmail, distances and backups, lives in **Settings** and is stored in the database. The flight status keys and the addresses of your own Ollama and SearXNG are the exceptions: they are environment variables. How and where Waypoint runs is set with environment variables: in `.env` for Docker (start from [`.env.example`](https://github.com/AnthonyPluth/Waypoint/blob/main/.env.example)) or in the environment for a source checkout.

| Variable | Default | What it does |
|---|---|---|
| `WAYPOINT_PUBLIC_URL` | | The address you open Waypoint at, e.g. `https://waypoint.example.com`. Required with sign-in. The calendar feed’s address, Gmail’s return address and the address a tap on an [ntfy alert](/Waypoint/start/reminders/#through-ntfy) opens are made from it. |
| `OIDC_ISSUER` | | Your identity provider’s issuer URL. Setting it turns sign-in on. |
| `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | | The client registered with your provider. Leave the secret empty for a public (PKCE-only) client. |
| `OIDC_ALLOWED_EMAILS` | | Comma-separated emails allowed in. An email counts only if your provider marks it verified (`email_verified`). |
| `OIDC_ALLOWED_GROUPS` | | Comma-separated groups (from the `groups` claim) allowed in. Groups are checked at sign-in. |
| `OIDC_ALLOW_ANY_USER` | | `1` lets in anyone your provider signs in. Only for a provider you fully control. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | | The OAuth client you create in your own Google Cloud project, so members can connect their Gmail from Settings (read-only). Both are needed; see [Google OAuth client for Gmail](/Waypoint/start/gmail/). |
| `WAYPOINT_FLIGHTAWARE_KEY` | | Your FlightAware AeroAPI key for [live flight status](/Waypoint/start/flight-status/). Settings takes no key: a key saved there by an earlier version works until this is set, and Waypoint then deletes the saved copy when it starts. The monthly limit is in **Settings → Account → Flight status**. |
| `WAYPOINT_AERODATABOX_KEY` | | Your AeroDataBox (RapidAPI) key, in the same way. It also runs [flight alerts](/Waypoint/start/flight-status/#flight-alerts) when `WAYPOINT_PUBLIC_URL` is an `https://` address reachable from the internet. |
| `WAYPOINT_OLLAMA_URL` | | The address of your own Ollama server, e.g. `http://ollama.local:11434`, with no sign-in in it. With the model below it turns on [AI suggestions](/Waypoint/start/ai/); with either missing or not usable there is no AI. Settings takes no address: one saved there by an earlier version works until this is set, and Waypoint then deletes the saved copy when it starts. |
| `WAYPOINT_OLLAMA_MODEL` | | The name of a model on that server, e.g. `llama3.1`, in the same way. |
| `WAYPOINT_SEARXNG_URL` | | The address of your own SearXNG, e.g. `http://searxng.local:8080`, in the same way. With the two above it turns on [airport lounges](/Waypoint/start/lounges/). |
| `RAPIDAPI_KEY` | | No longer read: rename it to `WAYPOINT_AERODATABOX_KEY`. The log says so at start when Waypoint has no AeroDataBox key. |
| `AERODATABOX_API_MARKET_KEY` | | No longer read: flight alerts use the AeroDataBox key. |
| `WAYPOINT_FLIGHT_STATUS_MONTHLY_LIMIT` | `400` | Retired: AeroDataBox’s monthly limit is set in Settings (default 400). Read once at start, then ignored. |
| `WAYPOINT_SESSION_DAYS` | `14` | Days a session lasts unused. Using Waypoint keeps it going, for up to 90 days after signing in. |
| `WAYPOINT_SECRET_KEY` | | Encrypts the secrets Waypoint saves (at least 32 characters: `openssl rand -base64 32`). Without it, Waypoint makes `secret.key` in `WAYPOINT_DATA`. |
| `WAYPOINT_SECRET_KEY_OLD` | | The previous key, for one start after changing `WAYPOINT_SECRET_KEY`; everything is re-encrypted with the new one. Also the way to restore a backup made under an earlier key. |
| `WAYPOINT_APNS_KEY_FILE` | | Path to your Apple push key (an `AuthKey_….p8` file from your Apple developer account). With the id, team and topic below, this Waypoint sends the iPhone app its reminders straight to Apple. Off unless all four are set and the file can be read; it must be Apple's unencrypted `.p8` key. Keep the key out of the repository and the image: mount it. See [Reminders and calendar](/Waypoint/start/reminders/#on-the-iphone-app). |
| `WAYPOINT_APNS_KEY` | | The text of that `.p8` file, in place of the file: for a [secret from Infisical](/Waypoint/start/docker/#secrets-from-infisical), which is a value and not a file. With its line breaks, or on one line with each written as `\n`. It wins over `WAYPOINT_APNS_KEY_FILE`, and one that isn’t a usable key turns pushes off. |
| `WAYPOINT_APNS_KEY_ID` | | The ten-character id of that key. |
| `WAYPOINT_APNS_TEAM_ID` | | Your Apple developer team id (ten characters). |
| `WAYPOINT_APNS_TOPIC` | | The iPhone app’s bundle id. |
| `WAYPOINT_MAPKIT_KEY_FILE` | | Path to a MapKit JS key from your Apple developer account (an `AuthKey_….p8` file, with a Maps ID and MapKit JS enabled, which also covers Apple’s Maps Server API; the server also uses it to prepare past trips’ driving roads ahead of time and to sign the map image addresses of the Past trips cards). With the id and team below and `WAYPOINT_PUBLIC_URL`, the route replay, the Trip map of a trip that isn’t over, the Past trips cards’ maps and the Stats map are drawn on Apple’s map, and without them Waypoint shows no Apple maps and no route replays; see [Apple’s map for the route replay](/Waypoint/start/trips/#apples-map-for-the-route-replay). |
| `WAYPOINT_MAPKIT_KEY` | | The text of that `.p8` file, in place of the file, as for `WAYPOINT_APNS_KEY`. It wins over `WAYPOINT_MAPKIT_KEY_FILE`, and one that isn’t a usable key turns the maps off. |
| `WAYPOINT_MAPKIT_KEY_ID` | | The ten-character id of that key. |
| `WAYPOINT_MAPKIT_TEAM_ID` | | Your Apple developer team id (ten characters). |
| `WAYPOINT_MAPKIT_ENABLED` | on | Apple’s map is on by default but does nothing until the key, its id and the team id above are set, so a Waypoint without a key loads nothing from and sends nothing to Apple. With a key, Apple’s unpinned script runs in the page. Set it to `off` (or `0`, `false` or `no`) to turn every map (the route replay, the Trip map, the Past trips cards’ maps and the Stats map) off even when a key is set. |
| `WAYPOINT_ROUTE_WARMING_HOUR` | 0 | The hour of the night (0 to 23, your server’s local time) at which, while MapKit is active, Waypoint asks Apple for the driving roads of past trips ahead of time; see [Apple’s map for the route replay](/Waypoint/start/trips/#apples-map-for-the-route-replay). Anything else means midnight. |
| `WAYPOINT_ALLOW_INSECURE_HTTP` | | `1` allows an `http://` `WAYPOINT_PUBLIC_URL` on an internet address. Don’t. |
| `WAYPOINT_ALLOW_NO_AUTH` | `1` in Compose | Allows the container to listen without sign-in; Compose publishes it on localhost only. Also usable behind a proxy that handles sign-in. OIDC takes precedence when configured. |
| `DATABASE_URL` | the Compose file’s `db` service | Required. `postgresql://user:password@host:5432/db`, the Postgres Waypoint keeps its data in. Without it Waypoint stops at start-up. |
| `WAYPOINT_DATA` | `./data` (`/data` in Docker) | Where Waypoint keeps its secret key file and the copies it saves before a restore. The database is the Postgres at `DATABASE_URL`. |
| `WAYPOINT_HOST` / `WAYPOINT_PORT` | `127.0.0.1` / `8765` | Address and port to listen on (`0.0.0.0` in Docker). |
| `TZ` | America/New_York (Docker image); the system’s otherwise | The time zone Waypoint uses for “today” and for its logs. |

Waypoint has no error-reporting service: errors go to its own log ([Errors and logs](/Waypoint/start/docker/#errors-and-logs)). With no `OIDC_ISSUER`, a source checkout refuses to listen beyond `localhost` unless `WAYPOINT_ALLOW_NO_AUTH` is set. Compose sets it for the container’s internal listener and publishes the port only on localhost. See [Install with Docker](/Waypoint/start/docker/) and [SECURITY.md](https://github.com/AnthonyPluth/Waypoint/blob/main/SECURITY.md).

## Secrets from Infisical

The Docker image can fetch any of these variables from your own Infisical when it starts; see [Secrets from Infisical](/Waypoint/start/docker/#secrets-from-infisical). It does so only when a credential file is mounted at `/run/secrets/infisical`, holding `INFISICAL_UNIVERSAL_AUTH_CLIENT_ID` and `INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET` as `NAME=value` lines. These say where to look, and do nothing without that file:

| Variable | Default | What it does |
|---|---|---|
| `INFISICAL_DOMAIN` | | Your Infisical’s address, e.g. `https://infisical.example.com`, with or without `/api` at the end. Required with the file. With `http://`, the credential and the secrets [cross the network unencrypted](/Waypoint/start/docker/#https-or-http). |
| `INFISICAL_PROJECT_ID` | | The id of the project that holds Waypoint’s secrets. Required with the file. |
| `INFISICAL_ENVIRONMENT` | `prod` | The environment’s slug. |
| `INFISICAL_SECRET_PATH` | `/` | The folder in it. Folders below it aren’t read. |

## Advanced

Rarely needed, so `.env.example` leaves them out. They work when set in `.env` (Docker passes everything in it to Waypoint) or in the environment.

| Variable | Default | What it does |
|---|---|---|
| `OIDC_SCOPES` | `openid email profile` | Add `groups` if your provider needs it to send group membership. |
| `OIDC_TRUST_UNVERIFIED_EMAIL` | | `1` lets `OIDC_ALLOWED_EMAILS` match an email your provider doesn’t mark verified. Only for a provider where nobody can register or change their own email (Microsoft Entra ID never sends `email_verified`). |
| `WAYPOINT_ALLOWED_HOSTS` | | Extra host names Waypoint answers to (local IPs, `*.local`, bare names and Tailscale names always work). |

The Docker image sets `WAYPOINT_VERSION` itself; Settings shows it, and you don’t set it.
