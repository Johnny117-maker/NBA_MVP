# Atalhos para Linux/macOS (no Windows, use os .bat da pasta windows/).
# Uso: make install | run | api | web-install | web | test | lint | typecheck | update-data | retrain
# Para usar outro Python:  make PYTHON=python3.12 install
PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
PORT   ?= 8501

.PHONY: help install run api web-install web web-check test coverage lint typecheck check update-data retrain

help:
	@echo "Alvos: install, run, api, web-install, web, web-check, test, coverage, lint, typecheck, check, update-data, retrain"

$(BIN)/python:
	$(PYTHON) -m venv $(VENV)

install: $(BIN)/python
	$(BIN)/python -m pip install --upgrade pip
	$(BIN)/python -m pip install -r requirements-dev.txt

run: $(BIN)/python
	$(BIN)/python -m streamlit run app.py --server.port $(PORT)

# Nova interface: API (FastAPI, porta 8000) + frontend Next.js em web/ (porta 3000).
api: $(BIN)/python
	$(BIN)/python -m uvicorn api.main:app --reload --port 8000

web-install:
	cd web && npm ci

web:
	cd web && npm run dev

web-check:
	cd web && npx tsc --noEmit && npm run lint && npm run build

test: $(BIN)/python
	$(BIN)/python -m pytest -q

coverage: $(BIN)/python
	$(BIN)/python -m pytest -q --cov --cov-report=term

lint: $(BIN)/python
	$(BIN)/python -m ruff check .

typecheck: $(BIN)/python
	$(BIN)/python -m mypy src api pages app.py desktop_launcher.py scripts

# Os mesmos três comandos do CI.
check: lint typecheck test

# Jogos finalizados do dia anterior e jogos novos (veja docs/ATUALIZACAO_DIARIA.md).
update-data: $(BIN)/python
	$(BIN)/python scripts/update_daily.py

retrain: $(BIN)/python
	$(BIN)/python scripts/retrain_models.py
