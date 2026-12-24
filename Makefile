PYTHON ?= $(if $(wildcard .venv-test/bin/python),.venv-test/bin/python,python3)
BATCHES ?= 4

.PHONY: install-dev test test-batches format lint quality bump release build-release clean

# The versions in uv.lock, into .venv-test (the PYTHON the other targets use).
install-dev:
	UV_PROJECT_ENVIRONMENT=.venv-test uv sync --locked --python 3.12 --extra dev --extra sync

test:
	@runtime=$$(mktemp -d "$${TMPDIR:-/tmp}/pudge-pytest-runtime.XXXXXX"); \
	trap 'rm -rf "$$runtime"' EXIT; \
	PUDGE_HOME="$$runtime/home" PUDGE_RUNTIME_LOG_PATH="$$runtime/runtime.log" $(PYTHON) -m pytest -q

# All batches at the same time: one after another they took 40 minutes on a Mac that has the cores for
# it. Every line begins with the number of its batch.
test-batches:
	@results=$${PUDGE_TEST_RESULTS_DIR:-"$${TMPDIR:-/tmp}/pudge-test-batches.$$$$"}; \
	mkdir -p "$$results"; \
	PUDGE_TEST_RESULTS_DIR="$$results" $(MAKE) --no-print-directory -k -j $(BATCHES) \
		$(addprefix test-batch-,$(shell seq 1 $(BATCHES))); \
	status=$$?; \
	echo "Test results: $$results"; \
	exit $$status

test-batch-%:
	@/bin/bash -c 'set -o pipefail; "$$@" 2>&1 | LC_ALL=C awk "{ print \"$*| \" \$$0; fflush() }"' batch \
		$(PYTHON) .github/release/run_test_batch.py --batch $$(($*-1)) --batches $(BATCHES) \
		--results-dir "$$PUDGE_TEST_RESULTS_DIR/batch-$*"

bump:
	@test -n "$(VERSION)" || (echo "Usage: make bump VERSION=0.6.69" && exit 2)
	$(PYTHON) .github/release/bump_version.py $(VERSION)

format:
	$(PYTHON) -m ruff format pudge tests scripts .github

lint:
	$(PYTHON) -m ruff format --check pudge tests scripts .github
	$(PYTHON) -m ruff check --select E9,F pudge .github/release
	$(PYTHON) -m ruff check --select E9,F63,F7 tests
	$(PYTHON) .github/release/sync_config_example.py --check
	find pudge/web -type f -name '*.js' -print0 | xargs -0 -n1 node --check

quality: lint
	$(PYTHON) -m ruff check --select BLE001 pudge/task_supervisor.py pudge/identity.py pudge/cache_registry.py pudge/diagnostics.py pudge/safe_mode.py pudge/web_state.py pudge/web_controllers.py pudge/manager_services.py pudge/providers/base.py
	$(PYTHON) -m mypy --follow-imports=skip pudge/task_supervisor.py pudge/identity.py pudge/cache_registry.py pudge/diagnostics.py pudge/safe_mode.py pudge/web_state.py pudge/providers/base.py
	$(PYTHON) .github/release/check_release_metadata.py

release:
	@test -n "$(VERSION)" || (echo "Usage: make release VERSION=0.7.23" && exit 2)
	$(PYTHON) .github/release/release.py "$(VERSION)" --python "$(PYTHON)"

build-release:
	./build_release.sh

clean:
	rm -rf build dist *.egg-info .pytest_cache .ruff_cache
	find pudge tests .github/release -type d -name __pycache__ -prune -exec rm -rf {} +
