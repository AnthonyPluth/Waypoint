import base64
import errno
import functools
import gzip
import importlib
import importlib.machinery
import itertools
import json
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
KEY = "made-up-keychain-key-for-the-phone-tests"
NOT_ON_A_PHONE = ("cryptography", "cffi", "_cffi_backend", "psycopg", "psycopg_binary", "pywebpush", "py_vapid", "aiohttp", "greenlet", "jwt", "requests")
SOCKETS = ("socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo")


class Phone:
    def __init__(self, folder, key=KEY, start=True, **env):
        kept = {name: os.environ[name] for name in ("PATH", "HOME", "TZ", "LANG") if name in os.environ}
        self.process = subprocess.Popen([sys.executable, "-W", "ignore", "-m", "tests.phone_app"], cwd=ROOT, text=True, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**kept, **env})
        self.folder = str(folder)
        if start:
            self.ask("start", self.folder, key)

    def ask(self, what, *args):
        assert self.process.stdin is not None and self.process.stdout is not None and self.process.stderr is not None
        try:
            self.process.stdin.write(json.dumps([what, *args]) + "\n")
            self.process.stdin.flush()
            line = self.process.stdout.readline()
        except BrokenPipeError:
            line = ""
        if not line:
            raise AssertionError(f"the phone's process ended: {self.process.stderr.read()}")
        done = json.loads(line)
        if "error" in done:
            raise PhoneError(done["error"])
        return done["ok"]

    def handle(self, method, target, headers=None, body=b""):
        status, fields, raw = self.ask("handle", method, target, headers or {}, base64.b64encode(body).decode())
        return status, {name.lower(): value for name, value in fields}, base64.b64decode(raw)

    def req(self, method, path, body=None, headers=None):
        sent = {"Origin": "waypoint-local://waypoint.local", **({} if method == "GET" else {"X-Waypoint": "1"}), **(headers or {})}
        status, _, raw = self.handle(method, path, sent, b"" if body is None else json.dumps(body).encode())
        return status, json.loads(raw or b"{}")

    def close(self):
        out, err = self.process.communicate(timeout=30)
        return out + err


class PhoneError(Exception):
    pass


class _PurePython:
    @staticmethod
    def find_spec(name, path=None, target=None):
        found = importlib.machinery.PathFinder.find_spec(name, path, target)
        if found is not None and isinstance(found.loader, importlib.machinery.ExtensionFileLoader) and "site-packages" in (found.origin or ""):
            source = importlib.machinery.FileFinder(os.path.dirname(found.origin), (importlib.machinery.SourceFileLoader, [".py"])).find_spec(name)
            if source is None:
                raise ModuleNotFoundError(f"No module named {name!r}", name=name)
            return source
        return None


def _aes():
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    def aes_cbc(operation, key, iv, blocks):
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
        run = cipher.decryptor() if operation else cipher.encryptor()
        return run.update(blocks) + run.finalize()
    aes_cbc(1, bytes(16), bytes(16), aes_cbc(0, bytes(16), bytes(16), bytes(16)))
    return aes_cbc


def _like_an_iphone(with_cipher):
    aes = _aes() if with_cipher else None
    for name in [n for n in sys.modules if n.split(".")[0] in NOT_ON_A_PHONE]:
        del sys.modules[name]
    for name in NOT_ON_A_PHONE:
        sys.modules[name] = None
    sys.meta_path.insert(0, _PurePython)
    from waypoint.storage import phone_fernet
    with mock.patch.object(sys, "platform", "ios"):
        importlib.import_module("waypoint.storage.fernet")
    if aes is not None:
        phone_fernet.aes_cbc = aes


def _with_a_first_start_that_fails():
    from waypoint.server import phone
    ours = phone.settle_saved_data

    def failing():
        phone.settle_saved_data = ours
        raise RuntimeError("a made-up problem")
    phone.settle_saved_data = failing


def _in_a_test_folder(shell, migrations):
    from waypoint.server import static
    from waypoint.storage import db
    if shell:
        static.STATIC, static.APP_DIR = shell, os.path.join(shell, "app")
        static.APP_INDEX = os.path.join(static.APP_DIR, "index.html")
    if migrations:
        ours = db.alembic_config

        def with_a_later_one(connection=None):
            cfg = ours(connection)
            cfg.set_main_option("script_location", migrations)
            return cfg
        db.alembic_config = with_a_later_one


def break_once(place, nth, how):
    module, _, attribute = place.partition(":")
    *owners, name = attribute.split(".")
    owner = functools.reduce(getattr, owners, importlib.import_module(module))
    ours, calls = getattr(owner, name), itertools.count(1)

    def breaking(*args, **kwargs):
        if next(calls) != nth:
            return ours(*args, **kwargs)
        setattr(owner, name, ours)
        if how == "after":
            ours(*args, **kwargs)
        if how != "raise":
            os._exit(9)
        raise RuntimeError("a made-up problem")
    setattr(owner, name, breaking)


def no_room_for_a_copy():
    from waypoint.storage import backup
    ours = backup.dump

    def full(_conn):
        backup.dump = ours
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
    backup.dump = full


def _answers(sockets):
    from waypoint.domain import reminders
    from waypoint.server import jobs, phone
    from waypoint.storage import backup, db, lockedkey

    def handle(method, target, headers, body):
        status, fields, raw = phone.handle(method, target, headers, base64.b64decode(body))
        return status, fields, base64.b64encode(raw).decode()

    def at_once(requests):
        out = [None] * len(requests)

        def one(n, request):
            out[n] = handle(*request)
        threads = [threading.Thread(target=one, args=(n, r)) for n, r in enumerate(requests)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return out

    def restored_while_another_tidies(request):
        finish, tidy = backup._finish_phone_copy, backup.tidy_phone_copies
        reached, tidied, statuses = threading.Event(), threading.Event(), []
        second = threading.Thread(target=lambda: statuses.append(handle(*request)[0]))

        def finishing(unfinished):
            if threading.current_thread() is second:
                reached.set()
                tidied.wait(5)
            return finish(unfinished)

        def tidying(directory):
            if second.ident is None:
                second.start()
                reached.wait(2)
            tidy(directory)
            tidied.set()
        with mock.patch.multiple(backup, _finish_phone_copy=finishing, tidy_phone_copies=tidying):
            statuses.append(handle(*request)[0])
            second.join()
        return statuses

    def planned_while_it_restores(request, clock, handed):
        finish, planned, kept = backup._finish_phone_copy, [], []
        others = [threading.Thread(target=lambda: planned.append(json.loads(phone.coming_reminders(clock, "[]", 64)))),
                  threading.Thread(target=lambda: kept.append(phone.reminders_handed(clock, handed)))]

        def finishing(unfinished):
            for other in others:
                other.start()
                other.join(0.2)
            return finish(unfinished)
        with mock.patch.object(backup, "_finish_phone_copy", finishing):
            status = handle(*request)[0]
        for other in others:
            other.join()
        return status, planned, len(kept)

    def make_backup(password):
        name, raw = phone.make_backup(password)
        return name, base64.b64encode(raw).decode()

    def written_while_it_saves(password):
        written = []

        def writing_first(ours):
            def then(*args, **kwargs):
                phone.backup_saved()
                written.append(ours.__name__)
                return ours(*args, **kwargs)
            return then
        with mock.patch.object(lockedkey, "_box", writing_first(lockedkey._box)), mock.patch.object(gzip, "compress", writing_first(gzip.compress)):
            phone.make_backup(password)
        return written

    given = []

    def read_as(answer):
        def reader(text):
            given.append(text)
            return json.dumps(answer)
        phone.use_reader(reader)

    def push_to_a_browser():
        with db.session() as conn:
            jobs.push_sender(conn)(reminders.Device(1, "https://push.example.com/a", "a", "b"), {"title": "Waypoint"})

    def loaded():
        found = {m.__name__.split(".")[0]: getattr(m, "__file__", None) or "" for m in list(sys.modules.values()) if m is not None}
        return sorted(name for name, file in found.items() if "site-packages" in file)

    def room_with(free, folder):
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=free)) as asked:
            return phone.has_room(folder), [args.args[0] for args in asked.call_args_list]
    return {"start": phone.start, "stop": phone.stop, "has_room": phone.has_room, "room_with": room_with, "seed_demo": phone.seed_demo, "handle": handle, "make_backup": make_backup, "written_while_it_saves": written_while_it_saves, "backup_saved": phone.backup_saved, "coming_reminders": phone.coming_reminders, "reminders_handed": phone.reminders_handed, "planned_while_it_restores": planned_while_it_restores, "break_once": break_once, "no_room_for_a_copy": no_room_for_a_copy, "at_once": at_once, "restored_while_another_tidies": restored_while_another_tidies, "sockets": lambda: list(sockets), "on_phone": db.on_phone, "read_as": read_as, "given": lambda: list(given), "push_to_a_browser": push_to_a_browser,
            "threads": lambda: [t.name for t in threading.enumerate()], "loaded": loaded}


def main():
    replies, sys.stdout = sys.stdout, sys.stderr
    sockets = []
    sys.addaudithook(lambda event, args: sockets.append(event) if event in SOCKETS else None)
    _like_an_iphone(os.environ.get("PHONE_WITHOUT_A_CIPHER") != "1")
    _in_a_test_folder(os.environ.get("PHONE_SHELL"), os.environ.get("PHONE_MIGRATIONS"))
    if os.environ.get("PHONE_FAILS_ONCE") == "1":
        _with_a_first_start_that_fails()
    answers = _answers(sockets)
    for line in sys.stdin:
        what, *args = json.loads(line)
        try:
            done = {"ok": answers[what](*args)}
        except Exception as e:
            traceback.print_exc()
            done = {"error": f"{type(e).__name__}: {e}"}
        print(json.dumps(done), file=replies, flush=True)


if __name__ == "__main__":
    main()
