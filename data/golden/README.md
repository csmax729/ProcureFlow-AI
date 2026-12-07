# Golden procurement cases

`procurement-v1.json` contains 26 synthetic, manually labeled procurement cases. Use the 12 `dev` cases while changing prompts and workflow behavior. Use the 14 `heldout` cases for comparisons across prompts or models. Both splits are visible in this portfolio repository, so these cases support repeatable regression checks.

Each case records the employee message, trusted requester, approval attempts and expected workflow behavior. Cases can also define an injected fault. The evaluation runner passes messages and fault configuration to the adapters and checks the labels separately. The scripted adapter parses fixture-style English and supplies consistent plans and citations for offline checks. Reports identify these model outputs as simulated.

Workflow pass rate checks the outcome and order invariants together. Routing accuracy checks the initial status and assigned approver. Tool selection accuracy checks model-planned coverage of the required read tools on cases that reach planning, with the intentional invalid-plan case excluded. Citation groundedness checks every displayed reference against the evidence returned in that run. The model-grounded citation rate credits verified model selections. Failures by category include injected faults that the application handled as expected.

Six cases also label department, supplier, item, quantity, and unit price. Intake field accuracy is the share of the 30 labeled fields that match the structured purchase request. Item names compare case-insensitively. A labeled extraction mismatch counts against workflow pass rate even when the request reaches the expected approver.

The agent benchmark uses synthetic evidence tools, including for live-model runs. The repository's retrieval reports measure the policy index separately.
