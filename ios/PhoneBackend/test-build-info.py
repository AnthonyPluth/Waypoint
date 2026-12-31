import plistlib
import sys
from pathlib import Path

ITEM = {"UIApplicationShortcutItemType": "PhoneBackend", "UIApplicationShortcutItemTitle": "On this iPhone", "UIApplicationShortcutItemIconSymbolName": "iphone"}
ENCRYPTION = "ITSAppUsesNonExemptEncryption"


def for_the_test_build(info: dict) -> dict:
    kept = {key: value for key, value in info.items() if key != ENCRYPTION}
    items = kept["UIApplicationShortcutItems"]
    if ITEM["UIApplicationShortcutItemType"] in [each["UIApplicationShortcutItemType"] for each in items]:
        sys.exit("The menu item is already in Info.plist.")
    return {**kept, "UIApplicationShortcutItems": [*items, ITEM]}


def main() -> None:
    path = Path(sys.argv[1])
    path.write_bytes(plistlib.dumps(for_the_test_build(plistlib.loads(path.read_bytes())), sort_keys=False))


if __name__ == "__main__":
    main()
