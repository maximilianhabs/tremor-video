.PHONY: venv modell test web

PYTHON ?= python3.13

# Virtuelle Umgebung mit exakt festgelegten Versionen
venv:
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install -r requirements.lock

# MediaPipe-Modell laden und per SHA-256 pruefen
modell:
	bash scripts/modell_laden.sh

test:
	.venv/bin/python -m pytest -q

# Lokale Weboberflaeche (nur 127.0.0.1)
web:
	.venv/bin/python web/server.py
