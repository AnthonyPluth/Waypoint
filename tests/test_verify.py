import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from waypoint import verify
from waypoint.domain import maps
from waypoint.storage import demo_database

REAL_POPEN = subprocess.Popen
ADMIN = "postgresql://admin:pw@127.0.0.1:5432/postgres"


def demo_databases(case):
    made = []
    patches = [mock.patch.object(demo_database, "create", side_effect=lambda admin, name, template=None: made.append(("create", name, template))),
               mock.patch.object(demo_database, "drop", side_effect=lambda admin, name: made.append(("drop", name))),
               mock.patch.object(demo_database, "unreachable", return_value=None),
               mock.patch.dict(os.environ, {"DATABASE_URL": ADMIN})]
    for patch in patches:
        patch.start()
        case.addCleanup(patch.stop)
    return made


class ServerCommandTests(unittest.TestCase):
    def test_the_demo_server_listens_on_loopback_whatever_waypoint_host_says(self):
        with mock.patch.dict("os.environ", {"WAYPOINT_HOST": "0.0.0.0"}):
            command = verify.server_command(8123)
        self.assertEqual(command[command.index("--host") + 1], "127.0.0.1")
        self.assertEqual(command[command.index("--port") + 1], "8123")


class CleanEnvTests(unittest.TestCase):
    def test_the_demo_server_never_sees_real_data_settings(self):
        base = {"PATH": "/bin", "DATABASE_URL": "postgresql://real", "WAYPOINT_DATA": "/real", "OIDC_ISSUER": "https://idp",
                "WAYPOINT_SECRET_KEY": "real", "WAYPOINT_PUBLIC_URL": "https://r"}
        env = verify.clean_env("/tmp/demo", base)
        self.assertEqual(env, {"PATH": "/bin", "WAYPOINT_DATA": "/tmp/demo", "PYTHONUNBUFFERED": "1",
                               "HTTPS_PROXY": verify.NO_OUTSIDE, "https_proxy": verify.NO_OUTSIDE,
                               "WAYPOINT_AERODATABOX_KEY": "demo-not-a-token"})

    def test_the_demo_server_gets_the_demo_database_and_only_that(self):
        env = verify.clean_env("/tmp/demo", {"PATH": "/bin", "DATABASE_URL": "postgresql://real/waypoint"}, "postgresql://u:p@h/waypoint_verify_x")
        self.assertEqual(env["DATABASE_URL"], "postgresql://u:p@h/waypoint_verify_x")

    def test_the_demo_server_gets_only_the_variables_it_needs_never_a_provider_credential(self):
        secrets = {"GOOGLE_CLIENT_ID": "real-id", "GOOGLE_CLIENT_SECRET": "real-secret", "OPENROUTER_API_KEY": "sk-real", "GITHUB_TOKEN": "ghp_real",
                   "AWS_SECRET_ACCESS_KEY": "aws", "NODE_AUTH_TOKEN": "npm", "ANTHROPIC_API_KEY": "sk-ant", "VAPID_PRIVATE_KEY": "vapid",
                   "WAYPOINT_SECRET_KEY": "k", "SOMETHING_NEW_TOKEN": "t"}
        needed = {"PATH": "/bin", "HOME": "/root", "LANG": "C.UTF-8", "LC_ALL": "C", "PYTHONPATH": "/x", "PLAYWRIGHT_BROWSERS_PATH": "/opt/pw", "VIRTUAL_ENV": "/venv"}
        env = verify.clean_env("/tmp/demo", {**secrets, **needed})
        self.assertFalse(set(secrets) & set(env))
        self.assertEqual({k: env[k] for k in needed}, needed)
        with mock.patch.dict("os.environ", secrets, clear=False):
            self.assertFalse(set(secrets) & set(verify.frozen_env(verify.clean_env("/tmp/demo"), "/lib/f.so")))

    def test_the_demo_server_gets_no_real_flight_status_key_and_reaches_nobody(self):
        keys = {name: f"real-{name}-12345678" for name in ("RAPIDAPI_KEY", "AERODATABOX_API_MARKET_KEY", "WAYPOINT_FLIGHTAWARE_KEY",
                                                           "WAYPOINT_AERODATABOX_KEY", "WAYPOINT_APNS_KEY", "WAYPOINT_MAPKIT_KEY")}
        base = {**keys, "HTTPS_PROXY": "http://proxy:3128",
                "HTTP_PROXY": "http://proxy:3128", "all_proxy": "socks5://proxy"}
        env = verify.clean_env("/tmp/demo", base)
        self.assertEqual({name: env[name] for name in set(keys) & set(env)}, {"WAYPOINT_AERODATABOX_KEY": "demo-not-a-token"})
        self.assertEqual(env["HTTPS_PROXY"], verify.NO_OUTSIDE)
        self.assertFalse({"HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"} & set(env))


class RunPyFileArgumentTests(unittest.TestCase):

    def setUp(self):
        import psycopg
        import urllib.parse
        import uuid
        from psycopg import sql
        self.schema = f"cli_{uuid.uuid4().hex[:8]}"
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
            c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))

        def drop():
            with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
                c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(self.schema)))
        self.addCleanup(drop)
        parts = urllib.parse.urlsplit(os.environ["DATABASE_URL"])
        self.url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode({"options": f"-csearch_path={self.schema}"})))

    def run_py(self, tmp, *args):
        return subprocess.run([sys.executable, os.path.join(verify.ROOT, "run.py"), *args], cwd=tmp,
                              env=verify.clean_env(tmp, database=self.url), capture_output=True, text=True, timeout=120)

    def test_backup_still_saves_to_the_one_file_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = self.run_py(tmp, "backup", "out.json.gz")
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(os.path.join(tmp, "out.json.gz"), "rb") as f:
                self.assertEqual(f.read(2), b"\x1f\x8b")

    def test_backup_and_restore_refuse_a_second_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            for command in ("backup", "restore"):
                done = self.run_py(tmp, command, "a.json.gz", "b.json.gz")
                self.assertEqual(done.returncode, 2, command)
                self.assertIn("only one file, please", done.stderr)
            self.assertEqual(os.listdir(tmp), [])

    def test_restore_without_a_file_still_asks_which(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = self.run_py(tmp, "restore")
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("Which backup file?", done.stderr)


class RunTests(unittest.TestCase):
    def test_a_server_that_dies_is_reported_not_waited_for(self):
        server = mock.Mock(spec=subprocess.Popen)
        server.poll.return_value = 3
        server.returncode = 3
        with self.assertRaisesRegex(RuntimeError, "exited with code 3"):
            verify.wait_ready("http://127.0.0.1:1", server, timeout=5)

    def test_the_readiness_check_skips_the_system_proxy(self):
        server = mock.Mock(spec=subprocess.Popen)
        server.poll.return_value = None
        with mock.patch.dict("os.environ", {"HTTP_PROXY": "http://proxy:3128", "http_proxy": "http://proxy:3128"}), \
                mock.patch("waypoint.tls.urlopen") as opened:
            verify.wait_ready("http://127.0.0.1:8123", server, timeout=5)
        (handler,) = opened.call_args.kwargs["handlers"]
        self.assertEqual(handler.proxies, {})

    def test_a_server_that_never_answers_times_out_with_the_address(self):
        server = mock.Mock(spec=subprocess.Popen)
        server.poll.return_value = None
        with self.assertRaisesRegex(RuntimeError, r"http://127\.0\.0\.1:1 after 0 seconds"):
            verify.wait_ready("http://127.0.0.1:1", server, timeout=0)

    def test_missing_packages_say_what_to_run(self):
        with mock.patch("os.path.isdir", return_value=False), mock.patch("builtins.print") as out:
            self.assertEqual(verify.run([]), 2)
        self.assertIn("npm ci", out.call_args.args[0])

    def test_without_libfaketime_it_stops_and_says_how_to_install_it(self):
        with mock.patch("os.path.isdir", return_value=True), mock.patch("os.path.isfile", return_value=True), \
                mock.patch("shutil.which", return_value="/usr/bin/node"), mock.patch.object(verify, "find_faketime", return_value=None), \
                mock.patch("builtins.print") as out, mock.patch("subprocess.run") as ran:
            self.assertEqual(verify.run([]), 2)
        self.assertIn("sudo apt-get install libfaketime", out.call_args.args[0])
        self.assertIn("macOS", out.call_args.args[0])
        ran.assert_not_called()


class JobsTests(unittest.TestCase):
    def test_the_default_is_the_cpu_count_capped_at_four(self):
        self.assertEqual([verify.default_jobs(n) for n in (0, 1, 2, 4, 16)], [1, 1, 2, 4, 4])
        with mock.patch("os.cpu_count", return_value=3):
            self.assertEqual(verify.default_jobs(), 3)
        with mock.patch("os.cpu_count", return_value=None):
            self.assertEqual(verify.default_jobs(), 1)

    def test_the_flag_beats_the_environment_which_beats_the_default(self):
        self.assertEqual(verify.resolve_jobs(2, {"VERIFY_JOBS": "3"}, cpus=8), 2)
        self.assertEqual(verify.resolve_jobs(None, {"VERIFY_JOBS": "3"}, cpus=8), 3)
        self.assertEqual(verify.resolve_jobs(None, {"VERIFY_JOBS": " "}, cpus=8), 4)
        self.assertEqual(verify.resolve_jobs(None, {}, cpus=2), 2)
        self.assertEqual(verify.resolve_jobs(1, {}, cpus=8), 1)

    def test_a_count_that_is_not_a_positive_whole_number_names_where_it_came_from(self):
        for flag, env, source in ((0, {}, "--jobs"), (-1, {}, "--jobs"), (None, {"VERIFY_JOBS": "many"}, "VERIFY_JOBS"), (None, {"VERIFY_JOBS": "0"}, "VERIFY_JOBS")):
            with self.assertRaisesRegex(ValueError, source):
                verify.resolve_jobs(flag, env)

    def test_run_refuses_a_bad_count_before_starting_anything(self):
        with mock.patch("os.path.isdir", return_value=True), mock.patch("os.path.isfile", return_value=True), \
                mock.patch("shutil.which", return_value="/usr/bin/node"), mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                mock.patch.object(verify, "start_instances") as started, mock.patch("builtins.print") as out:
            self.assertEqual(verify.run([], 0), 2)
        self.assertIn("--jobs", out.call_args.args[0])
        started.assert_not_called()

    def test_the_browser_gets_every_server_address_the_flows_and_the_pages(self):
        command = verify.node_command("node", "/app/frontend", ["http://127.0.0.1:1", "http://127.0.0.1:2"], ["trips"], ["add-trip"])
        self.assertEqual([command[i + 1] for i, a in enumerate(command) if a == "--url"], ["http://127.0.0.1:1", "http://127.0.0.1:2"])
        self.assertEqual(command[command.index("--flow") + 1], "add-trip")
        self.assertEqual(command[-1], "trips")
        self.assertEqual(command[command.index("--now") + 1], verify.FROZEN_NOW_ISO)


class InstanceTests(unittest.TestCase):
    def setUp(self):
        self.made = demo_databases(self)

    def fakes(self, root, ready=None):
        seeded = []

        def seed(command, env, **_):
            seeded.append(env["WAYPOINT_DATA"])
            with open(os.path.join(env["WAYPOINT_DATA"], "secret.key"), "w") as f:
                f.write("made while seeding")
            return mock.Mock(returncode=0, stdout="", stderr="")

        self.servers = []

        def start(*args, **kwargs):
            self.servers.append(mock.Mock(spec=REAL_POPEN, returncode=None))
            return self.servers[-1]

        popen = mock.Mock(side_effect=start)
        ports = iter(range(9101, 9110))
        return seeded, mock.patch("subprocess.run", side_effect=seed), mock.patch("subprocess.Popen", popen), \
            mock.patch.object(verify, "free_port", side_effect=lambda: next(ports)), mock.patch.object(verify, "wait_ready", side_effect=ready), popen

    def test_every_server_gets_its_own_database_made_from_one_seed_and_its_own_port(self):
        with tempfile.TemporaryDirectory() as root:
            seeded, run, popen_patch, port, ready, popen = self.fakes(root)
            with run, popen_patch, port, ready:
                instances = verify.start_instances(root, 3, "/lib/f.so", ADMIN, [])
            self.assertEqual(len(seeded), 1)
            self.assertEqual([i.url for i in instances], ["http://127.0.0.1:9101", "http://127.0.0.1:9102", "http://127.0.0.1:9103"])
            self.assertEqual(len({i.data for i in instances}), 3)
            for instance in instances:
                with open(os.path.join(instance.data, "secret.key")) as f:
                    self.assertEqual(f.read(), "made while seeding")
            names = [verify.marked_database(i.data) for i in instances]
            self.assertEqual(len(set(names)), 3)
            self.assertTrue(all(n.startswith(demo_database.PREFIX) for n in names))
            template = self.made[0][1]
            self.assertEqual(self.made[:1], [("create", template, None)])
            self.assertEqual([m for m in self.made if m[0] == "create" and m[2]], [("create", n, template) for n in names])
            self.assertEqual(self.made[-1], ("drop", template))
            urls = [call.kwargs["env"]["DATABASE_URL"] for call in popen.call_args_list]
            self.assertEqual(urls, [f"postgresql://admin:pw@127.0.0.1:5432/{n}" for n in names])
            datas = [call.kwargs["env"]["WAYPOINT_DATA"] for call in popen.call_args_list]
            self.assertEqual(datas, [i.data for i in instances])
            self.assertTrue(all(call.kwargs["env"]["FAKETIME"] == verify.FROZEN_NOW for call in popen.call_args_list))

    def test_every_server_gets_a_throwaway_key_for_its_own_address(self):
        with tempfile.TemporaryDirectory() as root:
            _, run, popen_patch, port, ready, popen = self.fakes(root)
            with run, popen_patch, port, ready:
                instances = verify.start_instances(root, 2, "/lib/f.so", ADMIN, [], "jane")
            self.assertEqual(len(instances), 3)
            envs = [call.kwargs["env"] for call in popen.call_args_list]
            self.assertTrue(all(maps.KEY_FILE_ENV in e for e in envs))
            self.assertEqual([e[maps.PUBLIC_URL_ENV] for e in envs], [i.url for i in instances])
            self.assertEqual(len({e[maps.KEY_FILE_ENV] for e in envs}), 3)
            self.assertTrue(all(maps.FLAG_ENV not in e for e in envs))

    def test_the_last_server_alone_has_no_key_when_a_flow_asks_for_none(self):
        with tempfile.TemporaryDirectory() as root:
            _, run, popen_patch, port, ready, popen = self.fakes(root)
            with run, popen_patch, port, ready:
                instances = verify.start_instances(root, 2, "/lib/f.so", ADMIN, [], None, True)
            self.assertEqual(len(instances), 3)
            envs = [call.kwargs["env"] for call in popen.call_args_list]
            self.assertEqual([maps.KEY_FILE_ENV in e for e in envs], [True, True, False])
            self.assertEqual([maps.PUBLIC_URL_ENV in e for e in envs], [True, True, False])
            self.assertEqual(envs[1][maps.PUBLIC_URL_ENV], instances[1].url)

    def test_a_signed_in_server_and_a_server_with_no_key_can_both_be_started(self):
        with tempfile.TemporaryDirectory() as root:
            _, run, popen_patch, port, ready, popen = self.fakes(root)
            with run, popen_patch, port, ready:
                instances = verify.start_instances(root, 1, "/lib/f.so", ADMIN, [], "jane", True)
            envs = [call.kwargs["env"] for call in popen.call_args_list]
            self.assertEqual(len(instances), 3)
            self.assertEqual([maps.KEY_FILE_ENV in e for e in envs], [True, True, False])
            self.assertEqual([verify.SIGNED_IN_ENV in e for e in envs], [False, True, False])

    def test_one_server_is_served_from_the_seeded_folder_itself(self):
        with tempfile.TemporaryDirectory() as root:
            seeded, run, popen_patch, port, ready, _ = self.fakes(root)
            with run, popen_patch, port, ready:
                (only,) = verify.start_instances(root, 1, "/lib/f.so", ADMIN, [])
            self.assertEqual(seeded, [only.data])

    def test_a_server_that_does_not_come_up_stops_the_others_and_says_which(self):
        with tempfile.TemporaryDirectory() as root:
            def ready(url, server, timeout=60):
                if url.endswith("9102"):
                    raise RuntimeError("the server exited with code 3 before it was ready")

            _, run, popen_patch, port, patched, _ = self.fakes(root, ready)
            with run, popen_patch, port, patched:
                with self.assertRaisesRegex(RuntimeError, "exited with code 3"):
                    verify.start_instances(root, 2, "/lib/f.so", ADMIN, [])
            self.assertEqual(len(self.servers), 2)
            for server in self.servers:
                server.terminate.assert_called_once()

    def test_a_failed_seed_is_reported_with_its_output(self):
        self.made.clear()
        with tempfile.TemporaryDirectory() as root, mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="out", stderr="err")), \
                mock.patch("subprocess.Popen") as popen:
            with self.assertRaisesRegex(RuntimeError, "couldn't fill the demo database:\nouterr"):
                verify.start_instances(root, 2, "/lib/f.so", ADMIN, [])
        popen.assert_not_called()


class FrozenClockTests(unittest.TestCase):
    def test_the_library_is_found_where_debian_puts_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = os.path.join(tmp, "libfaketime.so.1")
            self.assertIsNone(verify.find_faketime((library,)))
            open(library, "w").close()
            self.assertEqual(verify.find_faketime(("/nowhere/x.so", library)), library)

    def test_the_server_and_the_seed_run_on_one_fixed_date_in_one_zone(self):
        env = verify.frozen_env({"PATH": "/bin", "TZ": "America/Denver"}, "/lib/libfaketime.so.1")
        self.assertEqual((env["LD_PRELOAD"], env["FAKETIME"], env["TZ"]), ("/lib/libfaketime.so.1", verify.FROZEN_NOW, "UTC"))
        self.assertEqual(env["PATH"], "/bin")

    def test_the_real_monotonic_clock_is_left_alone_so_waits_and_the_gil_keep_real_time(self):
        env = verify.frozen_env({}, "/lib/libfaketime.so.1")
        self.assertEqual((env["FAKETIME_DONT_FAKE_MONOTONIC"], env["FAKETIME_FORCE_MONOTONIC_FIX"]), ("1", "0"))

    @unittest.skipUnless(verify.find_faketime(), "libfaketime isn't installed")
    def test_threads_under_the_frozen_clock_take_turns_at_the_normal_switch_interval(self):
        two_busy_threads = (
            "import threading, time\n"
            "last, handoffs, end = [None], [0], time.monotonic() + 0.3\n"
            "def spin(me):\n"
            "    while time.monotonic() < end:\n"
            "        if last[0] != me:\n"
            "            last[0] = me\n"
            "            handoffs[0] += 1\n"
            "threads = [threading.Thread(target=spin, args=(n,)) for n in range(2)]\n"
            "[t.start() for t in threads]\n"
            "[t.join() for t in threads]\n"
            "print(time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime()))\n"
            "print(handoffs[0])\n")
        with tempfile.TemporaryDirectory() as tmp:
            env = verify.frozen_env(verify.clean_env(tmp), verify.find_faketime())
            done = subprocess.run([sys.executable, "-c", two_busy_threads], env=env, capture_output=True, text=True, timeout=60, check=True)
        clock, handoffs = done.stdout.split()[-3:-1], done.stdout.split()[-1]
        self.assertEqual(" ".join(clock), verify.FROZEN_NOW, "the threads ran under the frozen clock")
        self.assertLess(int(handoffs), 600, "with the switch interval working, 0.3 s of two busy threads hands the GIL over about 60 times")

    @unittest.skipUnless(verify.find_faketime(), "libfaketime isn't installed")
    def test_an_idle_server_under_the_frozen_clock_uses_almost_no_cpu(self):
        idle_server = (
            "import select, time\n"
            "from waypoint.server import handler\n"
            "httpd = handler.Server(('127.0.0.1', 0), handler.Handler)\n"
            "start = time.process_time()\n"
            "select.select([], [], [], 1.5)\n"
            "print(time.process_time() - start)\n"
            "httpd.server_close()\n")
        with tempfile.TemporaryDirectory() as tmp:
            env = verify.frozen_env(verify.clean_env(tmp), verify.find_faketime())
            done = subprocess.run([sys.executable, "-c", idle_server], env=env, cwd=verify.ROOT, capture_output=True, text=True, timeout=60, check=True)
        self.assertLess(float(done.stdout.split()[-1]), 0.3, "idle for 1.5 s, the server's threads use about none of it; a spinning one uses all of it")

    def test_the_browser_gets_the_same_date_as_the_server(self):
        self.assertEqual(verify.FROZEN_NOW_ISO, verify.FROZEN_NOW.replace(" ", "T") + "Z")

    def test_images_go_to_the_docs_assets_and_the_report_stays_in_artifacts(self):
        self.assertTrue(verify.IMAGES.endswith(os.path.join("docs", "src", "assets", "screenshots")))
        self.assertTrue(verify.OUT.endswith(os.path.join("artifacts", "verify")))


class ControlSessionTests(unittest.TestCase):
    def test_every_route_that_changes_data_is_under_api_which_the_control_session_guards(self):
        from waypoint.server import routes
        self.assertEqual([path for method, path, _ in routes.ROUTES if method != "GET" and not path.startswith("/api/")], [])

    def setUp(self):
        self.made = demo_databases(self)

    def test_seed_runs_run_py_demo_frozen_in_a_new_folder_on_a_database_of_its_own(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)) as ran:
            self.assertEqual(verify.seed(["--data", os.path.join(tmp, "seed")]), 0)
            argv, env = ran.call_args.args[0], ran.call_args.kwargs["env"]
            self.assertEqual(argv[-1], "demo")
            self.assertEqual((env["FAKETIME"], env["WAYPOINT_DATA"], env["LD_PRELOAD"]), (verify.FROZEN_NOW, os.path.join(tmp, "seed"), "/lib/f.so"))
            name = verify.marked_database(os.path.join(tmp, "seed"))
            self.assertTrue(name.startswith(demo_database.PREFIX))
            self.assertEqual(env["DATABASE_URL"], f"postgresql://admin:pw@127.0.0.1:5432/{name}")
            self.assertEqual(self.made, [("create", name, None)])
            self.assertTrue(os.path.isdir(os.path.join(tmp, "seed")))

    def test_seed_without_a_postgres_says_how_to_get_one_and_makes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                mock.patch.dict(os.environ, {"DATABASE_URL": ""}), mock.patch("subprocess.run") as ran, mock.patch("builtins.print") as out:
            self.assertEqual(verify.seed(["--data", os.path.join(tmp, "seed")]), 2)
            self.assertFalse(os.path.exists(os.path.join(tmp, "seed")))
        self.assertIn("make db-up", out.call_args.args[0])
        ran.assert_not_called()
        self.assertEqual(self.made, [])

    def test_seed_with_a_postgres_that_does_not_answer_says_so(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                mock.patch.object(demo_database, "unreachable", return_value="connection refused"), mock.patch("builtins.print") as out:
            self.assertEqual(verify.seed(["--data", os.path.join(tmp, "seed")]), 2)
        self.assertIn("connection refused", out.call_args.args[0])

    def test_seed_never_goes_on_top_of_data_that_is_there_and_needs_the_clock(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("subprocess.run") as ran, mock.patch("sys.stderr"):
            with mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"):
                self.assertEqual(verify.seed(["--data", tmp]), 2)
            with mock.patch.object(verify, "find_faketime", return_value=None):
                self.assertEqual(verify.seed(["--data", os.path.join(tmp, "new")]), 2)
            ran.assert_not_called()

    def test_a_seed_that_fails_leaves_no_folder_and_no_database(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="boom")), mock.patch("sys.stderr"):
            self.assertEqual(verify.seed(["--data", os.path.join(tmp, "seed")]), 2)
            self.assertFalse(os.path.exists(os.path.join(tmp, "seed")))
        self.assertEqual([m[0] for m in self.made], ["create", "drop"])

    def serve(self, tmp, **popen):
        seed = os.path.join(tmp, "seed")
        os.mkdir(seed)
        verify.mark_demo(seed, "waypoint_verify_seeded")
        data = os.path.join(tmp, "data")
        server = mock.Mock(spec=REAL_POPEN)
        server.wait.return_value = popen.get("code", 0)
        with mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), mock.patch.object(verify, "die_with_parent") as dies, \
                mock.patch("subprocess.Popen", return_value=server) as started, mock.patch("os.chdir"), mock.patch("os.dup2"), \
                mock.patch("signal.signal"), mock.patch.dict("os.environ", {"OIDC_ISSUER": "https://idp"}):
            code = verify.serve(["--parent", "42", "--seed", seed, "--data", data, "--port", "9200"])
        dies.assert_called_once_with(42)
        return code, started, data

    def test_serve_makes_a_database_from_the_seed_runs_the_server_on_it_and_drops_it_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, started, data = self.serve(tmp)
            self.assertEqual(code, 0)
            command, env = started.call_args.args[0], started.call_args.kwargs["env"]
            self.assertEqual(command[-4:], ["--host", "127.0.0.1", "--port", "9200"])
            self.assertEqual((env["WAYPOINT_DATA"], env["FAKETIME"], env["HTTPS_PROXY"]), (data, verify.FROZEN_NOW, verify.NO_OUTSIDE))
            self.assertFalse({"OIDC_ISSUER"} & set(env))
            (_, name, template), (dropped, gone) = self.made
            self.assertEqual((template, dropped, gone), ("waypoint_verify_seeded", "drop", name))
            self.assertEqual(env["DATABASE_URL"], f"postgresql://admin:pw@127.0.0.1:5432/{name}")
            self.assertFalse(os.path.exists(data))

    def test_serve_refuses_a_folder_that_exists_and_does_not_remove_it(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                mock.patch.object(verify, "die_with_parent"), mock.patch("subprocess.Popen") as started, mock.patch("signal.signal"), mock.patch("sys.stderr"):
            seed = os.path.join(tmp, "seed")
            os.mkdir(seed)
            verify.mark_demo(seed, "waypoint_verify_seeded")
            self.assertEqual(verify.serve(["--parent", "42", "--seed", seed, "--data", tmp, "--port", "9200"]), 2)
            self.assertTrue(os.path.isdir(tmp))
            started.assert_not_called()
        self.assertEqual(self.made, [])

    def test_drop_removes_the_seeds_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            verify.mark_demo(tmp, "waypoint_verify_seeded")
            self.assertEqual(verify.drop(["--data", tmp]), 0)
        self.assertEqual(self.made, [("drop", "waypoint_verify_seeded")])

    def test_a_child_whose_parent_is_already_gone_is_sent_the_signal(self):
        with mock.patch("os.getppid", return_value=1), mock.patch("os.kill") as kill:
            verify.die_with_parent(parent=4242)
        kill.assert_called_once_with(os.getpid(), verify.signal.SIGTERM)
        with mock.patch("os.getppid", return_value=4242), mock.patch("os.kill") as kill:
            verify.die_with_parent(parent=4242)
        kill.assert_not_called()

    def test_a_running_verify_is_found_by_its_command_line(self):
        self.assertTrue(verify.is_verify(["node", "/r/frontend/verify/verify.mjs", "--url", "x"]))
        self.assertTrue(verify.is_verify(["python", "/r/run.py", "verify", "trips"]))
        self.assertFalse(verify.is_verify(["python", "/r/run.py", "--port", "1"]))
        self.assertFalse(verify.is_verify(["node", "/r/frontend/verify/control-daemon.mjs", "--dir", "d"]))
        with tempfile.TemporaryDirectory() as proc:
            for pid, argv in ((11, ["python", "run.py", "--port", "1"]), (12, ["node", "/r/frontend/verify/verify.mjs"])):
                os.makedirs(os.path.join(proc, str(pid)))
                with open(os.path.join(proc, str(pid), "cmdline"), "wb") as f:
                    f.write("\0".join(argv).encode())
            self.assertIn("pid 12", verify.verify_running(proc) or "")
            os.remove(os.path.join(proc, "12", "cmdline"))
            self.assertIsNone(verify.verify_running(proc))
        self.assertIsNone(verify.verify_running("/no/such/proc"))

    def test_status_reports_the_clock_the_load_and_a_running_verify(self):
        with mock.patch.object(verify, "busy_now", return_value=2.0), mock.patch.object(verify, "verify_running", return_value=None), \
                mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"):
            got = verify.status()
        self.assertEqual((got["frozen_now"], got["frozen_now_iso"], got["busy"], got["busy_limit"], got["verify_running"]),
                         (verify.FROZEN_NOW, verify.FROZEN_NOW_ISO, True, verify.BUSY, None))
        json.dumps(got)
        self.assertEqual(set(got["database"]), {"set", "reachable", "detail"})
        with mock.patch.object(verify, "busy_now", return_value=0.5), mock.patch.object(verify, "verify_running", return_value=None):
            self.assertFalse(verify.status()["busy"])

    def test_the_control_commands_run_from_the_command_line(self):
        out = subprocess.run([sys.executable, "-m", "waypoint.verify", "status"], cwd=verify.ROOT, capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out)["frozen_now"], verify.FROZEN_NOW)
        self.assertEqual(json.loads(out)["database"]["set"], bool(os.environ.get("DATABASE_URL")))
        usage = subprocess.run([sys.executable, "-m", "waypoint.verify"], cwd=verify.ROOT, capture_output=True, text=True)
        self.assertEqual(usage.returncode, 1)
        self.assertIn("usage: python -m waypoint.verify serve", usage.stderr)


class SignedInTests(unittest.TestCase):
    def setUp(self):
        self.made = demo_databases(self)

    def test_the_names_and_the_marker_are_the_ones_the_server_checks(self):
        from waypoint import oidc
        self.assertEqual((verify.SIGNED_IN_ENV, verify.DEMO_MARKER, set(verify.SIGNED_IN_AS)), (oidc.VERIFY_AS, oidc.VERIFY_MARKER, set(oidc.VERIFY_SUBS)))

    def test_nothing_signs_in_unless_asked(self):
        env = verify.frozen_env(verify.clean_env("/tmp/demo", {"PATH": "/bin"}), "/lib/f.so")
        self.assertEqual(verify.signed_in_env(env, None), env)
        self.assertNotIn(verify.SIGNED_IN_ENV, env)

    def test_the_setting_in_the_callers_environment_never_reaches_a_server(self):
        env = verify.clean_env("/tmp/demo", {"PATH": "/bin", verify.SIGNED_IN_ENV: "jane"})
        self.assertNotIn(verify.SIGNED_IN_ENV, env)

    def test_a_named_member_is_set_and_any_other_name_is_refused(self):
        self.assertEqual(verify.signed_in_env({"A": "1"}, "sam"), {"A": "1", verify.SIGNED_IN_ENV: "sam"})
        for who in ("admin", "demo-jane", ""):
            with self.assertRaises(ValueError):
                verify.signed_in_env({}, who)

    def test_serve_signs_in_only_with_the_option_and_only_for_a_known_member(self):
        def served(*extra):
            server = mock.Mock(spec=REAL_POPEN)
            server.wait.return_value = 0
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                    mock.patch.object(verify, "die_with_parent"), mock.patch("subprocess.Popen", return_value=server) as started, \
                    mock.patch("os.chdir"), mock.patch("os.dup2"), mock.patch("signal.signal"), \
                    mock.patch.dict("os.environ", {verify.SIGNED_IN_ENV: "jane"}):
                seed = os.path.join(tmp, "seed")
                os.mkdir(seed)
                verify.mark_demo(seed, "waypoint_verify_seeded")
                verify.serve(["--parent", "42", "--seed", seed, "--data", os.path.join(tmp, "data"), "--port", "9200", *extra])
                return started.call_args.kwargs["env"]
        self.assertNotIn(verify.SIGNED_IN_ENV, served())
        self.assertEqual(served("--signed-in", "sam")[verify.SIGNED_IN_ENV], "sam")
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            served("--signed-in", "root")

    def test_seeded_data_carries_the_marker_that_lets_the_server_honour_the_setting(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)):
            data = os.path.join(tmp, "seed")
            self.assertEqual(verify.seed(["--data", data]), 0)
            self.assertTrue(os.path.isfile(os.path.join(data, verify.DEMO_MARKER)))

    def test_a_signed_in_server_is_started_only_when_a_selected_flow_asks_for_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("a.json", {"name": "a", "steps": []}), ("b.json", {"name": "b", "signed_in": False, "steps": []}), ("bad.json", "[")):
                with open(os.path.join(tmp, name), "w") as f:
                    f.write(body if isinstance(body, str) else json.dumps(body))
            need = lambda pages=None, only=None: verify.flows_need_signed_in(pages, only, tmp)
            self.assertFalse(need())
            with open(os.path.join(tmp, "c.json"), "w") as f:
                json.dump({"name": "c", "page": "trips", "signed_in": True, "steps": []}, f)
            with open(os.path.join(tmp, "d.json"), "w") as f:
                json.dump({"name": "d", "signed_in": True, "steps": []}, f)
            self.assertTrue(need())
            self.assertTrue(need(None, ["c"]))
            self.assertFalse(need(None, ["a"]))
            self.assertTrue(need(["trips"]))
            self.assertTrue(need(["upcoming"]))
            self.assertFalse(need(["settings"]))
            self.assertFalse(need(["settings"], ["a"]))
            self.assertTrue(need(["settings"], ["c"]))
        self.assertFalse(verify.flows_need_signed_in(None, None, "/no/such/folder"))

    def test_a_signed_in_server_is_started_for_a_page_that_needs_one(self):
        self.assertTrue(verify.pages_need_signed_in())
        self.assertTrue(verify.pages_need_signed_in(["trip"]))
        self.assertTrue(verify.pages_need_signed_in(["trip"], ["a"]))
        self.assertFalse(verify.pages_need_signed_in(["trips", "settings"]))
        self.assertFalse(verify.pages_need_signed_in([], ["a"]))
        self.assertFalse(verify.pages_need_signed_in(None, ["a"]))

    def test_the_signed_pages_are_the_ones_the_browser_side_opens_signed_in(self):
        with open(os.path.join(verify.ROOT, "frontend", "verify", "verify.mjs")) as f:
            found = re.search(r"export const SIGNED_PAGES = \[([^\]]*)\]", f.read())
        assert found is not None
        self.assertEqual(tuple(json.loads(f"[{found.group(1)}]")), verify.SIGNED_PAGES)

    def test_the_node_command_names_the_signed_in_server_only_when_there_is_one(self):
        plain = verify.node_command("node", "/f", ["http://a"], [], [])
        self.assertNotIn("--signed-url", plain)
        both = verify.node_command("node", "/f", ["http://a"], [], [], "http://b")
        self.assertEqual(both[both.index("--signed-url") + 1], "http://b")

    def test_a_server_with_no_key_is_started_only_when_a_selected_flow_asks_for_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in (("a.json", {"name": "a", "steps": []}), ("b.json", {"name": "b", "page": "trips", "mapkit": "none", "steps": []}),
                               ("c.json", {"name": "c", "page": "settings", "mapkit": "error", "steps": []})):
                with open(os.path.join(tmp, name), "w") as f:
                    json.dump(body, f)
            need = lambda pages=None, only=None: verify.flows_need_no_key(pages, only, tmp)
            self.assertTrue(need())
            self.assertTrue(need(None, ["b"]))
            self.assertFalse(need(None, ["a"]))
            self.assertFalse(need(None, ["c"]))
            self.assertTrue(need(["trips"]))
            self.assertFalse(need(["settings"]))
            self.assertFalse(verify.flows_need_signed_in(None, None, tmp))
        self.assertFalse(verify.flows_need_no_key(None, None, "/no/such/folder"))

    def test_a_server_gets_a_throwaway_key_and_the_default_flag_unless_it_is_to_have_none(self):
        with tempfile.TemporaryDirectory() as root:
            env = verify.mapkit_env({"A": "1"}, root, "http://127.0.0.1:9")
            self.assertEqual(verify.mapkit_env({"A": "1"}, root, None), {"A": "1"})
            self.assertNotIn(maps.FLAG_ENV, env)
            self.assertEqual((env[maps.KEY_ID_ENV], env[maps.TEAM_ID_ENV], env[maps.PUBLIC_URL_ENV]), (verify.MAPKIT_KEY_ID, verify.MAPKIT_TEAM_ID, "http://127.0.0.1:9"))
            with open(env[maps.KEY_FILE_ENV], "rb") as f:
                self.assertIn(b"PRIVATE KEY", f.read())
            with mock.patch.dict(os.environ, env):
                self.assertTrue(maps.enabled())

    def test_the_node_command_names_the_server_with_no_key_only_when_there_is_one(self):
        self.assertNotIn("--no-key-url", verify.node_command("node", "/f", ["http://a"], [], []))
        self.assertNotIn("--mapkit-url", verify.node_command("node", "/f", ["http://a"], [], [], None, "http://c"))
        command = verify.node_command("node", "/f", ["http://a"], [], [], None, "http://c")
        self.assertEqual(command[command.index("--no-key-url") + 1], "http://c")

    def test_a_served_session_gets_a_key_for_its_port_unless_it_is_asked_for_none(self):
        demo_databases(self)
        with tempfile.TemporaryDirectory() as root:
            seed = os.path.join(root, "seed")
            os.mkdir(seed)
            verify.mark_demo(seed, "waypoint_verify_seeded")
            server = mock.Mock(spec=REAL_POPEN)
            server.wait.return_value = 0
            execed: dict[str, dict[str, str]] = {}
            for flags, keyed in (([], True), (["--no-key"], False)):
                data = os.path.join(root, f"data-{len(flags)}")
                with mock.patch.object(verify, "find_faketime", return_value="/lib/f.so"), mock.patch.object(verify, "die_with_parent"), \
                        mock.patch("signal.signal"), mock.patch("os.dup2"), mock.patch("os.chdir"), mock.patch("subprocess.Popen", side_effect=lambda c, env, **_: execed.update(env=env) or server):
                    verify.serve(["--parent", "1", "--seed", seed, "--data", data, "--port", "9345", *flags])
                env = execed["env"]
                self.assertEqual(maps.KEY_FILE_ENV in env, keyed)
                if keyed:
                    self.assertEqual(env[maps.PUBLIC_URL_ENV], "http://127.0.0.1:9345")


if __name__ == "__main__":
    unittest.main()
