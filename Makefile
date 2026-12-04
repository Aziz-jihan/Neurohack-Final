# NeuraHack command platform. Run `make help` for targets.
.PHONY: help up down logs ps health test seed replay reset loadtest clean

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

seed:            ## Load Data_Pack baseline (Phase 1)
	@echo "Not implemented yet (Phase 1)"

replay:          ## Replay a scenario: make replay SCENARIO=B (Phase 1/13)
	@echo "Not implemented yet (Phase 1/13). SCENARIO=$(SCENARIO)"

reset:           ## Restore baseline (Phase 13)
	@echo "Not implemented yet (Phase 13)"

loadtest:        ## Run Locust (Phase 12)
	@echo "Not implemented yet (Phase 12)"

clean:           ## Stop the stack and delete its database volume
	docker compose down --volumes
