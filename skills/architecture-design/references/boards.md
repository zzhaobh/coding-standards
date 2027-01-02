# Editable architecture boards

[board.py](../scripts/board.py) uses Python 3.12+ and the standard library. It accepts a reviewed model from any stack or a local JSON artifact produced by `engineering-review`. Run examples in the target checkout. Set `SKILLS` to the actual parent of both installed skill folders. For the review commands use the [review environment](../../engineering-review/SKILL.md#establish-a-baseline).

## Start from a design

```bash
SKILLS="${SKILLS:-${CODEX_HOME:-$HOME/.codex}/skills}"
BOARD="$SKILLS/architecture-design/scripts/board.py"
MODEL="$SKILLS/architecture-design/references/checkout.json"
REVIEW="$SKILLS/engineering-review/scripts/review.py"
work="$(mktemp -d)"
python3.12 -B "$BOARD" "$MODEL" "$work/checkout.drawio"
python3.12 -B "$BOARD" "$MODEL" --mermaid > "$work/checkout.mmd"
python3.12 -B "$BOARD" "$MODEL" "$work/checkout.drawio" --check
```

Open the uncompressed `.drawio` file in a local editor. Move a shape, reroute an arrow, and add a note. Repeat the first board command. An unchanged projection leaves the saved bytes intact. Open a new sheet for a different question. The [example](checkout.json) is synthetic. Keep the real model and selected views in the project's documentation location.

- `title` names the level, scope and arrow convention. `nodes` maps stable IDs to typed elements or simple display labels. Use the typed form for C4. Use `\n` for line breaks in plain labels.
- `edges` contains directed triples in source, verb, target order. A verb identifies a relationship. A changed verb replaces that connector. Keep the key for a renamed display label. Changing a key retires the old identity.
- Optional `watch` maps IDs to lists of repository-relative source globs. The CLI uses case-sensitive shell matching with `*` spanning slashes. Watches identify candidates. They make no claim about runtime behavior. Confirm changes in configuration, deployment and unsupported file formats separately.
- Use repeated `--include 'glob'` for the union of matching IDs. Only relationships between included nodes remain. Add `--around ID` to keep a node, its immediate neighbors and their mutual edges inside that selection. For a typed landscape use `--context SYSTEM` to retain only direct incoming and outgoing interactions. Other systems become external relative to this focus. Keep the same filters and source kind when updating an existing file. A narrower filter can intentionally remove cells. Inspect `--check` before writing.
- `--mermaid` prints a standalone flowchart derived from the evidence. Use it in a Mermaid code fence or render it with an existing renderer. It does not copy hand-drawn annotations or positions from draw.io.

## Render C4-PlantUML locally

[C4-PlantUML](https://github.com/plantuml-stdlib/C4-PlantUML) supplies the C4 shapes, boundaries and legend. Use `--plantuml` to generate editable text. To render it, use an available [PlantUML distribution](https://plantuml.com/download) with the [bundled C4 library](https://plantuml.com/stdlib) and a compatible Java runtime. Set `PLANTUML_JAR` to the local jar. This example uses the built-in Smetana layout engine. It was checked with PlantUML 1.2026.10.

```bash
python3.12 -B "$BOARD" "$MODEL" --plantuml > "$work/checkout.puml"
java -Djava.awt.headless=true -DPLANTUML_SECURITY_PROFILE=ALLOWLIST \
  -jar "$PLANTUML_JAR" -Playout=smetana -failfast2 -nometadata -tsvg "$work/checkout.puml"
```

Use plain identifier keys and give each node a `kind`, `name` and `description`. The optional `boundary` names the one parent in scope. The closest level selected determines which macros load.

| View | Kinds and responsibilities |
| --- | --- |
| Landscape and context | `Person`, `Person_Ext`, `System` and `System_Ext`. A named enterprise groups internal people and systems. Mark external parties explicitly. |
| Container | Add `Container`, `ContainerDb` or `ContainerQueue` with `technology`. A system boundary groups these units. |
| Component | Add `Component` with `technology`. The boundary names one container. Show collaborating containers as neighbors. |

Use plain, single-line text for C4 fields and relationship labels. The exporter rejects directive characters and arbitrary macro names. It refuses inferred C4 output from a call graph. Preserve the model as the shared source. Compare generated text before replacing a hand-edited file. Use local standard library includes and keep private diagrams off public renderers.

For several views of one system, prefer [validated projections of a shared model](c4.md#verify-one-model-across-views). If the project already maintains native PlantUML, keep the same aliases and confirm ordering or placement from evidence.

- [Dynamic](https://github.com/plantuml-stdlib/C4-PlantUML#dynamic-diagram) uses `!include <C4/C4_Dynamic>` and `Rel(n_api, n_events, "Publishes the committed ID", $index=Index())`. Declare the participants first. An arrow in a static view does not establish event order.
- [Deployment](https://github.com/plantuml-stdlib/C4-PlantUML#deployment-diagram) uses `!include <C4/C4_Deployment>` and `Deployment_Node` blocks for the chosen environment and its actual instances.
- For a [sequence](https://github.com/plantuml-stdlib/C4-PlantUML#c4-styled-sequence-diagram) use `!include <C4/C4_Sequence>` with `Boundary_End()` for each boundary. For class or state detail use ordinary PlantUML and verify types or transitions against the implementation.

## Find the decisions affected by a diff

```bash
python3.12 -B "$REVIEW" --base HEAD --json > "$work/change.json"
python3.12 -B "$BOARD" "$MODEL" --affected-by "$work/change.json"
```

Use the appropriate merge base for committed changes. Review exit 1 still provides evidence and flags findings to resolve. Stop on exit 2. The watch result groups changed paths by ID, lists directly connected relationships and reports unmapped paths. Review all three before editing the design. A dependency change can invalidate an assumption in an unchanged consumer. Check the caller and test it.

For [a change across systems](c4.md#start-with-a-system-landscape), use one landscape and project a neighborhood. The example input below stands in for a real review report.

```bash
landscape="$SKILLS/architecture-design/references/landscape.json"
python3.12 -B "$BOARD" "$landscape" "$work/landscape.drawio"
python3.12 -B "$BOARD" "$landscape" --context checkout --mermaid
python3.12 -B "$BOARD" "$landscape" "$work/context.drawio" --context checkout
printf '%s\n' '{"changed":["contracts/order-v2.ts"]}' > "$work/event.json"
python3.12 -B "$BOARD" "$landscape" --affected-by "$work/event.json"
```

## Trace source evidence

For Python imports, save a pre-edit snapshot. Limit the view to a meaningful set of files. Substitute real paths for the illustrative store package.

```bash
python3.12 -B "$REVIEW" --snapshot > "$work/base.json"
python3.12 -B "$BOARD" "$work/base.json" "$work/imports.drawio" --include 'src/store/*.py'
# After the edit, keep the original review baseline intact.
python3.12 -B "$REVIEW" --refresh "$work/base.json" > "$work/current.json"
python3.12 -B "$BOARD" "$work/current.json" "$work/imports.drawio" --include 'src/store/*.py' --check
```

Review the drift, then repeat the last command without `--check` to apply it. Type-only edges have a distinct verb. For subsequent edits, refresh the latest successful snapshot into a new file. Never redirect into the snapshot being read. The source tree is hashed on each refresh. Stable membership allows reuse of unchanged files. Membership changes and transitive boundary rules require a full analysis. Compare to a fresh capture when validating an incremental result.

For a call path, query the same qualified definitions on each revision. The source key is `path.py:Owner.method`. A moved declaration keeps its identity when only line numbers change. Recheck inbound and outbound calls in one batch. When a qualified selector is ambiguous, use its definition line for investigation and verify the actual owner before publishing a view.

```bash
python3.12 -B "$REVIEW" --impact src/store/api.py:Checkout.submit --impact src/store/orders.py:record --json > "$work/calls.json"
python3.12 -B "$BOARD" "$work/calls.json" "$work/calls.drawio" --include 'src/store/*'
```

The call view combines the queried definitions. Direct Python calls, local Triton launches and registered callbacks have distinct verbs. A registration describes the binding contract. Execution may occur much later or never. Native C, C++, CUDA and HIP arrows say `may call` or `may launch`. Inspect `ambiguous` and `parse_errors` in the source report before drawing conclusions about missing edges. A compiler, dynamic registry or generated binding can reveal other targets. Use `--around 'src/reduce.cu:math::reduce'` for a qualified native definition.

For one observed run, use a separate `--trace FILE --json` report and board. Each recorded device stream connects to the kernels it executed. Host calls and device work stay separate even when their time ranges overlap. Check profiler correlation IDs or application instrumentation before asserting a launch relationship. Trace IDs include recording locations and counts are local to that run. Compare untraced measurements separately. See [operator verification](../../engineering-review/references/evidence.md#verify-a-numerical-operation) for when to expand beyond the code view.

## Inspect a Python call index

Use the [indexed baseline and comparison](../../engineering-review/references/evidence.md#index-python-calls) for repeated code views. Both tools accept JSON and gzip files ending in `.gz`. Start with one relevant definition and use the same selection on every refresh. Without `--calls` a snapshot still shows imports.

```bash
focus='src/store/api.py:Checkout.submit'
python -B "$BOARD" "$work/before.json.gz" "$work/submit.drawio" --calls --around "$focus" --depth 2
python -B "$BOARD" "$work/current.json.gz" "$work/submit.drawio" --calls --around "$focus" --depth 2 --check
# Inspect pending edits before repeating the last command without --check.
python -B "$BOARD" "$work/change.json" --changes --mermaid
python -B "$BOARD" "$MODEL" --affected-by "$work/change.json"
```

`--around` expands in both directions inside the `--include` selection. The default depth is one hop. Arrows retain their direction and evidence labels. Keep a small view and distinguish selection, registration, possible dispatch and actual execution. A single owner can have many callers.

Use `--changes` on a comparison with changed relationships. It shows added and removed links, including deleted targets. An empty selection stops the update to protect the existing board. Review the model watches with `--affected-by`. The result includes paths at both ends of changed relationships. `linked_only` identifies paths whose content stayed the same. Recheck these consumers before deciding whether the higher-level design changed.

## Protect human edits

- Treat `--check` as a dry run for managed source changes. Exit 0 means the requested operation succeeded, 1 means pending changes in check mode, and 2 means incomplete evidence, an unsupported file or an edit conflict. Read the added, removed and updated cell counts. A clean sync cannot validate a human label or business claim.
- Keep the original page ID and `cs-` IDs. Generated objects track their previous source label. Manual label overrides survive unchanged source text. Resolve conflicting renames, edited endpoints and annotations attached to disappearing objects in the editor. Keep unrelated pages and shapes. For compressed XML, save an uncompressed copy before syncing.
- Reopen the result. Inspect overlap, text clipping, endpoints, arrow direction and the legend. Reposition only affected objects. If a team works in Miro, FigJam, tldraw or Excalidraw, use its existing authorized editor and stable object IDs. Capture accepted decisions in the model and keep comments on the board. The CLI writes local draw.io XML and prints Mermaid or C4-PlantUML to stdout.
- Reuse the project's existing CI for drift checks with current evidence and pinned selectors. Run the read-only check in CI and review any resulting diff locally. Never publish raw review snapshots, customer payloads, host paths or private traces. Remove only the temporary artifacts created for this session.
