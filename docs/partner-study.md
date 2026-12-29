# Independent invoice comparison

A passing comparison is one part of [product validation](../PLAN.md#product-validation). It grants no access and authorizes no payments. The offline scorer never sends invoices, calls providers or writes to the ledger.

## Recruit and agree on the question

Interview five accounts payable teams and three extraction providers. Ask what went wrong on their last difficult invoice, how long correction took and what evidence would change their choice of provider. Track outreach, refusals, interest, next dates and reply references privately.

- Count a buyer when an AP lead agrees in writing to review the results and names a follow-up contact.
- Count a seller when a separate organization agrees to run its own extractor on the approved cohort and provide measurements. Check common ownership and shared upstream models. Two credentials or two model tags alone do not establish independence.
- Get separate approval for the data, processing locations, retention and publication. An interview or a product demo does not confer permission to send documents.

## Record the plan before collection

Proposed primary outcome is actual cost in millionths of a US dollar per correct, on-time invoice. If review effort is the agreed primary outcome instead, record that choice before collecting results. Use whole seconds of human review per submitted invoice. Count failures, corrections and review even when the exchange would refund an order. Assign a measured labor rate for any review included in the cost calculation.

Use Best Value, one attempt, quoted ETA and identical budgets and deadlines for all arms. Use layout history only when the layout is available before dispatch. Save the dated plan, case order, model versions, price sources, reviewer instructions and policy with an independent reviewer. Do not change the primary outcome after seeing results.

Aim for 20 distinct approved invoices per layout across five layouts. Exclude tuning inputs and prior examples. Have a reviewer label the original source independently of extractor outputs. Adjudicate ambiguous fields before scoring. Keep those labels with the reviewer. Each seller gets only approved inputs and opaque IDs. Record offers before extraction and log missed calls explicitly. Record the verification decision before opening the labels.

## Assemble the private folder

Keep all five files in a dedicated directory outside source control. Do not send this folder to sellers. Use opaque references to evidence held separately. The following registration template deliberately fails until the references and confirmations are supplied.

```json
{
  "buyers": {},
  "sellers": {},
  "primary": "cost",
  "group_by_layout": true,
  "consent_ref": "",
  "independent_labels_ref": "",
  "independent_sellers_ref": "",
  "preregistration_ref": "",
  "measurements_ref": ""
}
```

| File | Required content |
| --- | --- |
| registration.json | Fill the template. Map each distinct organization code to a unique written confirmation reference in buyers or sellers. Include at least two buyers and the two or three participating sellers. |
| documents.json | Ordered object mapping case IDs to objects with layout and text. Use stable opaque layout codes. The scorer checks duplicates and rejects known demo and default synthetic inputs. |
| study.json | Use the [study format](provider-comparison.md#validate-an-independently-labeled-study). Match the document order, layouts, registered seller codes, primary and grouping. Include the measured direct cost and review effort for each attempt. Set approved_held_out only after checking consent and separation from tuning. |
| labels.json | Same case IDs with independently confirmed vendor, invoice_id and integer total_cents. Preserve leading zeros in IDs. |
| overhead.json | Each case ID maps to an object such as `{"cost_micros":125,"review_seconds":2}`. Include only measured additional exchange work, once per submitted case, even for unmatched jobs. Do not enter zero in place of missing measurements. |

The references support human review. The program cannot authenticate replies, prove independence, verify measurement provenance or identify every reused invoice. Check those records before accepting the result. Keep documents and private correspondence out of shared reports.

## Score and decide

```sh
make partner-study COHORT=/absolute/private/folder
```

The command builds the project image and runs the scorer offline with a read-only mount. Only the aggregate report goes to stdout. A successful command requires the top-level `passed` value to be true. Inspect the JSON even on failure. Make reports a nonzero exit for both invalid files and missed targets. With backend dependencies installed, `python -m backend.partner_study /absolute/private/folder` returns 0 for pass, 1 for missed targets and 2 for invalid input.

1. Confirm at least 100 submissions and five layouts. Inspect multiple-offer coverage and per-layout outcomes. A single eligible seller provides no evidence of competition on that invoice.
2. Compare the chosen metric against the lowest value among individual providers with a correct timely result. The required reduction is at least 10%, with no decline in correct or timely counts versus that provider. An undefined or zero baseline cannot establish improvement. The test uses unrounded values.
3. Inspect `observed_wrong_releases` across all provider observations. The routed replay reuses these observations, so each is counted once. The partner check also requires at least one correct routed release and some competing offers. A wrong decision anywhere fails this check, even if the routed subset alone passed.
4. Treat a wrong release as a stop condition. Investigate the affected verification decisions privately and repeat on a fresh held-out cohort after addressing the cause. Report false refunds separately. These decisions describe what the verifier would have released. Audit actual settlement receipts and reconcile the ledger separately before making any claim about payments.

Keep the preview private while evidence is missing. Publish only reviewed aggregates and record the limitations of the comparison. The [closed-trial controls](../PLAN.md#closed-trial-and-partner-rollout) still apply.
