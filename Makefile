# The checks to run before you push: `make check` runs ruff, mypy, import-linter, Waypoint's own Semgrep rules, the fleet
# checks, the feature map's and the API contract's checks, the Python tests (in parallel, as CI does), the web app's
# type-check, ESLint, Vitest tests and build, and the docs site's build, each once. The other targets run one part of it. The security scans (Semgrep's registry packs, Trivy, zizmor, pip-audit, npm audit, CodeQL)
# run only in CI, on the pull requests they can affect.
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
UNITTEST_PARALLEL ?= $(UNITTEST_PARALLEL_BASE) -j 4
# The Postgres run uses as many processes as the machine has CPUs, between 4 and 16 (tools/test_jobs.sh); a throwaway Postgres
# for it needs max_connections of at least 30 per process plus 100 (docs/src/content/docs/contributing/development.md).
PG_JOBS ?= $(shell tools/test_jobs.sh)
# Waypoint's own Semgrep rules (.semgrep/waypoint.yml), at the version .github/workflows/security.yml pins (change both
# together). Semgrep isn't in the Poetry environment: it pins dependencies of its own and doesn't run on Python 3.14,
# so it goes through pipx, on pipx's own Python.
SEMGREP ?= pipx run semgrep==1.146.0

.PHONY: setup check lint python-lint frontend-lint semgrep test test-parallel test-pg test-timings fix \
	frontend-check frontend-typecheck frontend-test frontend-build docs docs-build docs-site verify feature-map feature-map-check \
	fleet-checks fleet-sync api-contract api-contract-check verify-skill verify-skill-print user-feature-map control-smoke

# frontend-lint is a prerequisite of both lint and frontend-check, and make runs it once.
check: lint feature-map-check api-contract-check fleet-checks test-parallel frontend-check docs-build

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

test:
	$(PYTHON) -m unittest discover tests

# The tests across 4 processes, the command CI runs (about 3x faster than `make test`), measuring coverage, and the
# floor it must meet (`fleet coverage-floor`, from [tool.fleet.coverage] in pyproject.toml): new code comes with the tests that run it.
test-parallel:
	$(UNITTEST_PARALLEL) --coverage --coverage-rcfile pyproject.toml
	poetry run coverage json -q -o coverage.json
	$(FLEET) coverage-floor coverage.json

# The same, against the Postgres at $$DATABASE_URL (an empty database is fine; see docs/src/content/docs/contributing/development.md).
test-pg:
	@test -n "$$DATABASE_URL" || { echo "Set DATABASE_URL, e.g. postgresql://waypoint:waypoint@127.0.0.1:5432/waypoint" >&2; exit 1; }
	$(UNITTEST_PARALLEL_BASE) -j $(PG_JOBS)

# The same tests (on SQLite, or on Postgres when $$DATABASE_URL is set), printing where the time goes: the slowest tests and
# classes, and the time spent making and dropping databases. Not part of `make check`.
test-timings:
	rm -rf .timings
	TIMINGS_DIR=.timings PYTHONPATH=. $(UNITTEST_PARALLEL) --result tests.timing_result.TimingResult || status=$$?; \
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
	$(PYTHON) run.py verify $(PAGES)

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
	WAYPOINT_PYTHON="$$($(PYTHON) -c 'import sys; print(sys.executable)')" node frontend/verify/control-smoke.mjs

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

# Checks that replaced instructions (`fleet checks`, configured by [tool.fleet] in pyproject.toml, plus Waypoint's own in
# tools/app_checks.py): one Alembic head, a test for each new migration, the workflows' conventions, the skills and
# generated references, and the Co-Authored-By trailer on your commits since main, as CI checks a pull request's. Then
# `fleet drift`: the AGENTS.md blocks, the vendored .claude/ files and tools/fleet are fleet's at .fleet/version.
fleet-checks:
	$(FLEET) checks --commits origin/main..HEAD
	$(FLEET) drift

# Moves fleet's content here (the AGENTS.md blocks, .claude/skills/fleet-*, .claude/agents/fleet-reviewer.md,
# .claude/hooks/fleet-session-start.sh, tools/fleet and .fleet/version) to a fleet release: `make fleet-sync version=v1.2.3`.
# The workflow pins in .github/workflows/ move with Dependabot, and fleet-sync.yml normally runs this after they do.
fleet-sync:
	@test -n "$(version)" || { echo "Say which release: make fleet-sync version=v1.2.3" >&2; exit 1; }
	$(FLEET) sync --to $(version)
