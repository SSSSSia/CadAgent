# 0002 Independent geometry checks

## Decision

Keep the target, the model-building operation and the measurement of its result separate. Language models can propose geometry. The host freezes explicit obligations before building. Only a measurement of the live output can close a workbench turn. The same measurement library is usable by a local script or an external agent without a provider or an open FreeCAD document.

The command below reads local, trusted OpenCascade BREP files in the same world frame, in millimetres. It does not run submitted code, open FCStd documents, modify files or select a provider. Run it in a fresh process from the plugin directory using FreeCAD Python. Prefer an argument array over interpolating user text into shell commands.

```powershell
..\..\bin\python.exe -I -B -X utf8 scripts/check_cad_contract.py --brep candidate.brep --spec checks.json --before original.brep
```

## Workbench

**CAD tools → Independent geometry check…** resolves one whole output in world coordinates. Select the tree object if multiple outputs exist. The dialog reimports a private BREP and compares it with the live output before checking. Switching the document or the output invalidates the check on the next action. Export uses new local files and preserves the exact bytes that the check read. The kernel parses external BREP files only inside a separate, cancellable FreeCAD Python process with a 30-second timeout. The GUI refuses a different kernel version, unexpected row sequence, changed input digests, invalid result or disagreeing exit code. Only the local candidate snapshot is round-tripped in the live FreeCAD process. The dialog refuses a byte-identical reference to avoid evaluating its own export. Use a separately maintained specification or construction text if the independent reference has identical serialization. No chat message, feature, undo snapshot or provider call is required for a successful check.

## Independent inputs

Choose exactly one target. Record it before asking a generator to produce or modify a part.

| Option | Scope |
| --- | --- |
| `--request TEXT` | The complete, supported Chinese construction grammar. Pass `-` for UTF-8 standard input. Additional clauses and unresolved placements return `uncovered_request`. |
| `--reference expected.brep` | A separately provided reference solid or compound. Compare solid count, both volume differences and conservation against the intersection. Combined absolute residual tolerance is 0.000001 mm³. A file cannot reference itself. |
| `--spec checks.json` | Explicit checks only. A version 1 UTF-8 JSON object contains at least one of `requirements`, `spatial` and `change`. A change requires `--before`. Only a change may supply a baseline. |

The caller controls the independence of these files. Matching a second copy of the same model cannot establish design intent. Digests record input identity and do not establish provenance.

### Example of an approved change

This checks that a cylindrical void opens along +X, that its measured bore starts at X=30, and that all changes from the original solid remove material within one permitted box. The point (24, 9, 5) is a point inside the void. Its 2.4 mm clearance is a lower limit. The separately declared 5 mm diameter is an equality check.

```json
{
  "version": 1,
  "requirements": [
    {"kind": "extent", "axis": "X", "value": 32},
    {"kind": "bore_group", "axis": "X", "diameter": 5, "depth": 9, "through": false,
     "count": 1, "positions": [{"Y": 9, "Z": 5}], "entry": {"side": "max", "value": 30}}
  ],
  "spatial": {
    "solids": 1,
    "checks": [{"kind": "opening", "at": [24, 9, 5], "axis": "+X", "radius": 2.4, "backed": true}]
  },
  "change": {"operation": "remove", "regions": [{"min": [21, 6, 2], "max": [30, 12, 8]}]}
}
```

- `requirements` is a list of up to 64 records validated by [supported_requirement](../core/design_requirements.py). Types include the world envelope (`min`, `max`, `center`, `extent`), `volume`, `solid_count`, `outer_diameter`, `end_centers`, `face_span`, `bore_group` and an ordered `material` reference. A `relation` requires a material reference. An ordered material check uses an absolute residual tolerance of 0.0001 mm³. Numeric dimension checks generally use 0.0001 mm. Geometry analysis may abstain near kernel tolerances.
- `spatial` requires an integer solid count and 1–12 literal checks accepted by [DesignBrief](../core/design_intent.py). Examples include `filled`, `void`, `opening`, `open_void`, `sealed_void`, `connected` and `separated`. Feature names, auto-selected points and code are unavailable. An opening tests a straight exit and material in the lateral directions. A backed opening also requires material behind the point. Outside access can follow a curved or offset route.
- `change` compares both material differences against a union of 1–64 closed world boxes. `add` requires positive addition and zero removal. `remove` requires positive removal and zero addition. `change` requires a non-empty change in either direction. Any positive residual beyond the allowed union fails. The region alone places no further constraint on the shape inside it.

## Protocol

Read one JSON object with `schema` equal to `cadagent.check/1`. Store the process exit code, `inputs` hashes, `freecad` version and `rows` with each revision.

| Code | Status | Interpretation |
| --- | --- | --- |
| 0 | `verified` | Every declared row passed. A partial specification certifies only that scope. |
| 1 | `mismatch` | At least one condition has a measured discrepancy. Inspect any additional unknowns. |
| 2 | `unconfirmed` | No complete determination. Inspect `reason` or unknown rows. |

A missing response, timeout, unexpected schema, failed process or inconsistent exit code is unconfirmed. A caller must never convert any of these into acceptance. Validate the recorded input digests against the intended revision before using a previous result.

`geometry` reports the actual world bounds, volume and solid count. Supplemental `axial_bores` readings cover recognizable axis-aligned cylindrical walls. A null `through` means unknown. An empty bore list cannot establish absence of other types of holes. For a reference comparison or a failed material check, `largest_missing` and `largest_extra` locate up to eight largest differences per side if the kernel can resolve their bounds. For a measured local change, `largest_added` and `largest_removed` describe the changed solids. These locations do not authorize edits.

The CLI accepts BREP files up to 32 MiB, up to 64 solids and 2,048 faces per input, and JSON up to 64 KiB. Use trusted local inputs and a process timeout. No approval of strength, manufacturability, tolerancing, surface finish or a complete design follows from these checks.
