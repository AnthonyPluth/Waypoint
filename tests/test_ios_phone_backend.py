import importlib.util
import plistlib
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / "ios"
FOLDER = IOS / "Waypoint" / "PhoneBackend"
CODE = sorted(FOLDER.rglob("*.swift"))
CODE_TESTS = sorted((IOS / "Tests").glob("PhoneBackend*.swift"))
WORKFLOWS = ROOT / ".github/workflows"
CI = (WORKFLOWS / "ios-phone.yml").read_text(encoding="utf-8")
ORDINARY = (WORKFLOWS / "ios.yml").read_text(encoding="utf-8")
SPEC = (IOS / "phone.yml").read_text(encoding="utf-8")
SHARED_WITH_THE_MODEL_TEST = "#if MODEL_TEST || PHONE_BACKEND\n"
MODEL_TEST_FILES = "ios/Waypoint/ModelTest/**"
LISTENS = re.compile(r"\b(NWListener|CFSocket\w*|NetService|bind|listen|accept)\b\s*\(|\bNWListener\b|\bGCDWebServer\w*")


def prepare() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ios_phone_backend_prepare", IOS / "PhoneBackend/prepare.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def step(workflow: str, name: str) -> list[str]:
    start = workflow.index(f"      - name: {name}\n")
    following = workflow.find("\n      - ", start + 1)
    return [line for line in workflow[start:following].splitlines() if line.strip() and not line.strip().startswith("# ")]


class PhoneBackendLimitsTests(unittest.TestCase):
    def test_the_whole_of_every_file_is_behind_the_flag(self):
        self.assertGreater(len(CODE), 2)
        self.assertGreater(len(CODE_TESTS), 1)
        self.assertEqual([path for path in sorted(FOLDER.rglob("*")) if path.is_file()], CODE)
        for path in (*CODE, *CODE_TESTS):
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual((lines[0], lines[-1]), ("#if PHONE_BACKEND", "#endif"), path.name)
            depth = 0
            for number, line in enumerate(lines[:-1]):
                word = line.strip().split(" ")[0]
                depth += {"#if": 1, "#endif": -1}.get(word, 0)
                self.assertGreater(depth, 0, f"{path.name}:{number + 1} is outside the flag")
                self.assertFalse(depth == 1 and word in ("#else", "#elseif"), f"{path.name}:{number + 1}")

    def test_the_rest_of_the_app_never_names_it(self):
        for path in sorted(IOS.rglob("*.swift")):
            if path not in CODE and path not in CODE_TESTS and not {"node_modules", "build", "device"} & set(path.parts):
                text = path.read_text(encoding="utf-8")
                if path.name.startswith("ModelTest") or path.name == "AppleModelReader.swift":
                    text = text.removeprefix(SHARED_WITH_THE_MODEL_TEST)
                self.assertIsNone(re.search(r"PHONE_BACKEND|PhoneBackend|PhonePython|import Python", text), path.name)

    def test_every_type_it_declares_has_a_name_the_check_above_looks_for(self):
        for path in (*CODE, *CODE_TESTS):
            for name in re.findall(r"(?m)^(?:[\w@()]+ )*(?:struct|enum|class|actor|protocol|typealias|func|let|var) (\w+)", path.read_text(encoding="utf-8")):
                self.assertRegex(name, "PhoneBackend|PhonePython", path.name)

    def test_an_ordinary_build_has_no_flag_no_python_and_no_new_file(self):
        self.assertRegex((IOS / "Config.xcconfig").read_text(encoding="utf-8"), r"(?m)^WAYPOINT_PHONE_BACKEND =$")
        project = (IOS / "project.yml").read_text(encoding="utf-8")
        self.assertEqual(project.count("$(WAYPOINT_PHONE_BACKEND)"), 2)
        self.assertEqual(re.findall(r"(?i)python|phone_?-?backend|phone\.yml", project.replace("$(WAYPOINT_PHONE_BACKEND)", "")), [])
        for name in ("ios.yml", "ios-testflight.yml"):
            self.assertIsNone(re.search(r"(?i)phone[_-]?backend|phone\.yml|import python", (WORKFLOWS / name).read_text(encoding="utf-8")), name)

    def test_the_test_build_adds_python_and_the_backend_and_leaves_info_plist_alone(self):
        self.assertIn("include:\n  - project.yml\n", SPEC)
        self.assertEqual(re.findall(r"(?m)^      - path: (.+)$", SPEC), ["PhoneBackend/build/backend"])
        self.assertEqual(SPEC.count("WAYPOINT_PHONE_BACKEND: PHONE_BACKEND"), 1)
        self.assertIsNone(re.search(r"(?i)info\.?plist|entitlements|bundle_?id", SPEC))
        self.assertEqual(set(plistlib.loads((IOS / "Waypoint/Info.plist").read_bytes())) & {"UIBackgroundModes", "NSBonjourServices"}, set())

    def test_it_opens_no_listening_socket(self):
        for path in CODE:
            self.assertIsNone(LISTENS.search(path.read_text(encoding="utf-8")), path.name)
        for name in ("NWListener(using: .tcp)", "bind(mine, address, size)", "CFSocketCreate("):
            self.assertIsNotNone(LISTENS.search(name), name)
        python = (FOLDER / "PhonePython.swift").read_text(encoding="utf-8")
        self.assertIn('strcmp(event, "socket.bind") == 0', python)
        self.assertLess(python.index("PySys_AddAuditHook(refuseListening, nil)"), python.index("Py_InitializeFromInitConfig("))

    def test_python_is_given_the_reader_before_the_backend_starts_and_its_lock_back_while_the_model_works(self):
        start = (FOLDER / "PhoneBackend.swift").read_text(encoding="utf-8")
        self.assertEqual(start.count("use_reader"), 1)
        self.assertLess(start.index('Self.phone("use_reader")'), start.index('Self.phone("start")'))
        call = (FOLDER / "PhoneBackendReaderCall.swift").read_text(encoding="utf-8")
        order = [call.index(each) for each in ("PyUnicode_AsUTF8AndSize(argument", "PyEval_SaveThread()", "await read(text)", "reply.given.wait()", "PyEval_RestoreThread(state)", "PyUnicode_FromStringAndSize(")]
        self.assertEqual(order, sorted(order))
        self.assertNotRegex(call, r"\btry!|fatalError|precondition")

    def test_it_is_never_uploaded_or_signed(self):
        self.assertIsNone(re.search(r"altool|secrets\.|environment:|exportArchive|DEVELOPMENT_TEAM", CI))
        self.assertEqual(CI.count("CODE_SIGNING_ALLOWED=NO"), 2)

    def test_it_runs_only_for_its_own_files_and_the_gate_does_not_name_it(self):
        triggers = CI[CI.index("\non:\n") : CI.index("\npermissions:\n")]
        self.assertNotIn("push:", triggers)
        paths = re.findall(r"(?m)^      - (.+)$", triggers)
        self.assertGreater(len(paths), 5)
        self.assertIn(MODEL_TEST_FILES, paths)
        for path in paths:
            self.assertRegex(path, r"(?i)phone|^" + re.escape(MODEL_TEST_FILES) + "$")
        self.assertNotIn("iOS phone backend", (WORKFLOWS / "merge-gate.yml").read_text(encoding="utf-8"))

    def test_the_mac_is_set_up_as_for_the_ordinary_build(self):
        for name in ("Select Xcode 27.2 and require the iOS 27 SDK", "Install XcodeGen", "Pick an iPhone simulator"):
            self.assertEqual(step(CI, name), step(ORDINARY, name), name)


class PhoneBackendPrepareTests(unittest.TestCase):
    def test_the_download_is_pinned_by_version_and_hash(self):
        module = prepare()
        self.assertRegex(module.SUPPORT_SHA256, r"^[0-9a-f]{64}$")
        self.assertRegex(module.SUPPORT_URL, r"^https://github\.com/beeware/Python-Apple-support/releases/download/3\.14-b(\d+)/Python-3\.14-iOS-support\.b\1\.tar\.gz$")

    def test_a_download_that_is_not_the_pinned_one_is_refused_and_thrown_away(self):
        module = prepare()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(module, "BUILD", Path(tmp) / "build"):
            archive = Path(tmp) / "python.tar.gz"
            archive.write_bytes(b"something else")
            with self.assertRaisesRegex(SystemExit, "is not the file that was pinned"):
                module.fetch_python(archive)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_the_packages_are_the_locked_ones_with_their_hashes(self):
        module = prepare()
        locked = {each["name"]: each for each in tomllib.loads((ROOT / "poetry.lock").read_text(encoding="utf-8"))["package"]}
        lines = module.requirements(module.PACKAGES).splitlines()
        self.assertEqual([line.split("==")[0] for line in lines], module.PACKAGES)
        for line in lines:
            name, version, *hashes = re.split(r"==| --hash=", line)
            self.assertEqual(version, locked[name]["version"])
            self.assertEqual(sorted(hashes), sorted(each["hash"] for each in locked[name]["files"]))
            self.assertIn("main", locked[name]["groups"])

    def test_every_package_but_markupsafe_comes_without_compiled_code(self):
        locked = {each["name"]: each for each in tomllib.loads((ROOT / "poetry.lock").read_text(encoding="utf-8"))["package"]}
        needs_building = [name for name in prepare().PACKAGES if not any(each["file"].endswith("-none-any.whl") for each in locked[name]["files"])]
        self.assertEqual(needs_building, ["markupsafe"])
        self.assertFalse({"cryptography", "cffi", "psycopg", "psycopg-binary", "aiohttp"} & set(prepare().PACKAGES))


if __name__ == "__main__":
    unittest.main()
