PYTHON ?= python3
VENV := .venv
PY := $(VENV)/bin/python
SCENARIO ?= scenarios/reference.json

.PHONY: cpp python propagation build gui test test-local benchmark wheel
cpp:
	NETWORK_SIM_PYTHON="$(PYTHON)" bash scripts/native-build.sh

python:
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install -r requirements-build.txt
	$(PY) -m pip install --no-build-isolation --no-deps -e .

propagation: python
	$(PY) -m pip install '.[propagation]'

build: cpp python

gui:
	$(PY) -m netsim.cli gui

test-local:
	cmake -S . -B build/local-tests
	cmake --build build/local-tests
	ctest --test-dir build/local-tests --output-on-failure
	$(PYTHON) -m unittest discover -s tests -v

test: build test-local
	$(PY) -m pip install '.[test]'
	$(PY) -m pytest -q
	$(PY) -m netsim.cli benchmark $(SCENARIO) --smoke

benchmark:
	$(PY) -m netsim.cli benchmark $(SCENARIO)

wheel: python
	$(PY) -m pip wheel --no-build-isolation --no-deps -w dist .

