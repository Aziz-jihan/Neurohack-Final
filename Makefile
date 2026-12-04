# NeuraHack command platform. Run `make help` for targets.
.PHONY: help up down logs ps health test seed replay reset ingest ingest-invalid rejections history export-validation analyze validate loadtest clean

help:            ## List targets
	@grep -E '^[a-z]+:.*##' Makefile | sed 's/:.*##/ -/'

up:              ## Build and start the stack
	docker compose up -d --build

down:            ## Stop the stack
	docker compose down

logs:            ## Follow logs
	docker compose logs -f --tail=100

ps:              ## Show container status
	docker compose ps

health:          ## Check liveness and readiness
	@curl -fsS localhost:8000/health && echo
	@curl -fsS localhost:8000/ready && echo

test:            ## Run API tests inside the container
	docker compose exec api pytest -q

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

analyze:         ## Run the four intelligence roles and print a summary table
	$(INGEST) analyze

validate:        ## Offline role validation (needs the baseline loaded): writes generated/validation/report.json
	$(INGEST) validate
	docker compose exec api chown -R $(HOST_UID) /data/generated

history:         ## Generate missing baseline history (seed/reset already do this)
	$(INGEST) history

export-validation: ## Write the validation-only injected dataset to ./generated/validation
	$(INGEST) export-validation
	docker compose exec api chown -R $(HOST_UID) /data/generated

loadtest:        ## Run Locust (Phase 12)
	@echo "Not implemented yet (Phase 12)"

clean:           ## Stop the stack and delete its database volume
	docker compose down --volumes
