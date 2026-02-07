PYTHON ?= python3

.PHONY: dev test migrate

dev:
	uvicorn app.main:app --reload

test:
	$(PYTHON) -m pytest -q

migrate:
	$(PYTHON) scripts/migrate.py
