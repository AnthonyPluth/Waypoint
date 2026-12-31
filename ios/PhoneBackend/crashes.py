import json
import sys
from pathlib import Path

FRAMES = 40


def told(report: str) -> list[str]:
    body = json.loads(report.split("\n", 1)[1])
    raised = body.get("exception", {})
    images = body.get("usedImages", [])
    number = body.get("faultingThread", 0)
    thread = body["threads"][number]
    lines = [f"{raised.get('type')} {raised.get('signal')} {raised.get('subtype', '')}", f"Thread {number}: {thread.get('name') or thread.get('queue') or 'unnamed'}"]
    for each in thread["frames"][:FRAMES]:
        image = images[each["imageIndex"]].get("name", "?") if each["imageIndex"] < len(images) else "?"
        place = f"{each['symbol']} + {each.get('symbolLocation', 0)}" if "symbol" in each else hex(each["imageOffset"])
        source = f" ({each['sourceFile']}:{each.get('sourceLine', 0)})" if "sourceFile" in each else ""
        lines.append(f"  {image}  {place}{source}")
    return lines


def main():
    for path in sorted(Path(sys.argv[1]).glob("Waypoint*.ips")):
        print(path.name)
        try:
            print("\n".join(told(path.read_text(encoding="utf-8"))))
        except (IndexError, KeyError, ValueError) as e:
            print(f"  could not be read: {type(e).__name__}")


if __name__ == "__main__":
    main()
