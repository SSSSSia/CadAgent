# 0004 Open designs and visible progress

## Decision

A request to make a new object can omit dimensions. Treat the result as an editable draft. Use the request verb, references and explicit constraints to decide which checks apply. Product names have no role in routing or acceptance. Discussion, capability questions and explicit requests to wait for approval stay read-only where recognized.

The language model proposes a graph, assumptions and an expected solid count. If a request already specifies dimensions, spatial relations, an image or marked locations, the corresponding evidence paths take precedence. A user requirement never becomes an optional design guess. Free-form Python remains available as an extension. It does not acquire inferred graph dependencies.

## Geometry in a shared world frame

- `rotate` moves an input rigidly about a signed world axis through `origin` (default zero). Angles are signed degrees with magnitude strictly between 0 and 360. Translation, rotation and attachment carry protected cuts to their new positions.
- `arc_sweep` sweeps a round section along the arc from `start` through `via` to `end`. The three centerline points must be distinct and non-collinear. The section radius must be smaller than the centerline radius.
- `add_arch` returns the union of an input with a rounded bridge. Its datum is the center of a signed side of the support envelope plus an in-plane offset. The perpendicular span axis separates the two feet. The span is center-to-center and must exceed twice the section radius. The gap measures clear space from the datum plane to the inner surface at midspan. The compiler recomputes the datum on a parameter change. A bound alone cannot establish that the support has material there.
- For `attach`, the moving datum can be an XYZ point or a bounds selector such as `["center", "max", "min"]`. A separate source selector and an anchor are mutually exclusive.

## What the host can measure

For an open graph without explicit constraints the host can select points from the proposed operations before evaluating any shape. An optional `intent.openings` list describes up to four functional openings. Each entry names the cut or complete revolve, a signed direction and a kind.

```json
{"node": "cut_1", "axis": "+Y", "kind": "recess"}
```

A recess requires material behind the opening. A through opening requires clearance in the reverse direction too. The host can also check retained material, whether points belong to one solid, both bridge feet, paths and transverse clearance. It can reject provable gaps or loss of backing before building. It never infers a pass from overlapping envelopes.

Before freezing an inferred opening, check the ray from the proposed sample against the material field of the whole plan, including later operations. A planned obstruction contradicts a declared exit. For a through passage, check the reverse ray as well. An inconclusive prediction grants no clearance. Where the user has supplied access conditions, keep the original explicit verification path.

A contradiction on an unbuilt free proposal returns the direction and a point in the planned material. The agent may change the graph with a new declaration or use the current draft ticket with a corrected declaration, leaving the graph unchanged. The host never silently changes a through check into a recess. A declaration-only retry must name the conflicting opening. Existing draft identity and document freshness checks still apply.

Keep the accepted checks and world points fixed on repair. Test the candidate and the output in the document separately. An unknown or failed required reading prevents acceptance. The selector has a budget of twelve checks in addition to the solid count. Optional samples cannot cover every branch of a large graph. Some placements need explicit points. A ray through a passage describes that ray. A measured thickness applies at its sample. Intended use, ergonomics, stability and appearance still need review.

The first view of a new draft can favor a measured opening or passage. A requested camera, an existing non-default view direction and subsequent edits take priority. A camera change supplies no evidence and adds no material.

## What a user sees

Chat and Checks are the two persistent tabs. The menu opens Activity temporarily. Back or Escape returns to the previous page. Failures also offer View details. The page holds technical diagnostics, call counts, usage and graph navigation.

A short, scoped observer follows structured dispatch on the GUI thread. It reports proposal, build, measurement and failed observations. Only the completed tool and the review report can identify a published change. A preflight rejection can lead to a first measurement. A failed measurement can lead to a recheck. A scalar change is shown only when the cutter identities and a single changed length can be matched across attempts. Multiple changes or ambiguous identities get a generic retry description.

The panel appends completed steps after each tool dispatch, outside the document transaction. Each contiguous group lives in one collapsible text table. Changing its size updates a pending stream’s cursor offsets. Report actions and measurements stay outside the group. It identifies discarded local trials and distinguishes an input change from a measured output. The first 24 public events and an overflow marker fit in a report. A restored report cannot activate a modeling action. Editing a request copies visible user text into an empty editor and waits for a new submission.

Both native tool calls and text tool tags use the same observer. Progress does not trigger extra model calls, run a nested event loop or control acceptance. The history stores public action codes and a bounded change summary with the report. Assistant prose, raw arguments, provider errors and generated stdout cannot supply measurements. Reloaded reports are historical and require fresh evidence.

## Local verification

Run from the checkout inside a FreeCAD distribution. The GUI harness uses a temporary profile, real FreeCAD geometry and scripted provider responses.

```powershell
python -m pytest -q
..\..\bin\python.exe -I -B -X utf8 scripts/verify_freecad_behavior.py
..\..\bin\python.exe -I -B -X utf8 scripts/verify_workbench.py
..\..\bin\python.exe -I -B -X utf8 scripts/verify_workbench.py --dark --intent-only
```

The regression deliberately supplies an incorrect claim, rejects an excessive cut and retries. It verifies the remaining stock in the actual solid, a single published output, the displayed observation, and isolation of restored evidence. This test measures execution and presentation. Online model quality requires separate trials.
