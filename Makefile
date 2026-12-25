# `make check` runs every check once: ruff, mypy, import-linter, Waypoint's own Semgrep rules, the fleet checks, the
# feature map's and the API contract's checks, the Python tests (in parallel, as CI does), the web app's type-check,
# ESLint, Vitest tests and build, and the docs site's build. The other targets run one part of it. CI runs them on the
# pull request, all but `tools/fleet no-comments` (part of `make lint`), so before a push the tests the change touches and
# `tools/fleet prepush` are enough. The security scans (Semgrep's registry packs, Trivy, zizmor, pip-audit, npm audit,
# CodeQL) run only in CI, on the pull requests they can affect.
# Python commands go through Poetry, as in docs/src/content/docs/contributing/development.md.

PYTHON ?= poetry run python
NPM ?= npm
# fleet's `fleet` command (AnthonyPluth/fleet) at the version .fleet/version names, through the vendored shim (uvx).
FLEET ?= tools/fleet
# The tools come from the Poetry environment (pyproject.toml's dev group, which `poetry install` adds), at the
# versions CI runs. mypy has to run there anyway, to see Waypoint's dependencies.
RUFF ?= poetry run ruff
MYPY ?= poetry run mypy
LINT_IMPORTS ?= poetry run lint-imports
UNITTEST_PARALLEL_BASE ?= poetry run unittest-parallel -t . -s tests --level class
# The tests run on Postgres with as many processes as the machine has CPUs, between 4 and 16 (tools/test_jobs.sh); a Postgres
# of your own needs max_connections of at least 30 per process plus 100 (docs/src/content/docs/contributing/development.md).
PG_JOBS ?= $(shell tools/test_jobs.sh)
UNITTEST_PARALLEL ?= $(UNITTEST_PARALLEL_BASE) -j $(PG_JOBS)
# Runs what follows against $$DATABASE_URL when it is set (a Postgres of your own: an empty database is fine), and otherwise
# on a throwaway Postgres that tools/throwaway-postgres starts for the command and stops after (Docker, or Postgres's own programs).
WITH_POSTGRES ?= tools/throwaway-postgres run --
# Waypoint's own Semgrep rules (.semgrep/waypoint.yml), at the version the Security scans workflow runs them at (fleet's
# reusable .github/workflows/security.yml, AnthonyPluth/fleet, at the commit .github/workflows/security.yml here pins:
# 1.146.0 at v9.0.0). Nothing checks the two match without fetching fleet, so a fleet update that moves fleet's pin
# moves this one in the same pull request. Semgrep isn't in the Poetry environment: it pins dependencies of its own and
# doesn't run on Python 3.14, so it goes through pipx, on pipx's own Python.
SEMGREP ?= pipx run semgrep==1.146.0

.PHONY: setup check lint python-lint frontend-lint semgrep test shard-check test-timings db-up db-down fix \
	frontend-check frontend-typecheck frontend-test frontend-build docs docs-build docs-site verify feature-map feature-map-check \
	fleet-checks fleet-sync api-contract api-contract-check verify-skill verify-skill-print user-feature-map control-smoke

# frontend-lint is a prerequisite of both lint and frontend-check, and make runs it once.
check: lint shard-check feature-map-check api-contract-check fleet-checks test frontend-check docs-build

# Ruff, mypy and import-linter's boundaries (the contracts in pyproject.toml) for Python, ESLint over the web app and
# waypoint/static (the same lint CI runs), and Waypoint's own Semgrep rules.
lint: python-lint frontend-lint semgrep

python-lint:
	$(RUFF) check .
	$(MYPY)
	$(LINT_IMPORTS)
	$(FLEET) no-comments

# Waypoint's own rules for the paved paths (.semgrep/waypoint.yml): first that each rule flags its failing examples and only
# those (.semgrep/examples/), then the code. The ESLint rules' examples are frontend/src/lint-rules.test.ts.
semgrep:
	$(PYTHON) .semgrep/check_examples.py $(SEMGREP)
	$(SEMGREP) scan --metrics=off --disable-version-check --error --config .semgrep/waypoint.yml waypoint run.py frontend/src frontend/index.html frontend/package.json pyproject.toml

# The Python tests, on Postgres, across one process per CPU (4 to 16), measuring coverage, and the floor it must meet
# (`fleet coverage-floor`, from [tool.fleet.coverage] in pyproject.toml): new code comes with the tests that run it. They run
# against $$DATABASE_URL when it is set; otherwise tools/throwaway-postgres starts a throwaway Postgres for the run and stops it after.
# To keep one running between runs: `make db-up`, then export the DATABASE_URL it prints.
test:
	$(WITH_POSTGRES) $(UNITTEST_PARALLEL) --coverage --coverage-rcfile pyproject.toml
	poetry run coverage json -q -o coverage.json
	$(FLEET) coverage-floor coverage.json

# CI runs the tests in shards (tools/shard_tests.py); this proves that however many it uses, every test runs in exactly one.
# It discovers the tests and runs none. `make test` always runs them all in one process pool.
shard-check:
	poetry run python tools/shard_tests.py check

# A throwaway Postgres that stays up until `make db-down` (for tools/control, which needs one, and for runs of single test files:
# `DATABASE_URL=... poetry run python -m unittest tests.test_x`). It prints the DATABASE_URL to export.
db-up:
	tools/throwaway-postgres up

db-down:
	tools/throwaway-postgres down

# The same tests, printing where the time goes: the slowest tests and classes, and the time spent making and dropping
# databases. Not part of `make check`.
test-timings:
	rm -rf .timings
	$(WITH_POSTGRES) env TIMINGS_DIR=.timings PYTHONPATH=. $(UNITTEST_PARALLEL) --result tests.timing_result.TimingResult || status=$$?; \
	$(FLEET) test-timings .timings; exit $${status:-0}

# Applies ruff's safe fixes (unused imports and the like); review the diff before committing.
fix:
	$(RUFF) check --fix .

# A fresh checkout's dependencies: Poetry's environment (Python and its dev tools) and the web app's packages. The cloud
# container does this itself (fleet's .claude/hooks/fleet-session-start.sh, configured by .claude/hooks/fleet.conf); on
# your own machine it's the first command to run.
setup:
	poetry install --no-root --no-interaction
	cd frontend && $(NPM) ci --no-audit --no-fund

# Reinstalled whenever package-lock.json is newer, so a pull that adds a dependency picks it up.
frontend/node_modules: frontend/package-lock.json
	cd frontend && $(NPM) ci --no-audit --no-fund
	touch frontend/node_modules

# The web app's type-check, ESLint, Vitest tests (with the coverage floor in frontend/vite.config.ts) and build, as CI
# runs them.
frontend-check: frontend-typecheck frontend-lint frontend-test frontend-build

frontend-typecheck: frontend/node_modules
	cd frontend && $(NPM) run check

frontend-lint: frontend/node_modules
	cd frontend && $(NPM) run lint

frontend-test: frontend/node_modules
	cd frontend && $(NPM) run coverage

frontend-build: frontend/node_modules
	cd frontend && $(NPM) run build

docs/node_modules: docs/package-lock.json
	cd docs && $(NPM) ci --no-audit --no-fund
	touch docs/node_modules

# The documentation site (Astro Starlight), with live reload at http://localhost:4321/Waypoint/.
docs: docs/node_modules
	cd docs && $(NPM) run dev

# Builds the site into docs/dist and checks every link between its pages, as docs.yml does.
docs-build: docs/node_modules
	cd docs && $(NPM) run build

# What docs.yml builds and publishes: the standalone demo (built, then verified with Playwright's browser), the site,
# and the demo copied into it. The copy comes last because the site build empties docs/dist.
docs-site: frontend/node_modules
	cd frontend && $(NPM) run build:demo
	node demo/verify.mjs
	$(MAKE) docs-build
	mkdir -p docs/dist/demo
	cp -R frontend/demo-dist/. docs/dist/demo/

# Runs the real app on made-up demo data and drives it with Playwright: each page at phone and desktop widths, plus
# the scripted flows in frontend/verify/flows, under libfaketime so the clock is fixed. Full-page images at phone and
# desktop go to docs/src/assets/screenshots/ (committed); the report, console errors and failed requests go to
# artifacts/verify/; it fails on a console error or a 5xx. It runs VERIFY_JOBS servers at once (default: the CPU count, at most 4). `make verify PAGES="upcoming settings"` visits only those pages.
verify: frontend/node_modules frontend-build
	$(WITH_POSTGRES) $(PYTHON) run.py verify $(PAGES)

# tools/control's command reference in the verify-waypoint skill (.claude/skills/verify-waypoint/references/cli.md), generated
# from the CLI's own help: run it after changing a command. make fleet-checks fails when it's out of date (the
# [[tool.fleet.generated]] entry in pyproject.toml compares the file with what verify-skill-print prints).
verify-skill:
	node frontend/verify/control.mjs help --markdown > .claude/skills/verify-waypoint/references/cli.md

verify-skill-print:
	@node frontend/verify/control.mjs help --markdown

# The user feature map (.claude/skills/verify-waypoint/references/feature-map.md): what a person can do, by page and flow, from
# the verify pages and flows plus references/feature-gotchas.md (hand-edited). make fleet-checks fails when it's out of date.
# Not make feature-map, which goes by API route.
user-feature-map:
	$(PYTHON) tools/user_feature_map.py

# tools/control end to end on the real demo server under the frozen clock: doctor, start, snapshot, screenshot (compared with
# docs/src/assets/screenshots/upcoming-phone.png), flows, reset and stop (frontend/verify/control-smoke.mjs; the Control smoke
# workflow runs it too). Needs what make verify needs; writes only under artifacts/control-smoke/.
control-smoke: frontend/node_modules frontend-build
	$(WITH_POSTGRES) env WAYPOINT_PYTHON="$$($(PYTHON) -c 'import sys; print(sys.executable)')" node frontend/verify/control-smoke.mjs

# The feature map (docs/feature-map.json and its docs page): each route's handler, web app callers, tests and docs.
# feature-map-check fails when it is out of date or a route has no test (tools/feature_map_allowlist.txt only shrinks).
feature-map:
	$(PYTHON) tools/feature_map.py

feature-map-check:
	$(PYTHON) tools/feature_map.py --check

# The API contract (docs/openapi.json and frontend/src/lib/api-types.ts), generated from the routes and the types their
# handlers are annotated with (waypoint/server/contract.py). api-contract-check fails when either is out of date.
api-contract:
	$(PYTHON) tools/api_contract.py

api-contract-check:
	$(PYTHON) tools/api_contract.py --check

# Checks that replaced instructions: `fleet checks` as [tool.fleet] in pyproject.toml configures them (what each key
# checks: fleet's docs/adopting.md, "[tool.fleet]"), on your commits since main as CI checks a pull request's, with
# Waypoint's own in tools/app_checks.py: each mail parser registered, with its three fixtures and a test; the app dark
# only; each manage link a bare host with a test; no committed screenshot that is one colour. Then `fleet drift`: the
# AGENTS.md blocks, the vendored .claude/ files and tools/fleet are fleet's at .fleet/version.
fleet-checks:
	$(FLEET) checks --commits origin/main..HEAD
	$(FLEET) drift

# Brings fleet's content (the AGENTS.md and CLAUDE.md blocks, .claude/skills/fleet-*, .claude/agents/fleet-reviewer.md,
# .claude/agents/fleet-dev.md, .claude/hooks/fleet-session-start.sh, the pull request and issue templates in .github/,
# tools/fleet and .fleet/version) to the version the workflow pins carry
# (`uses: AnthonyPluth/fleet/.github/workflows/<name>.yml@<sha>   # vX.Y.Z`), as
# .github/workflows/fleet-sync.yml does after a pin bump (fleet's docs/adopting.md, "Content sync"). It doesn't go
# through tools/fleet: that runs fleet at .fleet/version's commit, the content's current one, and `fleet sync --to
# vX.Y.Z` refuses unless the running fleet is the commit the workflow pins carry at that version. So this runs fleet at
# the pins' commit, and there is no version override: another version has no commit to name here. It fails when the
# pins don't all carry the same commit and version. uv is installed the way tools/fleet does when it's missing.
fleet-sync:
	@set -eu; \
	pins=$$(grep -rhoE 'AnthonyPluth/fleet/\.github/workflows/[A-Za-z0-9_.-]+\.yml@[0-9a-f]{40} +# v[0-9]+\.[0-9]+\.[0-9]+' .github/workflows \
		| sed -E 's/.*@([0-9a-f]{40}) +# (v[0-9.]+)$$/\1 \2/' | sort -u); \
	if [ -z "$$pins" ]; then \
		echo "fleet-sync: no 'uses: AnthonyPluth/fleet/.github/workflows/<name>.yml@<40-hex sha>   # vX.Y.Z' pins in .github/workflows" >&2; exit 1; \
	fi; \
	if [ "$$(printf '%s\n' "$$pins" | wc -l)" -ne 1 ]; then \
		echo "fleet-sync: the workflow pins disagree on the fleet commit or version (sha version):" >&2; \
		printf '%s\n' "$$pins" | sed 's/^/  /' >&2; \
		echo "Make every pin the same release (a Dependabot fleet update moves them together), then run it again." >&2; exit 1; \
	fi; \
	set -- $$pins; sha=$$1; version=$$2; \
	export PATH="$$HOME/.local/bin:$$PATH"; \
	if ! command -v uvx >/dev/null 2>&1; then \
		python3 -m pip install --quiet --user "$$(grep -oE 'uv==[0-9][0-9.]*' tools/fleet | head -1)"; \
	fi; \
	echo "fleet-sync: fleet $$version at $$sha"; \
	uvx --from "git+https://github.com/AnthonyPluth/fleet@$$sha" fleet sync --to "$$version"
