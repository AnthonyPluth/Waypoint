from __future__ import annotations

import argparse
import plistlib
import re
import struct
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

ARM64 = 0x0100000C
ONE_64_BIT, SEVERAL = b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"
MACH_O = {ONE_64_BIT, SEVERAL, b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbf"}
SYMTAB, LOAD, ID, SIGNATURE, BUILD_VERSION = 0x2, 0xC, 0xD, 0x1D, 0x32
PLATFORMS = {1: "macOS", 2: "iOS", 6: "Mac Catalyst", 7: "the iOS simulator"}
KINDS = {2: "a program", 6: "a dynamic library", 8: "a bundle"}
LOOSE = {".so", ".dylib", ".a", ".o", ".pyd"}
VERSION = re.compile(r"\d+(\.\d+){0,2}")
IDENTIFIER = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
MANIFEST = "PrivacyInfo.xcprivacy"
CATEGORY = "NSPrivacyAccessedAPICategory"
ATTRIBUTES = {"getattrlist", "fgetattrlist", "getattrlistat"}
REQUIRED_REASON_APIS = {
    "FileTimestamp": {"stat", "fstat", "fstatat", "lstat", "getattrlistbulk"},
    "SystemBootTime": {"mach_absolute_time"},
    "DiskSpace": {"statfs", "statvfs", "fstatfs", "fstatvfs"},
}
WITH_OPENSSL = {"_hashlib", "_ssl"}
FEWEST_MODULES = 40


@dataclass
class Binary:
    machine: int = 0
    kind: int = 0
    platform: int | None = None
    oldest: str = ""
    signed: bool = False
    loads: list[str] = field(default_factory=list)
    imports: set[str] = field(default_factory=set)


def version(packed: int) -> str:
    return f"{packed >> 16}.{packed >> 8 & 0xFF}" + (f".{packed & 0xFF}" if packed & 0xFF else "")


def numbers(text: str) -> list[int]:
    return [int(part) for part in [*text.split("."), "0", "0"][:3]] if VERSION.fullmatch(text) else []


def text_at(raw: bytes, start: int) -> str:
    return raw[start : raw.index(b"\0", start)].decode("utf-8", "replace")


def undefined(raw: bytes, symbols: int, count: int, strings: int) -> Iterator[str]:
    for at in range(symbols, symbols + 16 * count, 16):
        name, kind = struct.unpack_from("<IB", raw, at)
        if kind & 0xE0 == 0 and kind & 0x0E == 0 and kind & 1:
            yield text_at(raw, strings + name).removeprefix("_").split("$")[0]


def read(path: Path) -> Binary | None:
    with path.open("rb") as file:
        if file.read(4) not in MACH_O:
            return None
    raw = path.read_bytes()
    if raw[:4] == SEVERAL and struct.unpack_from(">I", raw, 4)[0] == 1:
        start, size = struct.unpack_from(">II", raw, 16)
        raw = raw[start : start + size]
    if raw[:4] != ONE_64_BIT:
        return Binary()
    found = Binary(machine=struct.unpack_from("<I", raw, 4)[0], kind=struct.unpack_from("<I", raw, 12)[0])
    at = 32
    for _ in range(struct.unpack_from("<I", raw, 16)[0]):
        command, size = struct.unpack_from("<II", raw, at)
        if command == BUILD_VERSION:
            found.platform, oldest = struct.unpack_from("<II", raw, at + 8)
            found.oldest = version(oldest)
        elif command == LOAD:
            found.loads.append(text_at(raw, at + struct.unpack_from("<I", raw, at + 8)[0]))
        elif command == SIGNATURE:
            found.signed = True
        elif command == SYMTAB:
            symbols, count, strings = struct.unpack_from("<III", raw, at + 8)
            found.imports = set(undefined(raw, symbols, count, strings))
        at += size
    return found


def plist(path: Path) -> dict:
    try:
        value = plistlib.loads(path.read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}
    return value if isinstance(value, dict) else {}


def undeclared(binary: Binary, manifest: dict) -> list[str]:
    declared = {each.get("NSPrivacyAccessedAPIType"): each.get("NSPrivacyAccessedAPITypeReasons") for each in manifest.get("NSPrivacyAccessedAPITypes", [])}
    missing = [f"{', '.join(sorted(binary.imports & names))} ({kind})" for kind, names in REQUIRED_REASON_APIS.items()
               if binary.imports & names and not declared.get(CATEGORY + kind)]
    if binary.imports & ATTRIBUTES and not any(declared.get(CATEGORY + kind) for kind in ("FileTimestamp", "DiskSpace")):
        missing.append(", ".join(sorted(binary.imports & ATTRIBUTES)))
    return missing


class Check:
    def __init__(self, app: Path, signed: bool):
        self.app, self.signed = app, signed
        self.problems: list[str] = []
        self.frameworks = sorted(each for each in (app / "Frameworks").glob("*.framework") if each.is_dir())
        self.bundles = [app, *sorted(app.glob("PlugIns/*.appex")), *self.frameworks]
        self.binaries: dict[Path, Binary] = {}

    def say(self, path: Path, problem: str) -> None:
        self.problems.append(f"{path.relative_to(self.app.parent)}: {problem}")

    def run(self) -> list[str]:
        self.files()
        for bundle in self.bundles:
            self.bundle(bundle)
        self.identifiers()
        self.python()
        return self.problems

    def files(self) -> None:
        executables = {bundle / str(plist(bundle / "Info.plist").get("CFBundleExecutable", "")) for bundle in self.bundles}
        for path in sorted(self.app.rglob("*")):
            if path.is_symlink():
                self.say(path, "is a link")
            if path.is_symlink() or not path.is_file():
                continue
            apples = path.parent == self.app / "Frameworks" and re.fullmatch(r"libswift\w+\.dylib", path.name)
            found = read(path)
            if apples:
                continue
            if path.suffix in LOOSE or (found and path not in executables):
                self.say(path, "is compiled code outside a framework, an extension or the app itself")
            if found:
                self.binaries[path] = found
        for path in self.app.rglob("*.framework"):
            if path.parent != self.app / "Frameworks":
                self.say(path, "is a framework outside the app's own Frameworks folder")

    def bundle(self, bundle: Path) -> None:
        info = plist(bundle / "Info.plist")
        if not info:
            return self.say(bundle, "has no Info.plist that can be read")
        for key in ("CFBundleShortVersionString", "CFBundleVersion", "MinimumOSVersion"):
            if not VERSION.fullmatch(str(info.get(key, ""))):
                self.say(bundle, f"its {key} is {info.get(key)!r}")
        if not IDENTIFIER.fullmatch(str(info.get("CFBundleIdentifier", ""))):
            self.say(bundle, f"its CFBundleIdentifier is {info.get('CFBundleIdentifier')!r}")
        kind = {".app": "APPL", ".appex": "XPC!", ".framework": "FMWK"}[bundle.suffix]
        if info.get("CFBundlePackageType") != kind:
            self.say(bundle, f"its CFBundlePackageType is {info.get('CFBundlePackageType')!r}, not {kind}")
        if info.get("CFBundleSupportedPlatforms") != ["iPhoneOS"]:
            self.say(bundle, f"its CFBundleSupportedPlatforms is {info.get('CFBundleSupportedPlatforms')!r}")
        binary = self.binaries.get(bundle / str(info.get("CFBundleExecutable", "")))
        if binary is None:
            return self.say(bundle, f"its program, {info.get('CFBundleExecutable')!r}, is not in it")
        self.binary(bundle, binary, str(info.get("MinimumOSVersion", "")))

    def binary(self, bundle: Path, binary: Binary, oldest: str) -> None:
        if binary.machine != ARM64:
            return self.say(bundle, "is not for arm64 alone")
        if binary.platform != 2:
            self.say(bundle, f"is built for {PLATFORMS.get(binary.platform or 0, 'an unknown system')}, not iOS")
        expected = 6 if bundle.suffix == ".framework" else 2
        if binary.kind != expected:
            self.say(bundle, f"is {KINDS.get(binary.kind, 'an unknown kind of file')}, not {KINDS[expected]}")
        if numbers(binary.oldest) != numbers(oldest):
            self.say(bundle, f"was built for iOS {binary.oldest or 'unknown'} and later, but its Info.plist says {oldest or 'nothing'}")
        if bundle.suffix == ".framework" and numbers(oldest) > numbers(str(plist(self.app / "Info.plist").get("MinimumOSVersion", ""))):
            self.say(bundle, "needs a newer iOS than the app does")
        for name in binary.loads:
            here, inside = name.partition("/")[::2]
            if here == "@rpath" and not inside.startswith("libswift") and not (self.app / "Frameworks" / inside).is_file():
                self.say(bundle, f"needs {inside}, which is not in Frameworks")
        for missing in undeclared(binary, plist(bundle / MANIFEST)):
            self.say(bundle, f"uses {missing} without a reason in a privacy manifest of its own")
        if self.signed and not (binary.signed and (bundle / "_CodeSignature/CodeResources").is_file()):
            self.say(bundle, "is not signed")

    def identifiers(self) -> None:
        seen: dict[str, Path] = {}
        for bundle in self.bundles:
            name = str(plist(bundle / "Info.plist").get("CFBundleIdentifier", "")).lower()
            if name in seen:
                self.say(bundle, f"has the same CFBundleIdentifier as {seen[name].name}")
            seen[name] = bundle

    def python(self) -> None:
        for wanted in ("Frameworks/Python.framework/Python", "python/lib/python3.14/os.py", "backend/waypoint/server/phone.py", "backend/waypoint/static/app/index.html", "backend/packages/sqlalchemy/__init__.py"):
            if not (self.app / wanted).is_file():
                self.say(self.app / wanted, "is missing, so the backend can't run")
        places = sorted(self.app.rglob("*.fwork"))
        if len(places) < FEWEST_MODULES:
            self.say(self.app, f"has {len(places)} of Python's compiled modules, not {FEWEST_MODULES} or more")
        for place in places:
            library = self.app / place.read_text(encoding="utf-8").strip()
            back = library.with_name(library.name + ".origin")
            if not library.is_file() or not back.is_file() or self.app / back.read_text(encoding="utf-8").strip() != place:
                self.say(place, "and its framework don't name each other")
        for name in sorted(WITH_OPENSSL):
            framework = self.app / "Frameworks" / f"{name}.framework"
            if not (framework / MANIFEST).is_file():
                self.say(framework, "contains OpenSSL, which needs a privacy manifest")


def main() -> None:
    options = argparse.ArgumentParser(description="Looks through a build of the iPhone app with Python in it for what App Store Connect refuses.")
    options.add_argument("app", type=Path)
    options.add_argument("--signed", action="store_true", help="also require a signature on the app, its extensions and every framework")
    chosen = options.parse_args()
    check = Check(chosen.app.resolve(), chosen.signed)
    problems = check.run()
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        sys.exit(f"{len(problems)} things in {check.app.name} that App Store Connect refuses or that stop the backend.")
    print(f"{check.app.name}: {len(check.frameworks)} frameworks and {len(check.binaries)} programs and libraries checked, nothing wrong.")


if __name__ == "__main__":
    main()
