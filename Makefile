.PHONY: test reset
test:
	@set -e; project=a2aexchange-test-$$$$; \
	trap 'docker compose -p "$$project" down -v' EXIT; \
	docker compose -p "$$project" run --build --rm -e DISPOSABLE_DB=yes api python -m pytest -q

reset:
	docker compose down -v
	docker compose up -d --build

.PHONY: benchmark
benchmark:
	@set -e; project=a2aexchange-bench-$$$$; \
	trap 'docker compose -p "$$project" down -v' EXIT; \
	docker compose -p "$$project" build api >&2; \
	docker compose -p "$$project" run -T --rm -e DISPOSABLE_DB=yes api python -m backend.benchmark

.PHONY: agents
agents:
	@sh agents/run.sh

.PHONY: compare
compare:
	@docker build -q -t a2aexchange-offline . >&2
	@docker run --rm --network none a2aexchange-offline python -m backend.compare_providers --limit 10

.PHONY: sandbox-test
sandbox-test:
	@set -eu; export COMPOSE_PROJECT_NAME=a2a-check-$$$$; \
	trap 'docker compose -p "$$COMPOSE_PROJECT_NAME" -f compose.sandbox.yaml down -v' EXIT; \
	docker compose -p "$$COMPOSE_PROJECT_NAME" -f compose.sandbox.yaml up --build -d --wait; \
	node frontend/gateway-test.mjs
