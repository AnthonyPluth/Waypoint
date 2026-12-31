import json
import sys
from pathlib import Path


def main():
    folder = Path(sys.argv[1])
    manifest = folder / "manifest.json"
    if not manifest.exists():
        return
    for test in json.loads(manifest.read_text(encoding="utf-8")):
        for each in test.get("attachments", []):
            exported = folder / each["exportedFileName"]
            if exported.exists():
                exported.rename(folder / Path(each.get("suggestedHumanReadableName", exported.name)).name)


if __name__ == "__main__":
    main()
