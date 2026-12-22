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
