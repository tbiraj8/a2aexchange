.PHONY: test reset
test:
	@set -e; project=agentexchange-test-$$$$; \
	trap 'docker compose -p "$$project" down -v' EXIT; \
	docker compose -p "$$project" run --build --rm api python -m pytest -q

reset:
	docker compose -p agentexchange down -v
	docker compose -p agentexchange up -d --build
