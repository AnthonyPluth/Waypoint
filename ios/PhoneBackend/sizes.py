import io
import os
import sys
import zipfile


def files(app):
    return [os.path.join(folder, name) for folder, _, names in os.walk(app) for name in names if not os.path.islink(os.path.join(folder, name))]


def part(app, path):
    first, *rest = os.path.relpath(path, app).split(os.sep)
    if first == "python":
        return "Python's library"
    if first == "backend":
        return "the packages" if rest[0] == "packages" else "Waypoint's backend and web app"
    if first == "Frameworks" and (rest[0] == "Python.framework" or os.path.exists(os.path.join(app, first, rest[0], rest[0].removesuffix(".framework") + ".origin"))):
        return "Python and its compiled modules"
    return "the app as it is today"


def packed(paths):
    whole = io.BytesIO()
    with zipfile.ZipFile(whole, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in paths:
            archive.write(path)
    return whole.tell()


def main():
    app = sys.argv[1]
    parts = {}
    for path in files(app):
        parts.setdefault(part(app, path), []).append(path)
    print("| Part of the app for a real iPhone | Files | Installed MB | Compressed MB |")
    print("| --- | --- | --- | --- |")
    for name, paths in [*sorted(parts.items()), ("all of it", files(app))]:
        print(f"| {name} | {len(paths)} | {sum(os.path.getsize(path) for path in paths) / 1e6:.1f} | {packed(paths) / 1e6:.1f} |")


if __name__ == "__main__":
    main()
