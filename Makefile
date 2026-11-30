PY ?= .venv/bin/python
.PHONY: setup lint test eval

setup:            ## create the venv and install everything
	uv sync --locked --extra dev

lint:             ## ruff + format check + mypy
	$(PY) -m ruff check pawatch tests
	$(PY) -m ruff format --check pawatch tests
	$(PY) -m mypy pawatch

test:             ## offline tests
	$(PY) -m pytest -q

eval:             ## generate the synthetic corpus and score extraction against its answer key
	$(PY) -m pawatch.cli corpus --out data/synthetic
	$(PY) -m pawatch.cli evaluate --corpus data/synthetic
