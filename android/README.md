# Waypoint for Android

A small native shell around the Waypoint web app. The person types the address of their own Waypoint; the app signs in to it in the phone's browser and shows the web app in a web view. What it does for the person using it is on the [Android app page](https://anthonypluth.github.io/Waypoint/start/android/).

**Status: a first version. `core`'s unit tests pass; the app has not been run on a phone, an emulator or against a real server as far as this repo shows.** The Android workflow (`.github/workflows/android.yml`) builds the app, runs the unit tests and Android's lint on every change to `android/`, and keeps the debug APK for 14 days as the artifact `waypoint-android-debug`. See [Not checked](#not-checked).

## Build

Needs JDK 21 and the Android SDK (platform 37).

```sh
cd android
./gradlew :app:assembleDebug       # app/build/outputs/apk/debug/app-debug.apk
./gradlew :core:test :app:lintDebug
./gradlew -p core test             # core alone: no Android SDK, nothing from Google's Maven
```

Each value in `gradle.properties` can be overridden on the command line, for example `-Pwaypoint.applicationId=org.example.waypoint`:

| Property | Default | Is |
| --- | --- | --- |
| `waypoint.applicationId` | `com.anthonypluth.waypoint` | the application id, a placeholder until the app is registered anywhere |
| `waypoint.versionCode` | `1` | the build number |
| `waypoint.versionName` | `0.1.0` | the version shown to people |

Every version is pinned in `gradle/libs.versions.toml`, and the Gradle wrapper by its SHA-256; Dependabot updates them, and the workflow checks the wrapper against the checksums Gradle publishes. `targetSdk` stays 36: an app that targets 37 needs the `ACCESS_LOCAL_NETWORK` permission, with a prompt, to reach a server on the home network.

There is no release build yet: no signing key, no Play Store listing. The debug key differs from run to run, so remove an older debug app before installing a newer one.

## What is here

Two modules. `core` is plain Kotlin with no Android in it and holds every decision, so its tests need no phone; `app` is the thin part that touches Android.

| `core` | Does |
| --- | --- |
| `AppClient.kt`, `Endpoints.kt`, `Forms.kt` | The client `wpc_waypoint_android`, its redirect `waypoint://auth`, the server's OAuth metadata (the issuer and every endpoint must be on the origin that was typed in) and form encoding. |
| `ServerAddress.kt`, `HomeNetwork.kt`, `Origin.kt` | The address the person types: `https` when left out, and plain `http` only for `localhost`, private and link-local IP addresses, `.local` names and names with no dot. |
| `Pkce.kt`, `PendingSignIn.kt` | PKCE (S256), `state`, and the check of the reply: right redirect, right `state`, right `iss`, used once. |
| `Http.kt`, `ServerApi.kt`, `ServerError.kt` | The only place that opens a connection: no redirects followed, a limit on size and time, no plain `http` away from home. The token exchange and refresh, the revoke and `POST /auth/app-session`. |
| `SealedStore.kt`, `SessionStore.kt` | The tokens as an AES-GCM file. A read says found, missing, unavailable for now (the app offers a retry) or unusable for good (signed out). Holds sign-ins that still have to be ended on their server. |
| `Session.kt`, `SingleFlight.kt`, `WebSession.kt` | One refresh at a time (refresh tokens rotate, and reuse ends the sign-in), the web session's cookie and when to renew it, and signing out. |
| `AppFlow.kt` | Which screen shows: connect, starting, the web app, signed out or an error. |
| `LinkPolicy.kt`, `PageMessage.kt`, `PageInsets.kt`, `SavedFile.kt` | Which addresses stay in the web view, the messages the page may send, when the web view handles the system bars itself, and safe names for saved files. |
| `resources/waypoint-page.js` | Runs in the page before its own scripts and reports a same-origin answer of 401. Its test is `frontend/src/lib/android-page.test.ts`, which runs it in Vitest. |

| `app` | Does |
| --- | --- |
| `WaypointApplication.kt` | Puts the pieces together. |
| `MainActivity.kt` | The screens (plain system look; a designed screen needs the owner's sign-off), the sign-in tab, the file chooser and the back button. |
| `SignInReturnActivity.kt` | Receives `waypoint://auth` when the browser has no Auth Tab, and hands it to `core`. |
| `Page.kt` | The web view: its settings, the listener, links, errors and system bars. |
| `WebData.kt` | Sets the web session's cookie, and clears the web view's cookies, storage, service workers and cache on sign-out. |
| `KeystoreKey.kt` | The AES-GCM key in the Android Keystore. |
| `Saver.kt` | Saves a file where the person says, in Android's own dialog. |

## The page and the app

`addWebMessageListener` gives the page one object, `window.waypointAndroid`, on the server's own origin only; the app ignores a message from any other origin or from a frame. The web side is `frontend/src/lib/offline-shell.ts`. The object is not `window.webkit.messageHandlers`, so the web app does not take the app for an iPhone one: it behaves as in a browser except for these two messages, each a JSON string.

| Message | Means | Reply |
| --- | --- | --- |
| `{ "type": "unauthorized", "status": 401, "path": "/api/…" }` | The server refused a request, the account was deleted or the person chose **Sign out**: the app signs out. | none |
| `{ "type": "save", "name": "…", "mime": "image/png", "data": "<base64>" }` | Save this picture (the Year in Review image, which the page makes itself). | `{ "type": "save", "outcome": "saved" \| "cancelled" \| "failed" }` |

A download the server offers (a backup, a photo's original) is fetched by the app from the same origin with the web view's cookie, and saved the same way.

## Security notes

- **The redirect is a custom scheme**, which another app on the phone could claim too. PKCE, `state`, `iss` and the single use of a reply mean a code it caught is worth nothing to it, and it can't push a sign-in of its own into this app. See [SECURITY.md](../SECURITY.md).
- **Plain `http`** is allowed in the manifest because Android's network config can't say "home addresses only"; `HomeNetwork.kt` says it instead, in one place, for the app's requests and the web view's.
- **Certificates** are Android's own list. One the person added to the phone is not trusted, and a certificate error is never bypassed.
- **Permissions:** the internet, and nothing else; the workflow fails if the built app asks for more.
- **Nothing is logged**, and nothing goes into a backup or a move to a new phone.
- `tests/test_android_app.py` holds what the server and the app must agree on, and these rules, from the sources.

## Known limits

- Connecting a Gmail account leaves the app: Google's page and its reply open in the browser, so the person has to be signed in to Waypoint there.
- The web app's own offline copy needs a passkey. From reading the code, the web view doesn't offer the page passkeys, so Settings says that offline access isn't available on the device. With no connection the app shows its error screen with **Try again**.
- A sign-in can't be ended from another device yet, as on the iPhone.

## Not checked

Written from the documentation and not seen working: the app on any phone or Android version, the Auth Tab and the Custom Tab it falls back to, the private sign-in tab, the page's `env(safe-area-inset-*)` with the keyboard open and closed on old and new web views, the file chooser with the web view's content access off, saving a file, what `deleteBrowsingData` removes, and TalkBack.

## Not in this version

- Home screen widgets
- Sharing to Review (a share target)
- The saved trips store for offline use
- Arrival and lounge alerts
- Push notifications (for reminders, [ntfy](https://anthonypluth.github.io/Waypoint/start/reminders/) works on Android)
- A signed release and Google Play
