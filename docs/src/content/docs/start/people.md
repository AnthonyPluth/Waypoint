---
title: People and guests
description: Who travels with your household, how members and guests differ, and the names Waypoint matches bookings against.
sidebar:
  order: 3
---

The **People** page lists everyone who travels with your household. Every signed-in member sees all of it, so anyone can add or fix a name.

![People on a desktop: each household member with their loyalty and Known Traveler programs, numbers masked to the last four characters, and an Add a guest button](../../../assets/screenshots/people-desktop-hero.png)

## Members and guests

- **Members** are the people who sign in. Waypoint adds someone the first time they sign in, using the name their provider gives; later sign-ins don’t change it, so a corrected name stays corrected. You can edit a member’s names but not remove them; members can [delete their own account](#deleting-your-account).
- **Guests** have no login: children, grandparents, a friend who comes along. Any member can add, rename or remove a guest.

## Names

Each person has a **display name**, a **first name** and a **legal name**, the name on their ID and bookings. Under **Advanced matching** you can add **name aliases**, one per line: the ways an airline prints their name, such as `DOE/JANE MS`.

Waypoint matches a booking’s passengers against these names. When a name matches both a member and a guest, the booking goes to the member. When it matches two members, or two guests, Waypoint doesn’t guess and asks in Review.

## If you were already a guest

A booking whose passenger matches nobody is added as a guest. When that person later signs in they become a member of their own, and without a link between the two they would see none of those trips.

- If you have no trips and a guest’s name, legal name or an alias matches yours, Upcoming asks “Are you one of these?”. **This is me** links you to that guest; **None of these** hides the question.
- A guest on the People page has a **This is me** button too. You can only link a guest to yourself, never to someone else, and only once: after that the button goes away.

Linking moves everything on the guest to you: their trips and bookings, loyalty and Known Traveler numbers, and legal name and aliases, added to yours without repeats. You keep your own name and first name, and the guest is removed. If you both had a different number for the same program, both are kept and People says “Two numbers for …” so you can remove the wrong one.

Linking can’t be undone in Waypoint; restoring a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine) is the way back. Merging two members, or two guests, isn’t supported.

## Editing

**Add a guest** and the pencil beside a person open the name form; **Add loyalty or traveler number** opens the [membership](/Waypoint/start/loyalty/) form. What you type is held in the page only, never in the browser’s storage, so a loyalty number you discard is gone.

## Deleting your account

**Settings → Account → Delete account**, in a browser or in the iPhone app. Waypoint first shows what goes, naming the trips, and deletes nothing until you choose **Delete my account**. It can’t be undone, and it happens all at once or not at all: if something fails, nothing was deleted and Waypoint says so.

- **Everything that’s only yours is deleted:** your profile, your loyalty and Known Traveler numbers, your connected mailboxes with the emails, gate codes and Review items that came from them, the photo libraries you connected (one you connected for someone else too), what Waypoint kept of your photos and who could see them, your reminders and their devices, ntfy alerts and your calendar feed. You’re signed out on every device, the iPhone app included, and the assistants you connected stop working.
- **Trips no other member would see without you are deleted** with their bookings, cancelled ones too. That includes a trip another member sees only through a booking that’s yours alone. A guest on a trip doesn’t keep it, because guests don’t sign in. A member whose access has ended does. To keep a trip, add another member to it first.
- **Trips another member would still see stay for them, with you taken off:** off the trip’s people, off every booking with your seat, and as the person who booked it or got its confirmation. A name printed on a booking goes too when it can only be yours. A flight, train, cruise or other personal booking that was only yours is deleted; a stay, rental car or parking that named only you stays, for the people on the trip. On a trip you can’t see, only your name and seat are removed: no booking goes.
- **If you’re the only member, everything goes:** every trip, the guests and their numbers, Home, and the household’s settings, with an Ollama or SearXNG address that an earlier version saved. What stays is what the server needs to run, such as flight status limits and its notification key, and what is set in its environment, such as `WAYPOINT_OLLAMA_URL`. The next person to sign in starts with an empty Waypoint.

What isn’t changed:

- **Backups already made**, the ones you downloaded and the safety copies on the server. Whoever runs Waypoint can delete them. Restoring one brings back what was in it.
- **The account you sign in with**, at your household’s sign-in provider. If you’re still allowed in, signing in again makes a new, empty account.
- **What others wrote or received:** a trip’s name or a note someone typed, and an email about a shared booking in another member’s own mailbox.

Waypoint asks Google to end its access to your Gmail. If Google can’t be reached your account is deleted all the same, and Waypoint tells you to remove it at [myaccount.google.com/permissions](https://myaccount.google.com/permissions). The device you delete from is cleared of its [saved trips](/Waypoint/start/offline/#when-it-is-cleared) at once; your other devices are cleared the next time Waypoint opens on them with a connection.

There’s no account to delete when Waypoint runs without sign-in.

## In a backup

People are part of a [backup](/Waypoint/start/docker/#moving-your-data-from-another-machine) and come back as they were, each member still linked to their sign-in.
