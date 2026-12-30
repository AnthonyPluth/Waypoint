package com.anthonypluth.waypoint.core

sealed class ServerError(message: String) : Exception(message) {
    val text: String = message

    class BadAddress : ServerError("That doesn’t look like a web address. Try something like https://waypoint.example.com.")

    class NotEncrypted : ServerError(
        "That address starts with http://, so your sign-in would travel unencrypted. The app allows that only on a home network. Use https://.",
    )

    class NotReachable(why: String) : ServerError("Couldn’t reach that address: $why.")

    class NotWaypoint : ServerError("That address answered, but it doesn’t look like Waypoint.")

    class NeedsPublicUrl : ServerError("This Waypoint can’t sign in apps yet. Set WAYPOINT_PUBLIC_URL on the server.")

    class SignInFailed(why: String) : ServerError("Sign-in didn’t finish: ${why.trimEnd('.')}.")

    class SignedOut : ServerError("You’ve been signed out of Waypoint. Sign in again.")

    class Unreadable : ServerError(
        "Waypoint can’t read your saved sign-in right now. Try again, or unlock your phone and reopen the app.",
    )

    class NotStored : ServerError("Waypoint couldn’t save your sign-in on this phone. Try again.")
}
