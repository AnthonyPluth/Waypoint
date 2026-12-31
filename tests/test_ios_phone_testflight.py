import hashlib
import importlib.util
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

from tests.test_ios_model_test import ARCHIVE, EXPORT, INFO, TESTFLIGHT, commands, info_plist_of_a_test_build, script, step
from tests.test_ios_phone_backend import CI, FOLDER, HOOKED, IOS

SCRIPTS = IOS / "PhoneBackend"
INFO_STEP = "Add the phone's own backend to the app's Info.plist"
MODEL_INFO_STEP = "Add the model test to the app's Info.plist"
CHECK = "Check Python and its modules in the .ipa before it is uploaded"
UPLOAD = "Upload to TestFlight"
CATEGORY = "NSPrivacyAccessedAPICategory"
ARM64, INTEL = 0x0100000C, 0x01000007
IOS_DEVICE, SIMULATOR = 2, 7
PROGRAM, LIBRARY, BUNDLE = 2, 6, 8


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {spec.name: module}):
        spec.loader.exec_module(module)
    return module


def job(name: str) -> str:
    start = TESTFLIGHT.index(f"  {name}:\n    name:")
    following = re.search(r"\n  \w[\w-]*:\n    name:", TESTFLIGHT[start + 1 :])
    return TESTFLIGHT[start : start + 1 + following.start() if following else len(TESTFLIGHT)]


def binary(kind=LIBRARY, platform=IOS_DEVICE, oldest=(13, 0), machine=ARM64, loads=(), imports=(), signed=False) -> bytes:
    orders = [struct.pack("<IIIIII", 0x32, 24, platform, oldest[0] << 16 | oldest[1] << 8, 27 << 16, 0)]
    for name in loads:
        text = name.encode() + b"\0"
        text += b"\0" * (-len(text) % 8)
        orders.append(struct.pack("<IIIIII", 0xC, 24 + len(text), 24, 0, 0, 0) + text)
    if signed:
        orders.append(struct.pack("<IIII", 0x1D, 16, 0, 0))
    size = sum(map(len, orders)) + 24
    symbols, strings = b"", b"\0"
    for name in imports:
        symbols += struct.pack("<IBBHQ", len(strings), 1, 0, 0, 0)
        strings += f"_{name}\0".encode()
    orders.append(struct.pack("<IIIIII", 2, 24, 32 + size, len(imports), 32 + size + len(symbols), len(strings)))
    return struct.pack("<IIIIIIII", 0xFEEDFACF, machine, 0, kind, len(orders), size, 0, 0) + b"".join(orders) + symbols + strings


def for_machines(*slices: bytes) -> bytes:
    at = 4096
    head, body = struct.pack(">II", 0xCAFEBABE, len(slices)), b""
    for each in slices:
        head += struct.pack(">IIIII", ARM64, 0, at + len(body), len(each), 12)
        body += each
    return head.ljust(at, b"\0") + body


class AppUnderCheck:
    def __init__(self, folder: Path, signed: bool = False):
        self.app, self.signed = folder / "Waypoint.app", signed
        prepare = load("prepare")
        self.bundle(self.app, "Waypoint", "com.example.waypoint", "APPL", binary(PROGRAM, oldest=(16, 0), loads=["/usr/lib/libSystem.B.dylib", "@rpath/Python.framework/Python"], signed=signed), "16.0")
        self.bundle(self.app / "PlugIns/WaypointShare.appex", "WaypointShare", "com.example.waypoint.share", "XPC!", binary(PROGRAM, oldest=(16, 0), signed=signed), "16.0")
        self.bundle(self.app / "PlugIns/WaypointWidgets.appex", "WaypointWidgets", "com.example.waypoint.widgets", "XPC!", binary(PROGRAM, oldest=(16, 2), signed=signed), "16.2")
        self.framework("Python", binary(imports=["stat$INODE64", "mach_absolute_time", "fstatfs"], signed=signed), "org.python.python", prepare.privacy_manifest(prepare.PYTHONS_REASONS))
        for name in ["_ssl", "_hashlib", *(f"_module{n}" for n in range(40))]:
            reasons = prepare.MODULES_REASONS.get(name)
            self.module(name, binary(imports=["stat"] if reasons else [], loads=["@rpath/Python.framework/Python"], signed=signed), reasons and prepare.privacy_manifest(reasons))
        for name in ("python/lib/python3.14/os.py", "backend/waypoint/server/phone.py", "backend/waypoint/static/app/index.html", "backend/packages/sqlalchemy/__init__.py"):
            self.write(name, b"made up")

    def write(self, name: str, content: bytes) -> Path:
        path = self.app / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def bundle(self, place: Path, program: str, identifier: str, kind: str, content: bytes, oldest: str) -> None:
        place.mkdir(parents=True, exist_ok=True)
        (place / program).write_bytes(content)
        (place / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleExecutable": program, "CFBundleIdentifier": identifier, "CFBundlePackageType": kind, "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
            "MinimumOSVersion": oldest, "CFBundleSupportedPlatforms": ["iPhoneOS"],
        }))
        if self.signed:
            (place / "_CodeSignature").mkdir()
            (place / "_CodeSignature/CodeResources").write_bytes(b"made up")

    def framework(self, name: str, content: bytes, identifier: str, manifest: bytes | None = None) -> None:
        place = self.app / f"Frameworks/{name}.framework"
        self.bundle(place, name, identifier, "FMWK", content, "13.0")
        if manifest:
            (place / "PrivacyInfo.xcprivacy").write_bytes(manifest)

    def module(self, name: str, content: bytes, manifest: bytes | None = None) -> None:
        self.framework(name, content, f"com.example.waypoint.{name.replace('_', '-')}", manifest)
        place = f"python/lib/python3.14/lib-dynload/{name}.cpython-314-iphoneos.fwork"
        self.write(place, f"Frameworks/{name}.framework/{name}\n".encode())
        self.write(f"Frameworks/{name}.framework/{name}.origin", f"{place}\n".encode())

    def change_info(self, bundle: str, **values: object) -> None:
        path = self.app / bundle / "Info.plist"
        info = {**plistlib.loads(path.read_bytes()), **values}
        path.write_bytes(plistlib.dumps({key: value for key, value in info.items() if value is not None}))

    def problems(self, signed: bool = False) -> list[str]:
        return load("check-bundle").Check(self.app, signed).run()


class CheckBundleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.built = AppUnderCheck(Path(folder.name))

    def finds(self, *words: str) -> None:
        problems = self.built.problems()
        self.assertTrue(any(all(word in problem for word in words) for problem in problems), (words, problems))

    def test_a_good_build_has_no_problem(self):
        self.assertEqual(self.built.problems(), [])
        done = subprocess.run([sys.executable, "-I", str(SCRIPTS / "check-bundle.py"), str(self.built.app)], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout), (0, "Waypoint.app: 43 frameworks and 46 programs and libraries checked, nothing wrong.\n"), done.stderr)
        self.built.write("python/a.so", b"")
        done = subprocess.run([sys.executable, "-I", str(SCRIPTS / "check-bundle.py"), str(self.built.app)], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout), (1, "::error::Waypoint.app/python/a.so: is compiled code outside a framework, an extension or the app itself\n"), done.stderr)

    def test_compiled_code_outside_a_framework_is_found_whatever_it_is_called(self):
        for name, content in {"python/a.so": b"", "libpython3.14.dylib": b"", "Frameworks/libother.dylib": binary(), "backend/a.a": b"", "backend/a.o": b"", "backend/packages/tool": binary(PROGRAM)}.items():
            with self.subTest(name=name):
                path = self.built.write(name, content)
                self.finds(name, "compiled code outside")
                path.unlink()
        self.built.write("Frameworks/libswift_Concurrency.dylib", binary())
        self.assertEqual(self.built.problems(), [])

    def test_code_for_the_simulator_or_another_machine_is_found(self):
        program = self.built.app / "Frameworks/_module1.framework/_module1"
        for content, said in (
            (binary(platform=SIMULATOR), "the iOS simulator"), (binary(machine=INTEL), "not for arm64 alone"), (for_machines(binary(), binary(platform=SIMULATOR)), "not for arm64 alone"),
            (binary(kind=BUNDLE), "is a bundle, not a dynamic library"), (binary(oldest=(17, 2)), "built for iOS 17.2"),
        ):
            with self.subTest(said=said):
                program.write_bytes(content)
                self.finds("_module1.framework", said)
        program.write_bytes(for_machines(binary()))
        self.assertEqual(self.built.problems(), [])

    def test_a_wrong_info_plist_is_found(self):
        place = "Frameworks/_module1.framework"
        for key, value in {
            "CFBundleShortVersionString": None, "CFBundleVersion": "1.0b1", "MinimumOSVersion": None, "CFBundleIdentifier": "com.example._module1",
            "CFBundlePackageType": "APPL", "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "CFBundleExecutable": "other",
        }.items():
            with self.subTest(key=key):
                kept = (self.built.app / place / "Info.plist").read_bytes()
                self.built.change_info(place, **{key: value})
                self.finds("_module1.framework")
                (self.built.app / place / "Info.plist").write_bytes(kept)
        self.built.change_info(place, CFBundleIdentifier="com.example.waypoint.-MODULE2")
        self.finds("has the same CFBundleIdentifier as _module1.framework")
        (self.built.app / place / "Info.plist").unlink()
        self.finds("_module1.framework", "no Info.plist")

    def test_a_framework_that_needs_a_newer_ios_or_a_missing_library_is_found(self):
        self.built.change_info("Frameworks/_module1.framework", MinimumOSVersion="26.0")
        self.finds("_module1.framework", "needs a newer iOS than the app")
        shutil.rmtree(self.built.app / "Frameworks/Python.framework")
        self.finds("Waypoint.app: needs Python.framework/Python")
        self.finds("Frameworks/Python.framework/Python: is missing")

    def test_required_reason_apis_need_a_manifest_beside_the_code_that_uses_them(self):
        prepare = load("prepare")
        for name in ("Python", "_ssl", "_hashlib"):
            (self.built.app / f"Frameworks/{name}.framework/PrivacyInfo.xcprivacy").unlink()
            self.finds(f"{name}.framework", "stat (FileTimestamp) without a reason")
        self.finds("_ssl.framework: contains OpenSSL")
        self.built.framework("Python", binary(imports=["fstatfs"]), "org.python.python", prepare.privacy_manifest([prepare.FILES_IN_THE_APP]))
        self.finds("Python.framework", "fstatfs (DiskSpace)")
        self.built.framework("Python", binary(imports=["getattrlist"]), "org.python.python", prepare.privacy_manifest([prepare.TIME_BETWEEN_EVENTS]))
        self.finds("Python.framework", "getattrlist")

    def test_a_module_and_its_framework_must_name_each_other(self):
        place = "python/lib/python3.14/lib-dynload/_module1.cpython-314-iphoneos.fwork"
        self.built.write(place, b"Frameworks/_module2.framework/_module2\n")
        self.finds(place, "don't name each other")

    def test_links_and_frameworks_inside_other_folders_are_found(self):
        (self.built.app / "python/link").symlink_to("lib")
        self.finds("python/link: is a link")
        self.built.write("PlugIns/WaypointShare.appex/Frameworks/A.framework/Info.plist", b"")
        self.finds("A.framework", "outside the app's own Frameworks folder")

    def test_a_build_without_the_backend_or_its_web_app_is_found(self):
        shutil.rmtree(self.built.app / "backend")
        self.finds("index.html: is missing")
        shutil.rmtree(self.built.app / "python")
        self.finds("has 0 of Python's compiled modules")

    def test_an_unsigned_framework_is_found_only_when_a_signature_is_asked_for(self):
        self.assertEqual(self.built.problems(), [])
        self.assertEqual(sum("is not signed" in each for each in self.built.problems(signed=True)), 46)
        with tempfile.TemporaryDirectory() as tmp:
            signed = AppUnderCheck(Path(tmp), signed=True)
            self.assertEqual(signed.problems(signed=True), [])
            shutil.rmtree(signed.app / "Frameworks/_ssl.framework/_CodeSignature")
            self.assertEqual(signed.problems(signed=True), ["Waypoint.app/Frameworks/_ssl.framework: is not signed"])


class PrivacyManifestTests(unittest.TestCase):
    def test_nothing_is_tracked_or_collected_and_each_reason_is_one_apple_lists(self):
        prepare = load("prepare")
        for reasons in (prepare.PYTHONS_REASONS, *prepare.MODULES_REASONS.values()):
            manifest = plistlib.loads(prepare.privacy_manifest(reasons))
            self.assertEqual((manifest["NSPrivacyTracking"], manifest["NSPrivacyTrackingDomains"], manifest["NSPrivacyCollectedDataTypes"]), (False, [], []))
            for entry in manifest["NSPrivacyAccessedAPITypes"]:
                self.assertIn((entry["NSPrivacyAccessedAPIType"], entry["NSPrivacyAccessedAPITypeReasons"]),
                              [(f"{CATEGORY}FileTimestamp", ["C617.1"]), (f"{CATEGORY}SystemBootTime", ["35F9.1"]), (f"{CATEGORY}DiskSpace", ["E174.1"])])
        self.assertEqual(set(prepare.MODULES_REASONS), load("check-bundle").WITH_OPENSSL)

    def test_the_disk_space_reason_is_true_because_a_full_iphone_is_told_so(self):
        session = (FOLDER / "PhoneBackendSession.swift").read_text(encoding="utf-8")
        self.assertIn("guard try await phone.hasRoom(in: folder.url) else { throw PhoneBackendTrouble.noRoom }", session)
        self.assertLess(session.index("phone.hasRoom("), session.index("phone.startServer("))

    def test_prepare_puts_a_manifest_beside_python_and_each_openssl_module_and_describes_modules_as_frameworks(self):
        prepare = load("prepare")
        with tempfile.TemporaryDirectory() as tmp:
            framework = Path(tmp)
            (framework / "build").mkdir()
            template = framework / "build/iOS-dylib-Info-template.plist"
            template.write_bytes(plistlib.dumps({"CFBundlePackageType": "APPL", "MinimumOSVersion": "12.0", "CFBundleVersion": "1"}))
            modules = [framework / name / f"lib-{machine}/python3.14/lib-dynload" for name, machines in prepare.SLICES.items() for machine in machines]
            for place in modules:
                place.mkdir(parents=True)
                for name in ("_ssl", "_hashlib"):
                    (place / f"{name}.cpython-314-iphoneos.so").write_bytes(b"")
            for name in prepare.SLICES:
                (framework / name / "Python.framework").mkdir()
                (framework / name / "Python.framework/Info.plist").write_bytes(plistlib.dumps({"MinimumOSVersion": "13.0"}))
            prepare.add_privacy_manifests(framework)
            prepare.describe_modules_as_frameworks(framework)
            self.assertEqual(plistlib.loads(template.read_bytes()), {"CFBundlePackageType": "FMWK", "MinimumOSVersion": "13.0", "CFBundleVersion": "1"})
            for name in prepare.SLICES:
                self.assertEqual((framework / name / "Python.framework/PrivacyInfo.xcprivacy").read_bytes(), prepare.privacy_manifest(prepare.PYTHONS_REASONS))
            for place in modules:
                self.assertEqual((place / "_ssl.xcprivacy").read_bytes(), prepare.privacy_manifest([prepare.FILES_IN_THE_APP]))
            (modules[0] / "_ssl.cpython-314-iphoneos.so").unlink()
            with self.assertRaisesRegex(SystemExit, "_ssl is not in"):
                prepare.add_privacy_manifests(framework)


class EmbedTests(unittest.TestCase):
    def embed(self, **env: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            utils = Path(tmp) / "PhoneBackend/build/Python.xcframework/build/utils.sh"
            utils.parent.mkdir(parents=True)
            utils.write_text('install_python() { echo "$1 signed with $EXPANDED_CODE_SIGN_IDENTITY ($EXPANDED_CODE_SIGN_IDENTITY_NAME)"; }\n', encoding="utf-8")
            return subprocess.run(["bash", str(SCRIPTS / "embed.sh")], env={"PATH": "/usr/bin:/bin", "PROJECT_DIR": tmp, **env}, capture_output=True, text=True, check=False)

    def test_modules_are_signed_with_the_apps_identity_and_ad_hoc_only_in_a_build_without_signing(self):
        support = "PhoneBackend/build/Python.xcframework"
        for env, said in (
            ({"CODE_SIGNING_ALLOWED": "YES", "EXPANDED_CODE_SIGN_IDENTITY": "ABC", "EXPANDED_CODE_SIGN_IDENTITY_NAME": "Apple Distribution"}, "ABC (Apple Distribution)"),
            ({"CODE_SIGNING_ALLOWED": "NO"}, "- (ad hoc)"), ({}, "- (ad hoc)"),
        ):
            with self.subTest(env=env):
                done = self.embed(**env)
                self.assertEqual((done.returncode, done.stdout), (0, f"{support} signed with {said}\n"), done.stderr)
        done = self.embed(CODE_SIGNING_ALLOWED="YES")
        self.assertEqual((done.returncode, "no identity" in done.stdout), (1, True))


class TestBuildInfoTests(unittest.TestCase):
    def changed(self, info: dict) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Info.plist"
            path.write_bytes(plistlib.dumps(info))
            subprocess.run([sys.executable, "-I", str(SCRIPTS / "test-build-info.py"), str(path)], check=True)
            self.assertEqual(subprocess.run([sys.executable, "-I", str(SCRIPTS / "test-build-info.py"), str(path)], check=False, capture_output=True).returncode, 1)
            return plistlib.loads(path.read_bytes())

    def test_it_adds_the_menu_item_last_and_leaves_apples_encryption_question_open(self):
        for ordinary in (plistlib.loads(INFO.read_bytes()), info_plist_of_a_test_build()):
            changed = self.changed(ordinary)
            added = changed["UIApplicationShortcutItems"].pop()
            self.assertEqual(added, {"UIApplicationShortcutItemType": "PhoneBackend", "UIApplicationShortcutItemTitle": "On this iPhone", "UIApplicationShortcutItemIconSymbolName": "iphone"})
            self.assertEqual({**changed, "ITSAppUsesNonExemptEncryption": False}, ordinary)

    def test_the_menu_item_is_the_one_the_app_opens_the_screen_for(self):
        self.assertIn('static let shortcut = "PhoneBackend"', (FOLDER / "PhoneBackendWindow.swift").read_text(encoding="utf-8"))
        self.assertIn(HOOKED, (IOS / "Waypoint/ParkingQuickAction.swift").read_text(encoding="utf-8"))


class TestflightWorkflowTests(unittest.TestCase):
    def test_only_a_run_started_by_hand_can_ask_for_it_and_it_is_off_until_asked(self):
        triggers = TESTFLIGHT[TESTFLIGHT.index("\non:\n") : TESTFLIGHT.index("\npermissions:\n")]
        self.assertRegex(triggers, r"\n      phone_backend:\n        description: .+\n        type: boolean\n        default: false\n")
        self.assertNotIn("phone_backend", triggers[: triggers.index("workflow_dispatch:")])

    def test_every_step_that_knows_of_it_is_left_out_of_an_ordinary_run(self):
        steps = re.split(r"\n(?=      - )", job("upload"))[1:]
        knows = re.compile(r"(?i)phone.?backend|phone\.yml|the backend")
        named = [each for each in steps if knows.search(each)]
        self.assertEqual(len(named), 6)
        for each in named:
            if f"name: {EXPORT}\n" in each:
                self.assertEqual(knows.findall(each), ["PHONE_BACKEND", "phone_backend", "PHONE_BACKEND"])
            else:
                self.assertRegex(each, r"\n        if: inputs\.phone_backend\n", each.splitlines()[0])
        self.assertNotIn("phone_backend", TESTFLIGHT.replace("inputs.phone_backend", "").replace("      phone_backend:\n", ""))

    def test_a_run_without_it_archives_and_exports_as_before_and_both_tests_can_be_asked_for(self):
        archive, _ = commands(ARCHIVE, "")
        for phone in ("", "false", "true"):
            self.assertEqual(commands(ARCHIVE, "false", phone)[0], archive)
        said, ordinary = commands(EXPORT, "")
        self.assertNotIn("testFlightInternalTestingOnly", ordinary)
        self.assertEqual(commands(EXPORT, "false", "false"), (said, ordinary))
        for model, phone in (("false", "true"), ("true", "true"), ("", "true"), ("true", "false")):
            self.assertEqual(commands(EXPORT, model, phone), (said, {**ordinary, "testFlightInternalTestingOnly": True}), (model, phone))
        self.assertLess(TESTFLIGHT.index(MODEL_INFO_STEP), TESTFLIGHT.index(INFO_STEP))

    def test_the_project_is_made_again_from_the_spec_with_python_before_the_archive(self):
        order = [TESTFLIGHT.index(text) for text in ("          xcodegen --version\n          xcodegen\n", "run: xcodegen --spec phone.yml", INFO_STEP, ARCHIVE, EXPORT, CHECK, UPLOAD + "\n        env")]
        self.assertEqual(order, sorted(order))
        self.assertIn("run: python3 -I PhoneBackend/test-build-info.py Waypoint/Info.plist", step(INFO_STEP))

    def test_the_script_that_runs_beside_the_signing_identity_is_the_pinned_one(self):
        name = "Unpack Python and the backend"
        self.assertIn(f"UTILS_SHA256: {load('prepare').UTILS_SHA256}\n", step(name))
        pinned = hashlib.sha256(b"the pinned one").hexdigest()
        for content, unpacks in ((b"the pinned one", True), (b"another one", False)):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as tmp:
                made, place = Path(tmp) / "made", Path(tmp) / "ios/PhoneBackend"
                (made / "build/Python.xcframework/build").mkdir(parents=True)
                (made / "build/Python.xcframework/build/utils.sh").write_bytes(content)
                (made / "embed.sh").write_bytes(b"not the repository's")
                (Path(tmp) / "phone-backend").mkdir()
                place.mkdir(parents=True)
                subprocess.run(["tar", "-czf", f"{tmp}/phone-backend/phone-backend.tar.gz", "-C", str(made), "build", "embed.sh"], check=True)
                env = {"PATH": os.environ["PATH"], "RUNNER_TEMP": tmp, "UTILS_SHA256": pinned}
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", script(name)], env=env, cwd=tmp, capture_output=True, text=True, check=False)
                self.assertEqual(done.returncode == 0, unpacks, done.stderr)
                self.assertEqual([path.name for path in place.iterdir()], ["build"])

    def test_the_ipa_is_checked_signature_and_all_before_the_upload(self):
        check = step(CHECK)
        self.assertIn('python3 -I ios/PhoneBackend/check-bundle.py --signed "$app"', check)
        self.assertIn('for signed in "$app"/Frameworks/*.framework "$app"; do', check)
        self.assertIn('codesign --verify --strict "$signed"', check)
        self.assertIn('"TeamIdentifier=$DEVELOPMENT_TEAM"', check)

    def test_the_backend_is_put_together_away_from_the_secrets_and_as_in_ci(self):
        stage = job("phone-backend")
        self.assertIsNone(re.search(r"secrets\.|environment:|vars\.", stage))
        self.assertIn("    if: inputs.phone_backend && github.ref == 'refs/heads/main'\n", stage)
        tested = CI[CI.index("  stage:\n") : CI.index("\n  simulator:\n")]
        self.assertEqual(stage[stage.index("    steps:\n") :].strip(), tested[tested.index("    steps:\n") :].strip())
        self.assertIn("    needs: phone-backend\n    if: ${{ !cancelled() && github.ref == 'refs/heads/main' && contains(fromJSON('[\"success\", \"skipped\"]'), needs.phone-backend.result) }}\n", job("upload"))


if __name__ == "__main__":
    unittest.main()
