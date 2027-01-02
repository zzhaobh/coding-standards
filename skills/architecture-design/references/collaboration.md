# Maintaining one design across agents

Use when agents already collaborate or the user authorizes delegation. Keep the project's existing plan, model and normal messaging channel. When only a single agent is available, work through the same contracts in dependency order. Do not start a coordination service or require a new set of files.

## Prepare once

The lead reads the current implementation, records the base revision and any relevant local edits, and identifies the invariant at risk. Share one reproducer and its expected outcome. If a shared model exists, link the relevant revision and stable IDs. Reuse an existing test or API definition as the contract whenever possible. Assign work by decisions that can change independently. Keep a self-contained fix with one owner.

- Name one writer for the model and each shared artifact, including public types, fixtures, migrations and diagrams. Multiple readers can inspect the same files. In a shared checkout, split overlapping edits by ownership or serialize them. In separate checkouts, identify the base and patch for each handoff.
- Assign a change by responsibility and observable outcome. A useful assignment includes owned paths, the interface that must hold, affected callers, a failure case, and a way to verify it. Keep the number of agents proportional to independent work. A diagram box does not require a new agent, module or abstraction.
- Agree on the smallest stable seam first. Specify input and output types, error and cancellation semantics, ordering, ownership of state, compatibility and any performance budget that matters. A public signature alone cannot express retries or side effects.
- Share read-only evidence. A local snapshot is tied to its checkout. Across worktrees share the revision, selectors, small findings and reproduction commands. Keep private captures out of commits and messages to external systems.

## Communicate at decision points

Send small messages keyed by design ID. Include the current base and the concrete change. Use existing channels and stay within the user's authorization. If agents cannot message each other directly, the lead relays the same note to affected owners.

| Event | Sender and recipient | What changes next |
| --- | --- | --- |
| Work starts | Lead to each owner | Provide the shared decision, paths, upstream dependency, example and acceptance test. Identify which tasks can proceed independently. |
| A contract is unclear | Discovering agent to provider, consumers and lead | Give one failing input, actual behavior, caller location and the smallest compatible proposal. Continue independent work. Pause only the dependent edit. |
| A seam must change | Provider proposes, consumers test the example, lead records the outcome | State the accepted contract, migration order, rollback and affected IDs. Reconcile disagreements with a reproducer or measurement. Inform every affected owner of the revised baseline. |
| An implementation is ready | Owner to lead and affected peers | Return changed paths, added or removed relationships, test command and result, unverified risks and any temporary compatibility path. Consumers test against the real implementation. |
| Integration changes a premise | Lead to the affected owners | Invalidate only results tied to the old premise. Re-read the current shared file before applying a patch. Verify the corrected path and its callers together. |

For a local implementation detail, act within the assigned scope. Escalate changes to another owner's public contract, shared state, persistence format or hot path. If the evidence conflicts, identify the smallest case that distinguishes the alternatives. Seek user input for unresolved product decisions or required permissions.

## Example handoff

The [checkout model](checkout.json) names `api`, `orders`, `events` and `mailer`. The lead owns the shared event contract and board. One agent verifies the existing writer's transaction and replay. A second owns receipt deduplication. A third can independently test a crash after the commit using the existing integration harness.

> Provider → consumer and lead · `events` · base `R1`. The same order can be published twice after a retry. The delivery ID changes. Can `mailer` deduplicate using the committed order ID? Reproduce by delivering order 42 twice with distinct delivery IDs.

> Consumer → provider and lead · `mailer`. A replacement order can share the original ID. One receipt is required per order version. The existing event contains both fields. The replay test fails with ID alone.

> Lead → both · decision `R2`. Use the existing order ID and version pair. Keep the wire schema. The writer owner checks stable values across retry. The consumer owner proves one receipt for replay and two for distinct versions. The lead verifies end-to-end recovery and updates the design note.

This changes a behavioral contract without creating an extra service or inventing a new public field. The dependency diagram can legitimately stay unchanged.

## Integrate once

For the [shared C4 workspace](review.dsl), the lead owns the model and the publication guarantee. The worker owner checks persistence before status publication. The deployment owner verifies whether a failed runner can recover the report. The source reviewer checks the analysis call path. They exchange the same revision and view keys. If the report location changes, notify the persistence and recovery owners. Revisit the system context only if the consumer's contract changes.

1. Check each patch against the latest shared contract. Integrate providers before consumers where compatibility permits. Keep unrelated edits intact. Remove superseded paths only when the last consumer has migrated.
2. Compare the merged checkout with the original baseline using `engineering-review`. Inspect new indirect paths, duplicate decisions, test gaps and unexpected changes outside assigned scopes. A per-agent pass cannot detect a cycle formed by two independent changes.
3. The model owner reviews `--affected-by` and unmatched changes, then updates the shared model and affected boards once. Re-read any human edits before syncing. Record a significant decision with its alternatives, reason and reversal condition in the project's existing plan or decision log.
4. Run shared integration checks once on the combined state. Include at least the affected success and failure behavior. Compare like-for-like performance for hot paths. Record actual evidence, skipped checks and responsible owners for remaining work. Separate design approval, merged code and verified behavior.
