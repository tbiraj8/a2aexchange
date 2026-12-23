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

.PHONY: package package-test
package:
	@set -eu; mkdir -p dist/package; \
	docker build --target package --iidfile dist/package.id .; \
	id=$$(cat dist/package.id); image=a2aexchange:$${id#sha256:}; \
	docker tag "$$id" "$$image"; \
	docker image save -o dist/package/exchange.tar "$$image"; \
	sed "s|a2aexchange:local|$$image|" compose.release.yaml > dist/package/compose.yaml; \
	cp docs/package.md dist/package/README.md; \
	cp agents/seller.mjs dist/package/seller.mjs; \
	tar -czf dist/a2aexchange.tar.gz -C dist/package compose.yaml exchange.tar README.md seller.mjs; \
	echo "Built dist/a2aexchange.tar.gz ($$image)"

package-test: package
	@set -eu; export COMPOSE_PROJECT_NAME=a2a-package-$$$$; \
	mkdir -p dist/package-check; \
	tar -xzf dist/a2aexchange.tar.gz -C dist/package-check; \
	export EXCHANGE_COMPOSE=dist/package-check/compose.yaml; unset EXCHANGE_IMAGE; \
	docker image load -i dist/package-check/exchange.tar; \
	trap 'docker compose -p "$$COMPOSE_PROJECT_NAME" -f "$$EXCHANGE_COMPOSE" down -v' EXIT; \
	docker compose -p "$$COMPOSE_PROJECT_NAME" -f "$$EXCHANGE_COMPOSE" up -d --no-build --wait; \
	node frontend/gateway-test.mjs
