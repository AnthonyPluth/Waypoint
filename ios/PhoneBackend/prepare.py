import argparse
import hashlib
import importlib.util
import json
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BUILD = HERE / "build"
SUPPORT_URL = "https://github.com/beeware/Python-Apple-support/releases/download/3.14-b16/Python-3.14-iOS-support.b16.tar.gz"
SUPPORT_SHA256 = "6325ff19b7ec06d0d90b882903d24000ff6935f1e8936674a100c6115cca26f2"
UTILS_SHA256 = "9471ae1dc5ca4c8c5304e8f1cbbd5bc81ad1c057ed399a1557ac4c72b36ac898"
SLICES = {"ios-arm64": ["arm64"], "ios-arm64_x86_64-simulator": ["arm64", "x86_64"]}
UNUSED = ["ensurepip", "idlelib", "pydoc_data", "test", "tkinter", "turtle.py", "turtledemo", "venv"]
UNUSED_MODULES = re.compile(r"_test\w+|_ctypes_test|_xxtestfuzz|xx\w+")
ACCESSED = "NSPrivacyAccessedAPICategory"
FILES_IN_THE_APP = (f"{ACCESSED}FileTimestamp", "C617.1")
TIME_BETWEEN_EVENTS = (f"{ACCESSED}SystemBootTime", "35F9.1")
ROOM_FOR_THE_DATABASE = (f"{ACCESSED}DiskSpace", "E174.1")
PYTHONS_REASONS = [FILES_IN_THE_APP, TIME_BETWEEN_EVENTS, ROOM_FOR_THE_DATABASE]
MODULES_REASONS = {"_hashlib": [FILES_IN_THE_APP], "_ssl": [FILES_IN_THE_APP]}
PACKAGES = [
    "alembic", "anyio", "certifi", "h11", "h2", "hpack", "httpcore", "httpx", "hyperframe", "idna", "mako", "markupsafe",
    "pyjwt", "python-dateutil", "six", "sqlalchemy", "typing-extensions", "tzdata",
]


def size(path: Path) -> int:
    return sum(each.stat().st_size for each in path.rglob("*") if each.is_file() and not each.is_symlink())


def fetch_python(archive: Path) -> Path:
    if not archive.exists():
        with urllib.request.urlopen(SUPPORT_URL) as reply, archive.open("wb") as file:
            shutil.copyfileobj(reply, file)
    found = hashlib.sha256(archive.read_bytes()).hexdigest()
    if found != SUPPORT_SHA256:
        archive.unlink()
        sys.exit(f"{SUPPORT_URL} is not the file that was pinned: its SHA-256 is {found}.")
    with tarfile.open(archive) as tar:
        tar.extractall(BUILD, members=[each for each in tar if each.name.split("/")[0] == "Python.xcframework"], filter="tar")
    framework = BUILD / "Python.xcframework"
    found = hashlib.sha256((framework / "build/utils.sh").read_bytes()).hexdigest()
    if found != UTILS_SHA256:
        sys.exit(f"Python's utils.sh is not the one that was pinned: its SHA-256 is {found}. Change it here and in ios-testflight.yml.")
    return framework


def trim(framework: Path) -> list[str]:
    library = framework / "lib/python3.14"
    for name in UNUSED:
        path = library / name
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    kept: set[str] = set()
    for slice_name, machines in SLICES.items():
        for machine in machines:
            for module in (framework / slice_name / f"lib-{machine}/python3.14/lib-dynload").glob("*.so"):
                name = module.name.split(".")[0]
                if UNUSED_MODULES.fullmatch(name):
                    module.unlink()
                else:
                    kept.add(name)
    return sorted(kept)


def privacy_manifest(reasons: list[tuple[str, str]]) -> bytes:
    return plistlib.dumps({
        "NSPrivacyTracking": False,
        "NSPrivacyTrackingDomains": [],
        "NSPrivacyCollectedDataTypes": [],
        "NSPrivacyAccessedAPITypes": [{"NSPrivacyAccessedAPIType": kind, "NSPrivacyAccessedAPITypeReasons": [reason]} for kind, reason in reasons],
    })


def add_privacy_manifests(framework: Path) -> None:
    for slice_name, machines in SLICES.items():
        (framework / slice_name / "Python.framework/PrivacyInfo.xcprivacy").write_bytes(privacy_manifest(PYTHONS_REASONS))
        for machine in machines:
            modules = framework / slice_name / f"lib-{machine}/python3.14/lib-dynload"
            for name, reasons in MODULES_REASONS.items():
                if not list(modules.glob(f"{name}.*.so")):
                    sys.exit(f"{name} is not in {modules}, so its privacy manifest would go with nothing.")
                (modules / f"{name}.xcprivacy").write_bytes(privacy_manifest(reasons))


def describe_modules_as_frameworks(framework: Path) -> None:
    template = framework / "build/iOS-dylib-Info-template.plist"
    info = plistlib.loads(template.read_bytes())
    python = plistlib.loads((framework / "ios-arm64/Python.framework/Info.plist").read_bytes())
    template.write_bytes(plistlib.dumps({**info, "CFBundlePackageType": "FMWK", "MinimumOSVersion": python["MinimumOSVersion"]}))


def requirements(names: list[str]) -> str:
    locked = {each["name"]: each for each in tomllib.loads((ROOT / "poetry.lock").read_text(encoding="utf-8"))["package"]}
    return "".join(f"{name}=={locked[name]['version']} {' '.join('--hash=' + each['hash'] for each in locked[name]['files'])}\n" for name in names)


def install(target: Path, names: list[str], *platform: str) -> None:
    wanted = BUILD / "requirements.txt"
    wanted.write_text(requirements(names), encoding="utf-8")
    subprocess.run([
        sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-deps", "--no-compile", "--require-hashes",
        "--only-binary=:all:", "--python-version=3.14", "--target", str(target), "--requirement", str(wanted), *platform,
    ], check=True)
    wanted.unlink()


def add_packages(target: Path) -> None:
    install(target, [name for name in PACKAGES if name != "markupsafe"], "--platform=any", "--implementation=py", "--abi=none")
    install(target, ["markupsafe"], "--platform=manylinux2014_x86_64", "--implementation=cp", "--abi=cp314")
    shutil.rmtree(target / "bin", ignore_errors=True)
    compiled = [each.relative_to(target) for each in target.rglob("*") if each.suffix in {".so", ".pyd", ".dylib"}]
    if {each.parts[0] for each in compiled} - {"markupsafe"}:
        sys.exit(f"These are compiled for another system: {compiled}")
    for each in compiled:
        (target / each).unlink()


def add_waypoint(target: Path) -> None:
    if not (ROOT / "waypoint/static/app/index.html").is_file():
        sys.exit("The web app isn't built. Run npm ci and npm run build in frontend/ first.")
    shutil.copytree(ROOT / "waypoint", target, ignore=shutil.ignore_patterns("__pycache__", "ios-icon*"))


def compile_all(framework: Path, folders: list[Path]) -> None:
    header = framework / "ios-arm64/Python.framework/Headers/internal/pycore_magic_number.h"
    wanted = re.search(r"#define PYC_MAGIC_NUMBER (\d+)", header.read_text(encoding="utf-8"))
    ours = int.from_bytes(importlib.util.MAGIC_NUMBER[:2], "little")
    if not wanted or int(wanted[1]) != ours:
        sys.exit(f"This Python ({sys.version.split()[0]}) writes bytecode {ours}, which the phone's Python does not read.")
    for folder in folders:
        subprocess.run([
            sys.executable, "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", str(folder.parent), str(folder),
        ], check=True)


def main() -> None:
    options = argparse.ArgumentParser(description="Puts Python, its packages and Waypoint's backend where the test build of the iPhone app takes them from (ios/phone.yml).")
    options.add_argument("--support", type=Path, default=HERE / "python-support.tar.gz", help="where the downloaded Python is kept")
    chosen = options.parse_args()
    shutil.rmtree(BUILD, ignore_errors=True)
    backend = BUILD / "backend"
    backend.mkdir(parents=True)
    framework = fetch_python(chosen.support)
    modules = trim(framework)
    add_privacy_manifests(framework)
    describe_modules_as_frameworks(framework)
    add_packages(backend / "packages")
    add_waypoint(backend / "waypoint")
    compile_all(framework, [framework / "lib/python3.14", backend / "packages", backend / "waypoint"])
    print(json.dumps({
        "python": plistlib.loads((framework / "ios-arm64/Python.framework/Info.plist").read_bytes())["CFBundleShortVersionString"],
        "library_bytes": size(framework / "lib"), "packages_bytes": size(backend / "packages"), "waypoint_bytes": size(backend / "waypoint"), "modules": modules,
    }, indent=2))


if __name__ == "__main__":
    main()
