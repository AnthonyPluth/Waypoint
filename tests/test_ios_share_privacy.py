import plistlib
import re
import unittest
from pathlib import Path

IOS = Path(__file__).resolve().parent.parent / "ios"
EXTENSION = sorted((IOS / "ShareExtension").glob("*.swift"))
SHARED = sorted((IOS / "Shared").glob("*.swift"))
NETWORK = re.compile(r"\b(URLSession|ServerClient|ServerAPI|URLRequest|NWConnection|WKWebView|CFNetwork)\b")
SECRETS = re.compile(r"\b(Keychain|SecItem\w*|kSecAttrAccessGroup|ServerSession|Tokens|accessToken|refreshToken|bearer|Bearer|UserDefaults)\b")
LOGGING = re.compile(r"\b(os_log|Logger|NSLog|OSLog)\b|\bprint\s*\(|\bdebugPrint\s*\(|\bdump\s*\(")


class ShareExtensionTests(unittest.TestCase):
    def test_the_extension_has_sources(self):
        self.assertTrue(EXTENSION)
        self.assertTrue(SHARED)

    def test_the_extension_and_what_it_shares_make_no_request(self):
        for path in (*EXTENSION, *SHARED):
            self.assertIsNone(NETWORK.search(path.read_text()), f"{path.name} names a network type")

    def test_the_extension_and_what_it_shares_hold_no_secret_and_log_nothing(self):
        for path in (*EXTENSION, *SHARED):
            text = path.read_text()
            self.assertIsNone(SECRETS.search(text), f"{path.name} names a sign-in or secret")
            self.assertIsNone(LOGGING.search(text), f"{path.name} writes a log line")

    def test_the_app_sends_a_shared_item_only_to_the_review_route(self):
        text = (IOS / "Waypoint" / "ShareDelivery.swift").read_text()
        self.assertEqual(re.findall(r'appendingPathComponent\("([^"]+)"\)', text), ["api/review/share"])
        self.assertNotIn("print(", text)

    def test_the_two_targets_share_one_app_group_and_nothing_else(self):
        for name in ("Waypoint", "ShareExtension"):
            entitlements = plistlib.loads((IOS / "Entitlements" / f"{name}.entitlements").read_bytes())
            self.assertEqual(entitlements, {"com.apple.security.application-groups": ["group.$(WAYPOINT_BUNDLE_ID)"]})
        for path in (IOS / "Waypoint" / "Info.plist", IOS / "ShareExtension" / "Info.plist"):
            self.assertEqual(plistlib.loads(path.read_bytes())["WaypointAppGroup"], "group.$(WAYPOINT_BUNDLE_ID)")

    def test_the_extension_asks_for_text_one_web_address_and_one_file_and_not_everything(self):
        info = plistlib.loads((IOS / "ShareExtension" / "Info.plist").read_bytes())["NSExtension"]
        self.assertEqual(info["NSExtensionPointIdentifier"], "com.apple.share-services")
        rule = info["NSExtensionAttributes"]["NSExtensionActivationRule"]
        self.assertIsInstance(rule, dict, "a TRUEPREDICATE rule is refused by App Store review")
        self.assertEqual(rule, {"NSExtensionActivationSupportsText": True, "NSExtensionActivationSupportsWebURLWithMaxCount": 1,
                                "NSExtensionActivationSupportsFileWithMaxCount": 1})

    def test_the_project_embeds_the_extension_and_gives_it_no_package(self):
        project = (IOS / "project.yml").read_text()
        extension = project[project.index("  WaypointShare:"):project.index("  WaypointTests:")]
        self.assertIn("type: app-extension", extension)
        self.assertNotIn("dependencies:", extension)
        self.assertNotIn("package:", extension)
        self.assertIn("PRODUCT_BUNDLE_IDENTIFIER: $(WAYPOINT_BUNDLE_ID).share", extension)
        app = project[:project.index("  WaypointShare:")]
        self.assertIn("- target: WaypointShare\n        embed: true", app)

    def test_the_server_reads_the_same_kinds_of_file_the_extension_takes(self):
        from waypoint.domain.mail import shared
        swift = (IOS / "Shared" / "ShareHandoff.swift").read_text()
        taken = set(re.search(r"fileTypes: Set<String> = \[([^\]]+)\]", swift)[1].replace('"', "").replace(" ", "").split(","))
        self.assertEqual(taken, {s.lstrip(".") for s in shared.FILE_TYPES})

    def test_every_extension_has_a_profile_in_the_testflight_workflow(self):
        project = (IOS / "project.yml").read_text()
        extensions = re.findall(r"^  (\w+):\n    type: app-extension\n(?:.*\n)*?        PRODUCT_BUNDLE_IDENTIFIER: \$\(WAYPOINT_BUNDLE_ID\)(\.\w+)", project, re.M)
        self.assertGreaterEqual(len(extensions), 2)
        workflow = (IOS.parent / ".github" / "workflows" / "ios-testflight.yml").read_text()
        for target, suffix in extensions:
            with self.subTest(target=target):
                self.assertIn(f'os.environ["WAYPOINT_BUNDLE_ID"] + "{suffix}"', workflow)
                variable = re.search(rf"^  {target}:\n(?:.*\n)*?        PROVISIONING_PROFILE_SPECIFIER: \$\((\w+)\)", project, re.M)
                self.assertIsNotNone(variable, f"{target} names no profile")
                self.assertIn(f'{variable[1]}="$', workflow)


if __name__ == "__main__":
    unittest.main()
