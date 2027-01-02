import re
import unittest
from pathlib import Path

IOS = Path(__file__).resolve().parent.parent / "ios"
READER = IOS / "Waypoint" / "FlightStatusReader.swift"
PUBLISHER = IOS / "Waypoint" / "WidgetFlights.swift"
STATE = IOS / "Shared" / "FlightActivityState.swift"
NETWORK = re.compile(r"\b(URLSession|ServerClient|ServerAPI|URLRequest|NWConnection|WKWebView)\b")
LOGGING = re.compile(r"\b(os_log|Logger|NSLog|OSLog)\b|\bprint\s*\(|\bdebugPrint\s*\(|\bdump\s*\(")
KEPT = re.compile(r"\b(OfflineStore|WidgetSnapshotStore|UserDefaults|FileManager|Keychain)\b|\.write\(")
LIVE = re.compile(r"\b(FlightStatusReport|FlightLiveDetail|FlightActivityState)\b")


def code(path: Path) -> str:
    return "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("///"))


def swift_files(folder: Path) -> list[Path]:
    return sorted(folder.rglob("*.swift"))


def fields(source: str, name: str) -> list[str]:
    body = re.search(rf"^struct {name}\b[^{{]*\{{(.*?)^\}}", source, re.S | re.M)
    assert body
    return re.findall(r"^    (?:let|var) (\w+): [^{\n]*$", body.group(1), re.M)


class FlightActivityTests(unittest.TestCase):
    def test_one_file_asks_the_server_for_the_live_status_with_a_get_and_no_body(self):
        asking = [p.name for p in swift_files(IOS / "Waypoint") if p.parent.name != "PhoneBackend" and '"api/flight-status"' in code(p)]
        self.assertEqual(asking, [READER.name])
        text = code(READER)
        self.assertEqual(text.count("api/"), 1)
        self.assertNotRegex(text, r"httpBody|httpMethod|URLSession")
        self.assertEqual(len(re.findall(r"URLRequest\(url:", text)), 1)

    def test_the_server_is_asked_only_for_a_flight_inside_the_window_with_the_switch_on(self):
        text = code(PUBLISHER)
        self.assertEqual(len(re.findall(r"statuses\.read\(", text)), 1)
        refresh = text[text.index("func refreshActivity") :]
        self.assertLess(refresh.index("activitySettings.isOn"), refresh.index("statuses.read("))
        self.assertRegex(refresh, r"if near\.isEmpty \{\s+reports = \[:\]\s+\} else \{\s+reports = await statuses\.read\(server: server\)")

    def test_the_live_status_is_never_kept_or_logged(self):
        for path in (READER, STATE, IOS / "Shared" / "FlightActivityAttributes.swift", IOS / "WaypointWidgets" / "FlightLiveActivity.swift"):
            self.assertIsNone(KEPT.search(code(path)), path.name)
        for path in swift_files(IOS / "Waypoint") + swift_files(IOS / "Shared") + swift_files(IOS / "WaypointWidgets"):
            if LIVE.search(code(path)):
                self.assertIsNone(LOGGING.search(code(path)), f"{path.name} writes a log line")

    def test_the_file_the_widget_reads_holds_only_the_booked_flight(self):
        text = code(IOS / "Shared" / "WidgetFlight.swift")
        self.assertEqual(fields(text, "WidgetFlight"), ["id", "tripId", "flightNumber", "fromCode", "toCode", "fromCity", "toCity", "departs",
                                                        "arrives", "departTime", "arriveTime", "departZone", "arriveZone"])
        self.assertIsNone(LIVE.search(text))
        for name in ("WidgetSnapshotStore.swift", "FlightTimeline.swift"):
            self.assertNotRegex(code(IOS / "Shared" / name), r"\b(terminal|gate|baggage)\b", name)

    def test_the_lock_screen_holds_exactly_the_fields_the_docs_say(self):
        state = code(STATE)
        self.assertEqual(fields(state, "FlightActivityState"), ["departs", "arrives", "departTime", "arriveTime", "departZone", "arriveZone", "live",
                                                                "lastExpected"])
        self.assertEqual(fields(state, "FlightLiveDetail"), ["state", "asOf", "place", "seenByPhone", "bookedTimes"])
        fixed = code(IOS / "Shared" / "FlightActivityAttributes.swift")
        self.assertEqual(fields(fixed, "FlightActivityAttributes"), ["flightId", "tripId", "title", "fromCode", "toCode", "fromCity", "toCity"])
        report = fields(code(READER), "FlightStatusReport")
        for private in ("confirmation", "seat", "loyalty", "travel", "person", "name"):
            self.assertFalse([name for name in report if private in name.lower()], private)

    def test_the_widget_extension_makes_no_request(self):
        for path in swift_files(IOS / "WaypointWidgets") + swift_files(IOS / "Shared"):
            self.assertIsNone(NETWORK.search(code(path)), f"{path.name} names a network type")


if __name__ == "__main__":
    unittest.main()
