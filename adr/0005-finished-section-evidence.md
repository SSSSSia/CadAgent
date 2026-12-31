# 0005 Distinguish intended cuts from the material left in the document

## Decision

A user's explicit requirement is the authority for accepting a feature. A repeatable design assumption can constrain an editable draft. An observation without a requirement can explain a difference. It never authorizes a change or counts as a satisfied requirement.

[Grounding](../core/section_requirements.py) binds a named group or member to the quoted input. It keeps equality separate from width, position, a retained side wall and the chosen datum. A station limits the claim to that plane. Changing one coordinate preserves the other members and the unaffected dimensions. The language model cannot supply or weaken a section requirement through a proposed check. A stock envelope with an unspecified subtraction cannot become a reference for an uncut final part.

When the entire instruction identifies a Cartesian stock and a set of disjoint rectangular subtractions, [the construction contract](../core/operation_contract.py) can resolve each region before any generation. The graph compiler keeps independent transverse drivers. Eligibility requires an empty target and complete consumption of the request. Incomplete roles, an extra instruction or missing coordinates disable that path. More general tasks keep the existing planning and Python extension paths.

## Evidence

[Section measurement](../core/section_checks.py) works in the final world frame. It compares the bounding envelope with the valid solid or compares a specified plane with its occupied and empty regions. Vertices, edges, planar faces and volume or area must agree. The expected value cannot select a convenient region or axis. Ambiguous assignments, unsupported topology and borderline tolerances stay unconfirmed. A measurement on one face may exclude a proven separate cut on the opposite side. Such a local observation cannot establish full material equivalence.

[Operation observations](../agent/cut_review.py) trace material removed at each step through transformations and patterns. Recheck the final shape after later operations. Cutter dimensions, fraction engaged, total volume, a screenshot and model prose are individually insufficient. Loading a translated and rotated object can leave numerical noise when multiplying a placement by its inverse. Compare the stored local and world matrices directly so the document check still detects a real parent transform.

## Change policy

A protected edit freezes document identity, graph, parameters and the old solid. Signed translations and equal-width transfers resolve the target from the **old measured** group. A comparative needs two candidates. A copied width needs distinct source and destination members and a specified fixed datum. The rest of the request must authorize just that operation.

[Local revision](../agent/section_edit.py) reconstructs the permitted change and validates actual material in both directions. A unique mapping to a driver, a check of every other binding and fresh measurements before publication and inside the document transaction are required. Crossing a neighbour, changing a side opening, changing a shared unrelated driver, an uncertain measurement or a stale target halts the operation. Unanchored equality cannot choose which side to keep. A new design can share **one** private correction attempt with the spatial checks. Only a checked publication creates an undo entry. The UI presents the affected member and measured change. Detailed activity remains on demand.

## Reproduce without a provider

Run from the repository root using FreeCAD's isolated Python for geometry and GUI checks. Use an ordinary development environment with the test dependencies for pytest and Ruff.

```powershell
python -m pytest -q
ruff check --no-cache .
..\..\bin\python.exe -I -B -X utf8 scripts/benchmark_feature_relations.py
..\..\bin\python.exe -I -B -X utf8 scripts/verify_cut_sections.py --baseline
..\..\bin\python.exe -I -B -X utf8 scripts/verify_cut_sections.py
..\..\bin\python.exe -I -B -X utf8 scripts/verify_freecad_behavior.py
..\..\bin\python.exe -I -B -X utf8 scripts/verify_workbench.py
..\..\bin\python.exe -I -B -X utf8 scripts/verify_workbench.py --dark
```

The benchmark defaults to offline oracle controls. The neutral section matrix pins both packages before importing FreeCAD and checks the location of each loaded plugin module. The baseline matched 8 of 16 outcomes. The final implementation matched all 16. Eight cases deliberately require no equality obligation. The other eight independently test width equality and the second boundary location on four equal-volume solids.

The workbench uses real Qt widgets and FreeCAD with either a scripted stream or local actions. [The independent audit](../scripts/audit_feature_relations.py) accepts a local paired evidence directory. It verifies BREP digests, reopens each published shape, recomputes scores without importing the plugin and records the actual voids. Original run metadata and private rejection counts are runtime evidence only. User sessions, provider output and local evaluation artifacts stay out of Git.

## Paired trial and limits

[The six synthetic two-turn tasks](../scripts/section_holdout.py) and [scoring rules](../scripts/section_oracle.py) were fixed at `6206059`. The headless online trial compared `a3f45b8` and `1cbd1fa` with alternating order, one run per task per version and a five-request cap per turn. A dependent edit was skipped unless the final creation geometry met the external criterion. A correct shape could still exhaust the Agent budget.

| Observation | Baseline | Candidate |
|---|---:|---:|
| Scheduled turns | 12 | 12 |
| Started / skipped | 8 / 4 | 9 / 3 |
| Creations meeting external criteria | 2 of 6 | 3 of 6 |
| Edits meeting external criteria | 2 of 2 attempted | 1 of 3 attempted |
| Incorrect publications / total publications | 1 / 5 | 0 / 4 |
| Agent success flags | 3 | 0 |
| Counted requests | 31 | 34 |

Both versions met four final geometric criteria. The baseline had one timeout. In each version one uncommitted candidate met the external geometric criterion during the run. Other constraints might still have prevented publication. The candidate completed neither open design and never exercised a private section correction online. The small sample provides no evidence of an overall success-rate improvement.

Changes through `2554cf5` to coordinate binding, stock scope, local construction, relative edits and visible feedback have **offline** and local workbench evidence. They have no new online score. Use a fresh independent set for the next online comparison. Keep model-independent measurements and bounded corrections separate from broader contact, motion or aesthetic claims.
