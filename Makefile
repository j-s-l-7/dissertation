# Short names for the common commands. Run from this folder: `make <name>`; `make help` lists them.
# Python is the project's environment one folder up (../venv). Every target only calls commands that
# are also written out in README.md section 7, so nothing here is hidden.

PY := ../venv/bin/python

.PHONY: help test maps maps-check inventory score quality licences local-ai newsletter status verify refresh serve viewer start stop log

help:            ## list these commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-12s %s\n", $$1, $$2}'

test:            ## run the offline tests (about 20 seconds)
	$(PY) -m unittest discover -s tests -t .

maps:            ## rewrite docs/CODEMAP.md and the folder READMEs from the code
	$(PY) scripts/reports/codemap.py

maps-check:      ## say whether the maps match the code
	$(PY) scripts/reports/codemap.py --check

inventory:       ## count what is in the database
	$(PY) scripts/reports/inventory.py

score:           ## the macro-investing scorecard
	$(PY) scripts/reports/track_c_score.py

quality:         ## the quality % of the stored data (data/curated/quality_score.json)
	$(PY) scripts/reports/quality_score.py

licences:        ## what each source allows, and how much data is usable commercially (docs/LICENCES.md)
	$(PY) scripts/reports/licences.py

local-ai:        ## Resurrection AI without an API key: the local model server (Qwen3 + tool-call adapter, 127.0.0.1:8765)
	../dl-env/bin/python scripts/models/dl/slm_serve.py

newsletter:      ## this week's Nishkarsh issue as a local preview (data/newsletter/<Saturday>/); sends nothing
	$(PY) scripts/reports/newsletter.py --preview

status:          ## what is stored, by layer
	$(PY) -m country_data status

verify:          ## cross-checks between sources
	$(PY) -m country_data verify

refresh:         ## every country series now (what the daily block runs)
	$(PY) -m country_data run-all --parallel 18 --no-wikipedia

serve:           ## the local web API on port 8000 (the supervisor normally runs it)
	$(PY) -m country_data serve

viewer:          ## the viewer website on port 3000 (the supervisor normally runs it)
	cd frontend && npm run dev

start:           ## start the supervisor (it starts the API and the viewer, and runs the refreshes)
	nohup caffeinate -i scripts/ops/supervise.sh >/dev/null 2>&1 &

stop:            ## stop the supervisor (the API and viewer keep running)
	pkill -f "scripts/ops/supervis[e].sh"  # the brackets stop pkill matching this shell itself

log:             ## follow the supervisor's log
	tail -f data/logs/supervisor.log
