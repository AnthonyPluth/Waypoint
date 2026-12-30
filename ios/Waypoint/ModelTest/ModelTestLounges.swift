#if MODEL_TEST
import Foundation

extension ModelTestCases {
    static let lounges: [ModelTestCase] = [
        page("lounges-den", "Two lounges, one with no programme", airport: "DEN", """
            Lounges at Denver International Airport (DEN)

            Summit Room
            Concourse B, after security, one level up near gate B32. Open daily 5:00 AM - 10:00 PM. Entry with Priority Pass or for $45 at the desk. \
            Showers, hot food, mountain view.

            Aspen Air Club
            Concourse A, after security, across from gate A41. Open daily 6:00 AM - 8:30 PM. Only for Aspen Air business class passengers and Aspen \
            Air Club annual members. No lounge programme or credit card is accepted here.

            Was this page helpful? Tell us at feedback@example.com.
            """, [
            lounge("Summit Room", terminal: "Concourse B", side: "airside", gates: ["B32"], networks: ["Priority Pass"], hours: "05:00-22:00"),
            lounge("Aspen Air Club", terminal: "Concourse A", side: "airside", gates: ["A41"], hours: "06:00-20:30"),
        ]),
        page("lounges-sea", "One lounge before security", airport: "SEA", """
            Where to wait at Seattle-Tacoma (SEA): a traveler's guide

            Last checked in autumn 2026. Hours change around holidays.

            If you have time to spare, SEA has two good places to sit down with a coffee. Which one suits you depends on whether you have been \
            through security yet.

            THE FERRY HOUSE - before security
            The Ferry House is in the Main Terminal, on the public side, so you can use it without a boarding pass and wait there with family. You \
            can't see the runways, but it is quiet. Hours are 4:30 am to 11 pm. It takes Priority Pass, and anyone can pay at the door. Leave at \
            least 30 minutes for security afterwards.

            EVERGREEN LOUNGE - past security
            The Evergreen Lounge is in Concourse N, past security, two doors from gate N11. It opens at 5 am and closes at 9 pm. Entry is for Delta \
            Sky Club members and for travelers in long-haul business class. Guests cost extra. Wi-Fi was fast when we visited.

            GETTING AROUND
            The train between the concourses runs every two minutes. All concourses are connected past security.
            """, [
            lounge("The Ferry House", terminal: "Main Terminal", side: "landside", networks: ["Priority Pass"], hours: "04:30-23:00"),
            lounge("Evergreen Lounge", terminal: "Concourse N", side: "airside", gates: ["N11"], networks: ["Delta Sky Club"], hours: "05:00-21:00"),
        ]),
        page("lounges-ord", "A lounge at another airport", airport: "ORD", """
            Chicago airport lounges, compared

            Chicago O'Hare (ORD)

            - Prairie Lounge, Terminal 1. Past security near gate B8. Open 05:15 to 21:45. For United Club members and one guest.
            - Lakeshore Room, Terminal 3. Past security near gate H6. Open 05:00 to 22:30. For Admirals Club members.

            Chicago Midway (MDW)

            - Canal Street Lounge, Concourse A. Past security near gate A4. Open 06:00 to 20:00. Takes Priority Pass.

            O'Hare and Midway are about 90 minutes apart by train, so check your ticket before you set out.
            """, [
            lounge("Prairie Lounge", terminal: "Terminal 1", side: "airside", gates: ["B8"], networks: ["United Club"], hours: "05:15-21:45"),
            lounge("Lakeshore Room", terminal: "Terminal 3", side: "airside", gates: ["H6"], networks: ["Admirals Club"], hours: "05:00-22:30"),
        ]),
        page("lounges-dfw", "One programme's list with an outsider on it", airport: "DFW", """
            Priority Pass at Dallas/Fort Worth (DFW): what members get

            Home > Lounges > USA > Texas > DFW

            Priority Pass members can use two lounges at DFW. Bring your card or the app and a boarding pass for the same day. The stay is limited to \
            3 hours.

            1. Lone Star Retreat
               Terminal D, airside, by gate D22
               05:30 - 23:00
               Two guests free of charge

            2. Bluebonnet Room
               Terminal B, airside, by gate B12
               06:00 - 21:00
               Entry may be refused when the lounge is full

            Other lounges at DFW
            You may also walk past the Mesquite Club in Terminal A (airside, by gate A25, 05:00 - 22:00). It is not part of Priority Pass: it admits \
            Admirals Club members only.

            Frequently asked questions
            Can I use a Priority Pass lounge on arrival? Yes, while you are still past security.
            Is there a dress code? No.
            """, [
            lounge("Lone Star Retreat", terminal: "Terminal D", side: "airside", gates: ["D22"], networks: ["Priority Pass"], hours: "05:30-23:00"),
            lounge("Bluebonnet Room", terminal: "Terminal B", side: "airside", gates: ["B12"], networks: ["Priority Pass"], hours: "06:00-21:00"),
            lounge("Mesquite Club", terminal: "Terminal A", side: "airside", gates: ["A25"], networks: ["Admirals Club"], hours: "05:00-22:00"),
        ]),
        page("lounges-bos", "Five lounges between travelers' reviews", airport: "BOS", bostonPage, [
            lounge("Beacon Loft", terminal: "Terminal A", side: "airside", gates: ["A12"], networks: ["Delta Sky Club"], hours: "05:00-20:30"),
            lounge("Commons Room", terminal: "Terminal B", side: "airside", gates: ["B20"], networks: ["Admirals Club"], hours: "04:45-21:00"),
            lounge("Back Bay Retreat", terminal: "Terminal C", side: "airside", gates: ["C19"], networks: ["Priority Pass", "Capital One Lounge"],
                   hours: "06:00-22:00"),
            lounge("Harbor Light Lounge", terminal: "Terminal E", side: "airside", gates: ["E8"], networks: ["Priority Pass"], hours: "07:00-23:30"),
            lounge("Tea Wharf Lounge", terminal: "Terminal E", side: "landside", hours: "08:00-19:00"),
        ]),
    ]

    private static let bostonLounges = [
        "BEACON LOFT, Terminal A. Past security by gate A12. Open 5:00 AM to 8:30 PM. For Delta Sky Club members and their guests.",
        "COMMONS ROOM, Terminal B. Past security by gate B20. Open 4:45 AM to 9:00 PM. For Admirals Club members. Doesn't take Priority Pass.",
        "BACK BAY RETREAT, Terminal C. Past security by gate C19. Open 6:00 AM to 10:00 PM. Takes Priority Pass and Capital One Lounge members.",
        "HARBOR LIGHT LOUNGE, Terminal E. Past security by gate E8. Open 7:00 AM to 11:30 PM. Takes Priority Pass.",
        "TEA WHARF LOUNGE, Terminal E. In the arrivals hall, before security. Open 8:00 AM to 7:00 PM. Pay at the door; it takes no membership or card "
            + "programme.",
    ]

    private static let reviews = [
        "The soup was better than the sandwiches, and somebody topped up the coffee before I had to ask.",
        "Busy in the late afternoon. We found two chairs by the window after a short wait and stayed until boarding.",
        "Clean showers, slow Wi-Fi. I would come back for a long layover but not for a quick stop.",
        "The staff at the desk were kind to my children and found them crayons, which I had not expected.",
        "Smaller than the photos make it look. The seats have sockets, though not all of them work.",
        "I liked the quiet corner at the back. Bring headphones, because the television is always on.",
        "Breakfast was eggs, fruit and very good bread. By noon most of it was gone.",
        "A fair place to work for an hour. The tables are the right height and the light is good.",
    ]

    /// A long page: five lounges, each followed by made-up reviews.
    static let bostonPage: String = {
        let opening = "Every lounge at Boston Logan (BOS), with reviews from travelers\n\nThe terminals at Logan are not all connected past security."
        let sections = bostonLounges.enumerated().map { place, lounge in
            let said = (0..<16).map { "Review \($0 + 1): \(reviews[($0 + place * 3) % reviews.count])" }
            return ([lounge] + said).joined(separator: "\n")
        }
        return ([opening] + sections).joined(separator: "\n\n")
    }()
}
#endif
