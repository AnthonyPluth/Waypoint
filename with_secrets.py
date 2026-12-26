#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from typing import NoReturn

APP = "Waypoint"
REQUIRED = ("DATABASE_URL",)
SECRET_KEY = "WAYPOINT_SECRET_KEY"
SECRET_KEY_FILE = "secret.key"
DATA_DIR = "WAYPOINT_DATA"

CREDENTIAL_FILE = "/run/secrets/infisical"
CLIENT_ID = "INFISICAL_UNIVERSAL_AUTH_CLIENT_ID"
CLIENT_SECRET = "INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET"
ACCESS_TOKEN = "INFISICAL_UNIVERSAL_AUTH_ACCESS_TOKEN"

DOMAIN = "INFISICAL_DOMAIN"
PROJECT_ID = "INFISICAL_PROJECT_ID"
ENVIRONMENT = "INFISICAL_ENVIRONMENT"
SECRET_PATH = "INFISICAL_SECRET_PATH"
SETTINGS = (DOMAIN, PROJECT_ID, ENVIRONMENT, SECRET_PATH)

KEPT_NAMES = ("PATH", "HOME")
KEPT_PREFIXES = ("PYTHON", "LD_", "INFISICAL_")

CLI = "infisical"
CLI_INHERITS = ("PATH", "HOME", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR")
CLI_SENDS_NOTHING_ELSEWHERE = {"INFISICAL_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "INFISICAL_DISABLE_UPDATE_CHECK": "1"}
HTTP_STATUS = re.compile(rb"(?:status-code=|Response Code: )(\d{3})\b")
CALL_TIMEOUT = 30
FIRST_WAIT = 1
LONGEST_WAIT = 60


class ConfigError(Exception):
    pass


class FetchFailed(Exception):
    pass


class Stopped(BaseException):
    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def read_credential() -> dict[str, str] | None:
    try:
        with open(CREDENTIAL_FILE, encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        if os.path.lexists(CREDENTIAL_FILE):
            raise ConfigError(f"{CREDENTIAL_FILE} is a link to a file that isn't there.") from None
        return None
    except IsADirectoryError:
        raise ConfigError(f"{CREDENTIAL_FILE} is a folder. Docker makes one when the host file it should mount doesn't exist.") from None
    except (OSError, UnicodeDecodeError):
        raise ConfigError(f"{CREDENTIAL_FILE} can't be read. It must be a text file that UID {os.getuid()} can read.") from None
    found = {}
    for number, line in enumerate(lines, 1):
        text = line.strip().removeprefix("export ").strip()
        if not text or text.startswith("#"):
            continue
        name, equals, value = text.partition("=")
        if not equals:
            raise ConfigError(f"Line {number} of {CREDENTIAL_FILE} isn't NAME=value.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        found[name.strip()] = value
    for name in (CLIENT_ID, CLIENT_SECRET):
        if not found.get(name) or not found[name].isprintable():
            raise ConfigError(f"{CREDENTIAL_FILE} doesn't hold a usable {name}.")
    return {name: found[name] for name in (CLIENT_ID, CLIENT_SECRET)}


def read_settings() -> dict[str, str]:
    settings = {name: os.environ.get(name, "").strip() for name in SETTINGS}
    for name in (DOMAIN, PROJECT_ID):
        if not settings[name]:
            raise ConfigError(f"{CREDENTIAL_FILE} is mounted, so {name} must be set.")
    if not re.match(r"https?://[^/]", settings[DOMAIN]):
        raise ConfigError(f"{DOMAIN} must be the full address of your Infisical, starting with https:// (or http://).")
    return settings | {ENVIRONMENT: settings[ENVIRONMENT] or "prod", SECRET_PATH: settings[SECRET_PATH] or "/"}


def ask_infisical(step: str, domain: str, credential: dict[str, str], *arguments: str) -> bytes:
    inherited = {name: os.environ[name] for name in CLI_INHERITS if name in os.environ}
    env = inherited | CLI_SENDS_NOTHING_ELSEWHERE | {DOMAIN: domain} | credential
    try:
        done = subprocess.run([CLI, *arguments, "--silent"], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=CALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise FetchFailed(f"Infisical didn't answer {step} within {CALL_TIMEOUT} s.") from None
    except OSError as e:
        raise ConfigError(f"The Infisical CLI can't be run ({e.strerror}).") from None
    if done.returncode != 0:
        status = HTTP_STATUS.search(done.stderr)
        if status:
            raise FetchFailed(f"Infisical answered {step} with HTTP {status[1].decode()}.")
        raise FetchFailed(f"No usable answer from Infisical to {step}. Is it running, and is {DOMAIN} right?")
    return done.stdout


def fetch(credential: dict[str, str], settings: dict[str, str]) -> dict[str, str]:
    token = ask_infisical("the sign-in", settings[DOMAIN], credential, "login", "--method=universal-auth", "--plain").decode("utf-8", "replace").strip()
    if not token.isprintable() or not token or " " in token:
        raise FetchFailed("Infisical answered the sign-in without a token.")
    exported = ask_infisical("the request for secrets", settings[DOMAIN], {ACCESS_TOKEN: token}, "export", "--format=json",
                             f"--projectId={settings[PROJECT_ID]}", f"--env={settings[ENVIRONMENT]}", f"--path={settings[SECRET_PATH]}")
    return read_secrets(exported)


def read_secrets(exported: bytes) -> dict[str, str]:
    secrets = {}
    ignored = 0
    try:
        for entry in json.loads(exported):
            if entry.get("secretValueHidden"):
                raise FetchFailed("Infisical hides the secrets' values from this machine identity: it needs permission to read them.")
            name, value = entry["key"], entry["value"]
            os.fsencode(name + value)
            if not name or "=" in name or "\0" in name + value:
                raise ValueError
            if name in KEPT_NAMES or name.startswith(KEPT_PREFIXES):
                ignored += 1
            else:
                secrets[name] = value
    except (AttributeError, KeyError, TypeError, ValueError):
        raise FetchFailed("Infisical's list of secrets couldn't be read.") from None
    if not secrets:
        raise FetchFailed("Infisical has no secrets to use in that project, environment and path.")
    log(f"Secrets read from Infisical: {len(secrets)}.")
    if ignored:
        log(f"Ignored {ignored} more: {', '.join(KEPT_NAMES)} and names starting with {', '.join(KEPT_PREFIXES)} can't come from Infisical.")
    return secrets


def fetch_until_it_works(credential: dict[str, str], settings: dict[str, str]) -> dict[str, str]:
    log(f"Getting {APP}'s secrets from Infisical.")
    wait = FIRST_WAIT
    while True:
        try:
            return fetch(credential, settings)
        except FetchFailed as failure:
            log(f"{failure} {APP} starts once it has its secrets; trying again in {wait} s.")
        time.sleep(wait)
        wait = min(wait * 2, LONGEST_WAIT)


def check_nothing_is_missing(env: dict[str, str]) -> None:
    for name in REQUIRED:
        if not env.get(name):
            raise ConfigError(f"{name} is in neither Infisical nor the container's environment.")
    data = env.get(DATA_DIR) or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    key_file = os.path.join(data, SECRET_KEY_FILE)
    if not env.get(SECRET_KEY) and not os.path.exists(key_file):
        raise ConfigError(f"{SECRET_KEY} is in neither Infisical nor the container's environment, and there is no {SECRET_KEY_FILE} in the data "
                          f"folder. {APP} would make a new key, and what was saved under the old one couldn't be read. Add {SECRET_KEY} to Infisical.")


def become(command: list[str], env: dict[str, str]) -> NoReturn:
    for python_ignores in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(python_ignores, signal.SIG_DFL)
    try:
        os.execvpe(command[0], command, env)
    except OSError as e:
        log(f"{command[0]} can't be run ({e.strerror}).")
        sys.exit(127 if isinstance(e, FileNotFoundError) else 126)


def stop(signum: int, _frame: object) -> NoReturn:
    raise Stopped(signum)


def main(command: list[str]) -> NoReturn:
    if not command:
        sys.exit("usage: with_secrets.py command [argument ...]")
    try:
        credential = read_credential()
        if credential is None:
            become(command, dict(os.environ))
        for asked_to_stop in (signal.SIGTERM, signal.SIGINT):
            signal.signal(asked_to_stop, stop)
        secrets = fetch_until_it_works(credential, read_settings())
        env = {name: value for name, value in os.environ.items() if name in SETTINGS or not name.startswith("INFISICAL_")} | secrets
        check_nothing_is_missing(env)
        become(command, env)
    except ConfigError as e:
        sys.exit(f"{APP} didn't start. {e}")
    except Stopped as e:
        log(f"Stopped before {APP} started.")
        sys.exit(128 + e.signum)


if __name__ == "__main__":
    main(sys.argv[1:])
