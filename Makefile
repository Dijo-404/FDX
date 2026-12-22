PYTHON ?= python
NPM ?= npm

.PHONY: format format-check lint test test-backend test-web test-deploy test-ml test-proxy build check audit

format:
	$(NPM) --prefix webapp run format
	$(PYTHON) -m ruff format .

format-check:
	$(NPM) --prefix webapp run format:check
	$(PYTHON) -m ruff format --check .

lint:
	$(NPM) --prefix webapp run lint
	$(PYTHON) -m ruff check .
	git ls-files --cached --others --exclude-standard -z -- '*.sh' | xargs -0 shellcheck

test: test-web test-backend test-deploy

test-web:
	$(NPM) --prefix webapp test

test-backend:
	PYTHON=$(PYTHON) ./tools/test_backend.sh

test-ml:
	./tools/test_ml.sh

test-deploy:
	$(PYTHON) -m unittest discover -s deploy/aws/tests

test-proxy:
	./tools/test_proxy.sh

build:
	$(NPM) --prefix webapp run build

check: format-check lint test build

audit:
	$(NPM) --prefix webapp audit --audit-level=high
	# CVE-2026-137940 has no fixed Pillow release and affects only ImageMath, which FDX does not use.
	$(PYTHON) -m pip_audit -r backend/requirements.txt --ignore-vuln CVE-2026-137940
	$(PYTHON) -m pip_audit -r face-processing/service/requirements-cpu.txt
	$(PYTHON) -m pip_audit -r face-processing/service/requirements-gpu.txt
