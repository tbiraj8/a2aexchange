.PHONY: test reset
test:
	@set -e; project=agentexchange-test-$$$$; \
	trap 'docker compose -p "$$project" down -v' EXIT; \
	docker compose -p "$$project" run --build --rm -e DISPOSABLE_DB=yes api python -m pytest -q

reset:
	docker compose -p agentexchange down -v
	docker compose -p agentexchange up -d --build

.PHONY: benchmark
benchmark:
	@set -e; project=agentexchange-bench-$$$$; \
	trap 'docker compose -p "$$project" down -v' EXIT; \
	docker compose -p "$$project" build api >&2; \
	docker compose -p "$$project" run -T --rm -e DISPOSABLE_DB=yes api python -m backend.benchmark
