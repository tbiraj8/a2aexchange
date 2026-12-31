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

.PHONY: api-test
api-test:
	@sh agents/run.sh api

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
	node frontend/developer-test.mjs; \
	node frontend/gateway-test.mjs

.PHONY: package package-test
package:
	@set -eu; mkdir -p dist; \
	stage=$$(mktemp -d dist/build.XXXXXXXX); \
	trap 'rm -rf "$$stage"' EXIT; \
	docker build --target package --iidfile "$$stage/image.id" .; \
	id=$$(cat "$$stage/image.id"); image=a2aexchange:$${id#sha256:}; \
	docker tag "$$id" "$$image"; \
	docker run --rm --network none "$$image" sh -ec 'test ! -e tests/fixtures/answers.json; test ! -e tests/fixtures/responses.json; python -c "import backend.package_app, backend.worker"'; \
	docker image save -o $$stage/exchange.tar "$$image"; \
	sed "s|a2aexchange:local|$$image|" compose.release.yaml > $$stage/compose.yaml; \
	cp docs/package.md $$stage/README.md; \
	cp agents/seller.mjs LICENSE "$$stage/"; \
	mkdir -p dist/tests/fixtures; \
	cp tests/fixtures/answers.json dist/tests/fixtures/; \
	tar -czf dist/a2aexchange.tar.gz -C "$$stage" compose.yaml exchange.tar README.md seller.mjs LICENSE; \
	(cd dist && sh ../infra/sha256.sh a2aexchange.tar.gz tests/fixtures/answers.json > a2aexchange.tar.gz.sha256); \
	echo "Built dist/a2aexchange.tar.gz ($$image)"

package-test: package
	@set -eu; export COMPOSE_PROJECT_NAME=a2a-package-$$$$; \
	(cd dist && sh ../infra/sha256.sh -c a2aexchange.tar.gz.sha256); \
	stage=$$(mktemp -d dist/check.XXXXXXXX); \
	trap 'rm -rf "$$stage"' EXIT; \
	tar -xzf dist/a2aexchange.tar.gz -C "$$stage"; \
	cmp LICENSE "$$stage/LICENSE"; \
	test ! -e "$$stage/tests"; mkdir -p "$$stage/tests/fixtures"; \
	cp dist/tests/fixtures/answers.json "$$stage/tests/fixtures/"; \
	export EXCHANGE_COMPOSE="$$stage/compose.yaml"; unset EXCHANGE_IMAGE; \
	docker image load -i "$$stage/exchange.tar"; \
	trap 'docker compose -p "$$COMPOSE_PROJECT_NAME" -f "$$EXCHANGE_COMPOSE" down -v; rm -rf "$$stage"' EXIT; \
	docker compose -p "$$COMPOSE_PROJECT_NAME" -f "$$EXCHANGE_COMPOSE" up -d --no-build --wait; \
	node frontend/gateway-test.mjs

.PHONY: preview preview-status preview-stop preview-key preview-renew preview-test
preview preview-status preview-stop preview-key preview-renew preview-test:
	@sh preview/run.sh $@

.PHONY: beta-test
beta-test:
	@sh agents/interop/run.sh

.PHONY: rehearsal study
rehearsal:
	@image=$$(docker build -q .) && docker run --rm --network none "$$image" python -m backend.rehearsal

study:
	@test -f "$(STUDY)" && test -f "$(LABELS)" || { echo "Provide STUDY and LABELS file paths" >&2; exit 2; }
	@image=$$(docker build -q .) && docker run --rm --network none --read-only \
	  --mount "type=bind,src=$(abspath $(STUDY)),dst=/study.json,readonly" \
	  --mount "type=bind,src=$(abspath $(LABELS)),dst=/labels.json,readonly" \
	  "$$image" python -B -m backend.validate_providers /study.json /labels.json

.PHONY: trade-test
trade-test:
	@python3 agents/trade_check.py

.PHONY: competition
competition:
	@python3 agents/competition.py

# Collection runs on the Ollama host. Only the offline scorer opens labels.
.PHONY: collect-study score-study
collect-study:
	@test -n "$(COHORT)" && test -f "$(COHORT)/documents.json" || { echo "Set COHORT to a private study directory" >&2; exit 2; }
	@python3 -m backend.collect_study "$(COHORT)/documents.json" "$(COHORT)/attempts"

score-study:
	@test -n "$(COHORT)" && test -f "$(COHORT)/labels.json" || { echo "Set COHORT to a private study directory" >&2; exit 2; }
	@image=$$(docker build -q .) && docker run --rm --network none --read-only \
	  --mount "type=bind,src=$(abspath $(COHORT)),dst=/cohort,readonly" \
	  "$$image" python -B -m backend.study_report /cohort

.PHONY: partner-study
partner-study:
	@test -n "$(COHORT)" && test -d "$(COHORT)" || { echo "Provide a private COHORT directory" >&2; exit 2; }
	@image=$$(docker build -q .) && docker run --rm --network none --read-only \
	  --mount "type=bind,src=$(abspath $(COHORT)),dst=/cohort,readonly" \
	  "$$image" python -B -m backend.partner_study /cohort
