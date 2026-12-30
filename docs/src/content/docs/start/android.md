---
title: Android app
description: What the Waypoint Android app does, how it signs in to your server, what it keeps on the phone and what isn’t in it yet.
sidebar:
  order: 21
---

The Waypoint Android app is a small shell around your own Waypoint: you type its address, sign in, and the app shows it. It needs Android 8 or later and an up-to-date Android System WebView.

:::note
This is a first version, and it isn’t on Google Play. Each change to it builds a debug app you can put on your own phone (see [Getting the app](#getting-the-app)).
:::

## Connecting

Type the address of the Waypoint you or someone you know runs. `https://` is assumed when you leave it out.

A plain `http://` address works only on a home network: `localhost`, a private address such as `192.168.1.20`, a name ending in `.local`, or a name with no dot in it such as `http://nas:8000`. Anywhere else the app refuses it and says so, because your sign-in would travel unencrypted.

The app trusts the certificates Android ships with. A server whose certificate comes from an authority you added to the phone yourself doesn’t work yet.

## Signing in

The app opens your server’s `/oauth/authorize` page in the phone’s browser, never in the app’s own web view. Where the browser can do it, the tab is private: it doesn’t share the browser’s logins, so you sign in to your OpenID Connect provider each time you sign in to the app, as on the [iPhone](/Waypoint/start/ios/#signing-in). You then see **Waypoint for Android wants to connect to Waypoint** with **Allow** and **Deny**. Allowing sends you back to the app with a one-time code, which the app swaps for a token using PKCE. The app drops a reply that isn’t the answer to the sign-in it started, or that it has already used.

This needs `WAYPOINT_PUBLIC_URL` set, the same as [connecting an assistant](/Waypoint/start/mcp/). A Waypoint with no sign-in of its own (`OIDC_ISSUER` unset) needs no sign-in at all; the app just opens it.

The app is a client of its own on the server, separate from the iPhone app’s: neither can use the other’s codes or tokens, and signing out of one leaves the other signed in. What its token reaches is the same as [the iPhone app’s](/Waypoint/start/ios/#what-the-app-can-reach): the web app’s `/api/` routes, as you, and never `/mcp`.

## What it keeps on the phone

- **Your sign-in**, encrypted with a key that Android’s Keystore holds and never gives out. If the phone can’t read it for a moment, the app says so and offers **Try again**; it doesn’t sign you out.
- **The web view’s own data** for your server: a session cookie that lasts a day, and what the web app keeps in any browser.

Neither is part of an Android backup or a move to a new phone, and signing out deletes both. Files you save from the app (the Year in Review image, a photo’s original, a backup) go where you choose in Android’s own file dialog, and stay there.

The app keeps no saved trips. The web app’s own [offline access](/Waypoint/start/offline/) needs a passkey, which Android’s web view doesn’t offer it, so **Settings → Offline & notifications** says it isn’t available on this device. With no connection the app says that it can’t reach your server and offers **Try again**.

## What it connects to

The app itself connects only to the server you typed in. It asks Android for one permission, the internet, and holds no analytics or error reporting; it also turns off the usage reports and Safe Browsing checks that Android’s web view can send to Google.

Three things are worth knowing:

- Signing in happens in your phone’s browser, which has settings and a privacy policy of its own, and at your OpenID Connect provider.
- The page your server sends can load Apple’s map script, if whoever runs the server turned [maps](/Waypoint/reference/configuration/) on. That is the same as in any browser.
- A link to another site opens in your browser or that site’s app, not in Waypoint. Connecting a Gmail account is one of these: Google’s page and the reply open in the browser, so you need to be signed in to Waypoint there too.

## Signing out

You are signed out when you choose **Sign out** in Settings, when you [delete your account](/Waypoint/start/people/#deleting-your-account), when the server ends your sign-in, and when you choose **Use another Waypoint** on the page that says the app can’t reach your server. The app deletes what it kept and tells the server to end the sign-in; if it can’t reach the server, it tells it the next time you open the app.

There is no way yet to end a lost phone’s sign-in from another device; the [iPhone app](/Waypoint/start/ios/#ending-it) has none either. It ends when you can no longer sign in to Waypoint, or after 90 days in which the app isn’t opened.

## Getting the app

There is no download page yet. The **Android** workflow on GitHub builds a debug app for every change to `android/` and keeps it for two weeks: open a run under **Actions → Android** and download **waypoint-android-debug**. It is signed with a key made for that run, so Android won’t install one over another: remove the old one first. To build it yourself, see [`android/README.md`](https://github.com/AnthonyPluth/Waypoint/blob/main/android/README.md).

## Not in this version

Saved trips for offline use, notifications, home screen widgets, sharing to Review, and arrival and lounge alerts. For reminders on Android, use [ntfy](/Waypoint/start/reminders/).
