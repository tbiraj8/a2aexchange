# Offline invoice comparison

Run `make compare` from the repository root. Docker builds the existing backend image and runs all ten synthetic text fixtures with networking disabled. No database, paid calls or credentials are needed. All three provider slots use the same recorded answers and scripted timing in this smoke test. Their names identify adapters only. This run provides no evidence of real provider accuracy.

## Opt in to a live comparison

Live mode sends the text in [invoices.json](../tests/fixtures/invoices.json) to the eligible providers. Check that those files still contain only the intended synthetic data. Calls may incur charges. The credit cap controls offer eligibility and does **not** limit API billing. No live calls run in CI, the dashboard, the worker or the hosted preview.

1. Choose an OpenAI model supporting [Chat Completions structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs) and a Gemini model supporting [generateContent JSON schema](https://ai.google.dev/api/generate-content). Supply their model IDs through `OPENAI_MODEL` and `GEMINI_MODEL`.
2. Load `OPENAI_API_KEY` and `GEMINI_API_KEY` in the local shell from a secret manager. All provider settings are checked before the first request. Keep secrets out of files, command arguments and browser settings.
3. Optionally set `OPENAI_NANODOLLARS_PER_TOKEN` and `GEMINI_NANODOLLARS_PER_TOKEN`. Each takes two positive integers separated by a comma, input first and output second. For example, `100,400` would model $0.10 per million input tokens and $0.40 per million output tokens. These are example rates only.
4. Start with the single-invoice command below. Live mode uses OpenAI and Gemini by default. For a third provider, add `--ollama` and set `OLLAMA_MODEL` to a local model tag of up to 100 characters, such as `library/llama3.2:latest`. Run this option on the host serving Ollama at `127.0.0.1:11434`. The comparison makes one request per eligible provider. Each request caps generated tokens at 1,024. There are no automatic retries. Increase `--limit` up to 10 only after reviewing cost and results.

```sh
python -m backend.compare_providers --live --limit 1 --budget 11 --deadline 30
```

Use Python 3.13 with the backend requirements installed. Omit `--live` to replay recorded responses. The program writes JSON to stdout, exits 1 if routing produced zero correct on-time results, and exits 2 for invalid settings. Inspect each direct outcome even if routing succeeded.

## Interpreting the report

The OpenAI slot quotes 8 credits and 20 seconds, Gemini 11 credits and 8 seconds, and Ollama 6 credits and 25 seconds. These are simulated terms. Local inference cost is unknown. Best Value ranks eligible offers before each invoice, using only earlier routed settlements for quality. At 11 credits and 30 seconds all enabled providers qualify. At 15 seconds only Gemini qualifies.

Each eligible provider runs once per invoice. The routed row reuses the chosen direct attempt. Do not add routed costs to the direct totals. Only an exact match on vendor, invoice ID and integer cents before the deadline earns simulated credits. Equality is late. Unmatched invoices stay in the submitted count. Refunds, errors, abstentions and timeouts remain visible. No ledger writes occur.

- `calls` counts live attempts. `p50_ms` and `p95_ms` use nearest-rank elapsed times over attempts including errors.
- Token pairs contain input and output counts. Gemini output uses total minus prompt tokens. The estimate includes failed calls with known usage. A missing rate or any attempt without usage makes the aggregate cost unknown (null). Estimates omit discounts, tiering and external review costs. Zero successes has no per-success estimate.
- Reports contain fixture IDs, model names, settings and outcomes. They omit source text, extracted values, keys, raw errors and answer keys. Review reports before sharing.

This is a text-only integration harness. The [product validation study](../PLAN.md#product-validation) still requires approved held-out invoices, varied layouts, independent labeling and complete evaluation costs. Keep those results separate from this smoke test and the settlement benchmark.

## Validate an independently labeled study

Use `python -m backend.validate_providers study.json labels.json` with the backend requirements installed. This second command reads previously collected attempts locally. It performs no provider calls. Keep both source files outside the repository. The small smoke report above intentionally omits raw extractions and cannot substitute for study data.

The study has `approved_held_out` (boolean), `primary` ("cost" or "review", chosen before collection) and `cases` keyed by independent document ID. Preselect `routing` before collecting results. It defaults to `best_value` and also accepts `cheapest`, `fastest`, `highest_quality` or `custom`. Only custom requires a `weights` object with nonnegative integer percentages for `quality`, `speed` and `cost` totaling 100. Keep exploratory replays separate from the preregistered comparison. The report marks insufficient coverage or missing approval as `insufficient_evidence`. A completed evaluation reports `passed` or `failed`.

Use `group_by_layout: true` in the study only when the layout was known before dispatch and the buyer would send that same [layout ID](developer-beta.md#route-by-invoice-layout). Set this choice before collecting outcomes. The default is false. Preserve chronological case order because only earlier selected settlements train the quality score. Exclude any labels assigned during post-processing from routing inputs.

Each case has `layout`, `budget`, `deadline_seconds` and `attempts` keyed by the same two or three provider IDs throughout. For each provider supply the following fields.

| Fields | Meaning |
|---|---|
| quote, eta | Offer in simulated credits and estimated seconds known before extraction. |
| elapsed_ms, outcome, result | Integer latency or null, one of delivered/missing/error/abstained, and extracted fields or null. An excluded offer uses missing, null timing, null result and no spend. |
| released | Whether the observed verification policy would have paid this attempt. |
| cost_micros, review_seconds | Nonnegative integer millionths of a dollar including all calls, retries, evaluation and review costs, and whole seconds of human review. Include failures. |

Supply labels separately as a JSON object keyed by those same document IDs. Each label contains vendor, invoice_id and integer total_cents. Never give labels to sellers or use future results to tune offers.

Keep cases in chronological execution order. The evaluator applies the [chosen policy](agent-sandbox.md#routing-and-review) using only earlier selected attempts’ release decisions as history, then compares with each fixed provider. Direct rows follow sorted provider IDs. The zero-based baseline index identifies the lowest primary metric with at least one success. Counts include wrong releases, false refunds, late or missing deliveries and abstentions. No source content or provider names appear in the aggregate report. Exit 0 requires the [held-out release criteria](../PLAN.md#product-validation) enforced by the [evaluator](../backend/validate_providers.py). Exit 1 indicates an unmet gate and 2 invalid input. The operator must establish consent, actual independence, correct costs and data provenance separately.

The held-out report's `competition` section separates unmatched, single-source and multiple-offer jobs. Mean quote spread is the highest eligible quote minus the lowest, averaged only over multiple-offer jobs. The `better_direct_indices` list points to fixed providers with a strictly lower primary metric, at least as many correct on-time and timely deliveries, and no more wrong releases than routing. This additional comparison leaves the original gate unchanged. Each strategy reports `timed`, `p50_ms` and `p95_ms` using nearest ranks over supplied non-null latencies, including timed failures. Latencies are uncapped. Missing timings never count as zero.
