---
title: Install with Docker
description: Start locally with no accounts or API keys, add sign-in if you want it, move your data over and put it on the internet safely.
sidebar:
  order: 1
---

:::tip[New to Waypoint?]
[Set up Waypoint, start to finish](/Waypoint/start/setup/) goes through every piece in order, with a check at each step. This page is the detail on the server itself.
:::

Waypoint starts locally with no account, sign-in provider or third-party credentials. The image holds Python, Waypoint’s dependencies, the web app and the travel brand logos. Waypoint keeps its data in Postgres, which `docker-compose.yml` runs beside it, and the secret key it generates under `/data`.

## First start

```bash
git clone https://github.com/AnthonyPluth/Waypoint.git
cd Waypoint
docker compose up -d
docker compose logs -f waypoint
```

Copy `.env.example` to `.env` first and set `POSTGRES_PASSWORD` in it (letters and digits, so it needs no escaping in the database address): Compose refuses to start without one. On Linux, also make the data folder first and give it to the user the container runs as: `mkdir -p data && sudo chown 1000:1000 data`. [Docker makes a missing folder itself](https://docs.docker.com/engine/storage/bind-mounts/), usually owned by root, and then Waypoint can’t save its key or a copy before a restore there.

Open `http://localhost:8765` and add household members and bookings straight away. Your data is in the `postgres` volume and the generated encryption key is saved in `./data`: keep both when you update or move the containers.

The Compose file publishes port 8765 on localhost only. Without sign-in, anyone who can reach the app sees the household’s trips and can change its settings, so before you publish the port to other devices, keep it on a trusted private network or turn on sign-in. Never publish an unauthenticated instance to the internet.

Gmail, AI suggestions, live flight status, connected assistants and push notifications are optional and each has its own page. [Brand logos](/Waypoint/start/logos/) are bundled and need no connection. Every map except the Year in Review card’s picture (the route replay, the Trip map of a trip that isn’t over, a Past trips card’s map and the Stats map) is Apple’s and needs Apple’s map, which you turn on by adding a MapKit key ([with what that tells Apple and who you then trust](/Waypoint/start/trips/#apples-map-for-the-route-replay)); without a key Waypoint shows no Apple maps and no route replays.

The image is `ghcr.io/anthonypluth/waypoint:latest`, for Intel/AMD and ARM. To stay on a version, pin a tag in `docker-compose.yml`: `image: ghcr.io/anthonypluth/waypoint:2` follows a major version, `:2.131` a minor one and `:2.131.5` one release.

## Optional sign-in

Waypoint signs people in through your own OpenID Connect provider (Authentik, Authelia, Keycloak, Pocket ID, Google, Microsoft Entra, …). Create a confidential OIDC / OAuth2 application there with the authorization code flow:

| Setting | Value |
|---|---|
| Redirect URI | `<WAYPOINT_PUBLIC_URL>/auth/callback` |
| Post-logout redirect URI | `<WAYPOINT_PUBLIC_URL>/auth/signed-out` (optional) |
| Scopes | `openid email profile`, plus `groups` for group-based access |
| ID token signing | RS256 (the usual default); PS256, ES256 and EdDSA work too |

Copy `.env.example` to `.env`, fill in `WAYPOINT_PUBLIC_URL`, `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` and `OIDC_ALLOWED_EMAILS` or `OIDC_ALLOWED_GROUPS`, and restart with `docker compose up -d`. Setting `OIDC_ISSUER` turns sign-in on; incomplete settings stop startup with a message in the logs. Leave the issuer empty to keep local mode.

Everyone who can sign in belongs to one household: they share settings and loyalty numbers, and each sees the trips they travel on, booked or received the confirmation for. In local mode there is one household that sees every trip.

- Only people in `OIDC_ALLOWED_EMAILS` or `OIDC_ALLOWED_GROUPS` get in, even if your provider lets others sign in. Someone refused sees that, with a button to try another account, and the log says who was refused.
- A session ends after 14 days without using Waypoint (`WAYPOINT_SESSION_DAYS`), or 90 days after signing in. Someone let in by group rather than by email is signed out 14 days after signing in, so leaving the group takes effect.
- Waypoint answers only to addresses that are yours: the host in `WAYPOINT_PUBLIC_URL`, local IPs, `*.local`, plain names like `nas` and Tailscale names. Add others with `WAYPOINT_ALLOWED_HOSTS` ([Configuration](/Waypoint/reference/configuration/#advanced)).
- Use an `https://` address for `WAYPOINT_PUBLIC_URL`, so session cookies are marked Secure. On an internet address Waypoint requires it.

**Settings** has seven sections: Account, Mail & review, Photos, Travel preferences, Offline & notifications, Connected assistants, and Backup & import. It opens on Account. On a wide screen the sections are listed beside the page; on a phone or tablet, tap the button under the title, which names the section you’re in, to list them. The rest of these pages name a control by its section.

## Moving your data from another machine

1. On the old machine, go to **Settings → Backup & import** and choose **Download backup** (or run `poetry run python run.py backup`).
2. Start the container on the new machine, sign in, go to **Settings → Backup & import** and choose **Restore…** with that file. Or copy the file into `./data`, stop the container and run `docker compose run --rm waypoint python run.py restore /data/<file> --yes`.

A backup holds Waypoint’s saved secrets encrypted with your key, so set the same `WAYPOINT_SECRET_KEY` on the new machine (or copy `secret.key` into its `./data`) before restoring. If you restore under a different key, put the old key in `WAYPOINT_SECRET_KEY_OLD` and restart once: Waypoint re-encrypts the secrets with the current key. Delete stray copies of the backup once it is restored.

A backup made on an iPhone that runs Waypoint without a server (only a test build does, so far) is locked with a password instead. When you choose such a file, Settings asks for the password that was set when it was saved. With it everything comes back, sealed with this Waypoint’s key. Without it you can still restore the file, but its loyalty and Known Traveler numbers, gate codes and saved emails can’t be read. `run.py restore` doesn’t ask for a password, so use Settings for these files.

:::note
A backup made before Waypoint’s migration history was squashed can’t be restored by this version, and Waypoint says so. Restore it with the last release before the squash, take a new backup there and restore that one here. The same applies to updating in place: a database last started before the squash must first run the last release before it once.
:::

## Postgres

Waypoint requires Postgres (16 or newer is what it is tested on) and starts only when `DATABASE_URL` points at one; without it, it stops at start-up and says so. The Compose file’s `db` service is that Postgres, with a volume (`postgres`) and a health check, and Waypoint waits for it. To use a Postgres you already run instead, create an empty UTF-8 database and a user that owns it, set `DATABASE_URL` in `.env` (for example `postgresql://waypoint:password@db-host:5432/waypoint`), and delete the `db` service and the `depends_on` from `docker-compose.yml`. Waypoint creates its tables on first start and applies schema migrations when a new version starts.

### Coming from the earlier optional Postgres

If you turned on the `db` service an earlier Compose file had commented out, your Postgres data is in `./postgres`, not in the new `postgres` volume. Before starting the new version, change the `db` service's volume line to `./postgres:/var/lib/postgresql/data` and delete the `postgres:` entry under `volumes:`, or the new version starts on an empty database while your data stays untouched in `./postgres`.

## Behind a reverse proxy

Run Waypoint behind a reverse proxy that terminates HTTPS (Caddy, Traefik, nginx) and set `WAYPOINT_PUBLIC_URL` to the public `https://` address. When the proxy runs on the same machine, keep the port published on localhost only, so nothing reaches Waypoint around it:

```yaml
ports:
  - "127.0.0.1:8765:8765"
```

A minimal Caddyfile:

```
waypoint.example.com {
    reverse_proxy 127.0.0.1:8765
}
```

If you already sign in at the proxy (Authelia forward-auth, Cloudflare Access, oauth2-proxy), leave `OIDC_ISSUER` empty, set `WAYPOINT_ALLOW_NO_AUTH=1`, and expose port 8765 only through that proxy.

Behind Cloudflare or another CDN, leave it on its default of respecting the origin’s cache headers: Waypoint caches the web app’s files under `/assets/` for a year and its fonts and icons for a week, and marks everything else uncacheable. A “cache everything” rule would break the page at `/`, which carries a fresh security nonce on every request, and leak the private replies under `/api/`, `/auth/`, `/oauth/` and `/mcp`. Keep Cloudflare’s Rocket Loader off: it rewrites scripts that Waypoint’s security policy only allows by their nonce.

## Putting Waypoint on the internet

Waypoint is built to be reachable from anywhere, set up like this:

1. **HTTPS in front.** A reverse proxy with a certificate, or Tailscale Funnel, with `WAYPOINT_PUBLIC_URL` set to that `https://` address. Waypoint refuses to start with a plain `http://` internet address.
2. **Sign-in limited to your household.** Use `OIDC_ALLOWED_EMAILS` and/or `OIDC_ALLOWED_GROUPS`, not `OIDC_ALLOW_ANY_USER`, and turn on two-factor sign-in at your identity provider. Everyone you let in shares one Waypoint: they can change its settings, download the backup and restore one (see [SECURITY.md](https://github.com/AnthonyPluth/Waypoint/blob/main/SECURITY.md)).
3. **A secret key you keep.** Set `WAYPOINT_SECRET_KEY` (`openssl rand -base64 32`) and keep a copy in your password manager. It encrypts the secrets Waypoint saves, such as each member’s mailbox access. Without it, the key is `./data/secret.key`: back it up with the database. To change it, put the old one in `WAYPOINT_SECRET_KEY_OLD` for one start, and keep it as long as you keep backups made with it.
4. **Rate limiting at the proxy** (optional). Waypoint caps how many requests it handles at once; the proxy can limit requests per address.
5. **Backups kept private.** They hold everything in your database, with saved secrets encrypted under your key.
6. **Updates.** Pull new images regularly.

## Secrets from Infisical

Optional. Waypoint can fetch its secrets from your own [Infisical](https://infisical.com) each time the container starts, so they aren’t kept in `.env` or in the container’s settings. Without the credential file below nothing changes: the container starts as it always has and never contacts Infisical.

Your Infisical must be v0.158.3 (February 2026) or newer. With an older one, secrets that a folder imports from another folder are left out without a word, or, before v0.150.0, the request for secrets is answered with HTTP 404.

You need a machine identity in Infisical with Universal Auth, a client secret for it, and read access to the one project, environment and path that hold Waypoint’s secrets. Give it nothing else, and make one for each app.

1. **Write the credential file** with a text editor, named `infisical`, beside `docker-compose.yml` and not in `./data`:

   ```ini
   INFISICAL_UNIVERSAL_AUTH_CLIENT_ID=the client id
   INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET=the client secret
   ```

   The container runs as user 1000, so that user has to be able to read it, and nobody else should (if you set another `user:`, use that one):

   ```bash
   sudo chown 1000:1000 infisical && sudo chmod 0400 infisical
   ```

2. **Mount it** at `/run/secrets/infisical` and say where your Infisical is, in `docker-compose.yml`:

   ```yaml
   services:
     waypoint:
       environment:
         INFISICAL_DOMAIN: https://infisical.example.com
         INFISICAL_PROJECT_ID: the project's id
       volumes:
         - ./data:/data
         - ./infisical:/run/secrets/infisical:ro
   ```

   The environment is `prod` and the path is `/` unless you set `INFISICAL_ENVIRONMENT` and `INFISICAL_SECRET_PATH` ([Configuration](/Waypoint/reference/configuration/#secrets-from-infisical)). Use an `https://` address: [why](#https-or-http).

3. **Start it** with `docker compose up -d`. The log says how many secrets were read, never which or what.

A secret in Infisical has the name of the [variable](/Waypoint/reference/configuration/) it sets and wins over a variable of the same name on the container, even when the secret is empty, so set each one in one place only. A variable set only on the container still reaches Waypoint. `PATH`, `HOME` and names starting with `PYTHON`, `LD_` or `INFISICAL_` are ignored. Keep `WAYPOINT_PORT` and `WAYPOINT_HOST` as ordinary variables: the container’s health check reads the port and doesn’t see what came from Infisical. A secret you change in Infisical takes effect at the next restart. An Infisical secret is a value, never a file, so an Apple `.p8` key goes in as its text, in `WAYPOINT_APNS_KEY` or `WAYPOINT_MAPKIT_KEY`. Secrets a folder imports are read too: the folder’s own win, then those of the import listed last.

### https or http

At each start Waypoint sends your Infisical the client id and secret, and gets every secret back.

- **`https://`**: all of it is encrypted, and Waypoint checks the certificate first. If your certificate comes from an authority of your own, mount that authority’s certificate and set `SSL_CERT_FILE` to its path in the container.
- **`http://`**: none of it is encrypted. Anyone who can read the traffic between the two containers gets the credential and all of Waypoint’s secrets, the key to its saved data included. Use it only when both containers share a private Docker network on the same machine, never across your home network. Waypoint still starts, and logs a warning each time.

Waypoint doesn’t follow a redirect, because it could take the credential somewhere else. If your proxy sends `http://` on to `https://`, set `INFISICAL_DOMAIN` to the `https://` address: with the other one the start fails, and the credential has already crossed the network unencrypted.

### Moving an existing install

The order matters: `WAYPOINT_SECRET_KEY` decrypts what Waypoint has saved, and a different one can’t read it.

1. Download a backup (**Settings → Backup & import → Download backup**).
2. Copy the values you use now into Infisical under the same names, exactly as they are and without any quotes around them: `WAYPOINT_SECRET_KEY` and `DATABASE_URL` first, then the others, such as `OIDC_CLIENT_SECRET` and `GOOGLE_CLIENT_SECRET`. If you never set `WAYPOINT_SECRET_KEY`, your key is the file `./data/secret.key`: leave it there, and don’t add a key to Infisical.
3. Mount the credential file and start Waypoint as above, with the old variables still in place. Check that the log says the secrets were read, and that your saved connections still work.
4. Move the keys that aren’t plain variables today, if you use them. Each one replaces the old way as soon as Waypoint restarts with it:

   | Add to Infisical | In place of |
   |---|---|
   | `WAYPOINT_FLIGHTAWARE_KEY` | The FlightAware AeroAPI key saved in Settings |
   | `WAYPOINT_AERODATABOX_KEY` | The AeroDataBox (RapidAPI) key saved in Settings |
   | `WAYPOINT_APNS_KEY` | The `.p8` file named in `WAYPOINT_APNS_KEY_FILE`: paste its whole text |
   | `WAYPOINT_MAPKIT_KEY` | The `.p8` file named in `WAYPOINT_MAPKIT_KEY_FILE`: paste its whole text |

   Settings no longer takes the two flight status keys. One saved there earlier keeps working until you add its variable, but Settings can’t show it, so copy it from where you got it (FlightAware or RapidAPI). When Waypoint starts with the variable, it deletes the saved copy and says so in the log. Backups you made before still hold that copy, encrypted. Use these names, not `RAPIDAPI_KEY`, which Waypoint no longer reads.
5. Remove the old variables from `.env`, delete the `WAYPOINT_SECRET_KEY`, `DATABASE_URL` and `OIDC_CLIENT_SECRET` lines under `waypoint` in `docker-compose.yml`, and run `docker compose up -d` again. `POSTGRES_PASSWORD` stays in `.env` if you use the Compose file’s `db` service, which doesn’t read Infisical.

To go back, put the variables and the lines back and remove the mount. Put the flight status keys in `.env` too: Waypoint keeps no copy of them.

### When Infisical can’t be reached

Waypoint never starts without its secrets. It keeps trying, waiting up to a minute between tries, and starts by itself once Infisical answers. Until then nothing listens on its port, so after a few minutes Docker shows the container as unhealthy. A running Waypoint doesn’t need Infisical until its next restart.

| The log says | Look at |
|---|---|
| No usable answer from Infisical, or it didn’t answer within 30 s | Whether Infisical is running, `INFISICAL_DOMAIN`, that the container can reach it, and that [its certificate is trusted](#https-or-http) |
| answered with a redirect | `INFISICAL_DOMAIN`: it must be the address the redirect leads to, usually the `https://` one |
| answered the sign-in with HTTP 401 or 403 | The client id and secret in the credential file. After changing it, run `docker compose up -d --force-recreate waypoint` |
| answered the request for secrets with HTTP 403 or 404 | `INFISICAL_PROJECT_ID`, the environment, the path, what the machine identity may read, and that Infisical is v0.158.3 or newer |
| has no secrets to use | The environment and the path |
| Waypoint didn’t start | The rest of that line: a setting or a file to correct. Waypoint stops; if Docker starts it again, it says the same until you do |

Waypoint also refuses to start when `DATABASE_URL` is in neither Infisical nor the container’s variables, or when `WAYPOINT_SECRET_KEY` is in neither and there is no `secret.key` in the data folder, because it would otherwise make a new key.

### Running commands

`docker compose run` fetches the secrets by itself. `docker compose exec` starts a command beside the running app, without them, so put `python with_secrets.py` in front:

```bash
docker compose exec waypoint python with_secrets.py python run.py backup /data/backup.json.gz
```

## Everyday

- **Update:** `docker compose pull && docker compose up -d`, or let Watchtower do it. If you pinned a version, change the tag first. Database changes apply when the new version starts; take a backup first if you like to be careful.
- **Stop:** `docker compose down`. Data stays in the `postgres` volume and `./data` (`docker compose down -v` would delete the volume).
- **Back up:** Settings → Backup & import → **Download backup**, or `run.py backup` (with `DATABASE_URL` set; [with Infisical](#running-commands), through `with_secrets.py`).
- **Health check:** `<WAYPOINT_PUBLIC_URL>/healthz` answers without signing in.

## Errors and logs

Waypoint sends nothing about itself anywhere: there is no error-reporting or analytics service. Its log (`docker logs waypoint`) has a line per request, with the path but never the query string, and the details of any error. An error the app shows carries a reference such as `reference 1a2b3c4d`; search the log for it. Credentials, query strings and the values a database error would quote are blanked.
