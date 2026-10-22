PYTHON ?= ../.venv/bin/python
export PYTHONPATH := $(CURDIR)/..:$(CURDIR)
export TMPDIR := $(CURDIR)/runtime/tmp

.PHONY: build check test probe-contract probe-real checkpoint4-prerequisite benchmark dummy serve
build:
	$(PYTHON) scripts/build_core.py
	$(PYTHON) scripts/build_knowledge.py
	$(PYTHON) scripts/build_index.py
check:
	mkdir -p runtime/tmp
	$(PYTHON) scripts/build_core.py --check
test: check
	$(PYTHON) scripts/run_tests.py
probe-contract:
	$(PYTHON) verification/verify_lightagent.py
probe-real: test
	$(PYTHON) -m pulse_agent.verification.probe_integration --candidate $(CANDIDATE) --allow-live
checkpoint4-prerequisite: test
	$(PYTHON) scripts/check_checkpoint4.py
benchmark:
	$(PYTHON) -m pulse_agent.benchmarks.latency --candidate all --runs 30 --allow-live
dummy: test
	$(PYTHON) -m pulse_agent.benchmarks.dummy_suite --candidate $(CANDIDATE) --allow-live
serve:
	$(PYTHON) -m pulse_agent.service
