# NeuraHack command platform. Run `make help` for targets.
.PHONY: help up down logs ps health test seed replay reset ingest ingest-invalid rejections history export-validation export-mocks analyze queue rerank cases ranker-down ranker-up db-down db-up redis-down redis-up deps validate demo-check loadtest clean

help:            ## List targets
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*##/ -/'

up:              ## Build and start the stack
ifeq ($(CODESPACES),true)
	bash .devcontainer/build-images.sh   # Codespaces: build on the codespace's network (docs/CODESPACES.md)
	docker compose up -d --no-build
else
	docker compose up -d --build
endif

down:            ## Stop the stack
	docker compose down

logs:            ## Follow logs
	docker compose logs -f --tail=100

ps:              ## Show container status
	docker compose ps

health:          ## Check liveness and readiness
	@curl -fsS localhost:8000/health && echo
	@curl -fsS localhost:8000/ready && echo

test:            ## Run API and ranker tests inside their containers
	docker compose exec api pytest -q
	docker compose exec ranker pytest -q

INGEST = docker compose exec api python -m app.ingest.cli
HOST_UID := $(shell id -u):$(shell id -g)

seed:            ## Load the Data_Pack baseline (idempotent)
	$(INGEST) seed

replay:          ## Replay a scenario on top of current data: make replay SCENARIO=B
	@test -n "$(SCENARIO)" || (echo "usage: make replay SCENARIO=A|B|C|D|E" && exit 1)
	$(INGEST) replay $(SCENARIO)

reset:           ## Clear all data and reload the baseline (demo only)
	$(INGEST) reset

ingest:          ## Ingest one file: make ingest SOURCE=dma_metrics FILE=/data/Data_Pack/samples/x.csv
	$(INGEST) file $(SOURCE) $(FILE)

ingest-invalid:  ## Demo: ingest invalid_ingest.csv and show every rejection
	$(INGEST) file dma_metrics /data/Data_Pack/samples/invalid_ingest.csv --origin invalid_demo

rejections:      ## Show the latest ingest rejections
	$(INGEST) rejections

analyze:         ## Run roles + fusion + ranking; print roles, fused results and the queue
	$(INGEST) analyze

queue:           ## Print the current ranked queue with crew suggestions
	$(INGEST) queue

cases:           ## List cases with their audit trail
	$(INGEST) cases

rerank:          ## Rank the newest fusion run again (e.g. after restarting the ranker)
	$(INGEST) queue --rerank

ranker-down:     ## Resilience demo: stop the ranker service, then re-rank (fallback mode)
	docker compose stop ranker
	$(INGEST) queue --rerank

ranker-up:       ## Start the ranker service again and re-rank (back to model mode)
	docker compose start ranker
	@sleep 2
	$(INGEST) queue --rerank

db-down:         ## Resilience demo: stop Postgres. The API turns read-only (cached queue, detail, map, cases; writes 503)
	docker compose stop db
	@echo "UI shows 'Database unreachable: read-only' within ~15 s. Check with: make deps"

db-up:           ## Start Postgres again. The API notices by itself within ~10 s
	docker compose start db

redis-down:      ## Resilience demo: stop Redis. The queue and detail are served from Postgres instead
	docker compose stop redis

redis-up:        ## Start Redis again
	docker compose start redis

deps:            ## Show dependency state as the API sees it (breakers, retry wait)
	@curl -s localhost:8000/ready | python3 -m json.tool

validate:        ## Offline role validation (needs the baseline loaded): writes generated/validation/report.json
	$(INGEST) validate
	docker compose exec api chown -R $(HOST_UID) /data/generated

history:         ## Generate missing baseline history (seed/reset already do this)
	$(INGEST) history

export-validation: ## Write the validation-only injected dataset to ./generated/validation
	$(INGEST) export-validation
	docker compose exec api chown -R $(HOST_UID) /data/generated

export-mocks:    ## Regenerate docs/mocks/*.json from real API output (throwaway schema; demo data untouched)
	$(INGEST) export-mocks
	docker compose exec api chown -R $(HOST_UID) /data/generated
	rm -f docs/mocks/*.json
	cp generated/mocks/*.json docs/mocks/

demo-check:      ## Pre-demo check: walk the demo path (B and C twice each) against the running stack, end on the baseline
	docker compose exec api python -m app.demo_check

loadtest:        ## Locust at 10/25/50 users, 2 min each (make loadtest DURATION=30s USERS="10")
	loadtest/run.sh $(or $(DURATION),2m) $(or $(USERS),10 25 50)

clean:           ## Stop the stack and delete its database volume
	docker compose down --volumes
