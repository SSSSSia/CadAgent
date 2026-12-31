# Changelog

## Unreleased

- The workbench now builds open-ended drafts directly with FreeCAD Python by default. A successful first attempt displays the solid and its measured size in one model request. Select Precise modeling from the menu to use the feature planning workflow.
- The first camera fit now uses the final viewing direction. Empty workspaces receive an undo snapshot before the first direct draft.
- Open-ended creations can try one alternative construction with explicit checks after three failed graph preflights. The workbench shows when it switches methods and groups repeated findings.
- Connection diagnostics identify upstream intersections and strict span limits. Numeric formulas accept either name or $name for a declared parameter and reject conflicting coefficients.
- Open-ended requests can produce editable drafts with host-selected checks for material, joints and passages. The workbench separates design assumptions from geometry measured in the document.
- Added rigid rotation about a pivot, round arc sweeps and curved connections relative to a support. Existing saved workflows can still use the legacy Python helpers.
- Chat now has a collapsible timeline and a separate measurement summary. The dock keeps Activity in the menu, offers an editable retry after a stopped design and follows the latest message across layout changes.
- Checks shows the selected report’s status and moves technical notes below the readings. The redesigned composer, quick actions and empty state support light and dark themes.
- Inferred openings with material blocking a required ray can be corrected before the graph runs. A retry can reuse the unbuilt graph or change its geometry. Frozen checks still apply after the first accepted declaration.

## v1.4.1 (2026-11-15)

A full review cycle (S11): three parallel deep reviews produced 79 findings;
this release fixes the 2 P0s, all 13 P1s, and the high-value P2s. Geometry
that used to be silently wrong is now correct or fails loudly.

- **Geometry (P0)**: `mirror()` dropped the FreeCAD result — mirroring was a
  silent no-op. `hole(d, depth=…)` and the `cboreHole` counterbore anchored
  their cutters below the workplane, so blind holes cut nothing and
  counterbores vanished on upward-extruded solids; they now anchor at the
  solid's top face and verify material was actually removed (off-footprint
  locations raise). `revolve(<360°)` yielded an open Shell; it now revolves
  a face and returns a Solid.
- **Session & stop**: an interrupted stream no longer writes truncated
  `tool_calls` into history (they poisoned every later request with 400s).
  Queued steering input survives every finish path (plain-text finish, stop,
  API error, iteration cap) instead of vanishing. ReAct rounds no longer
  wipe the chat history each turn; streaming bubbles use a bounded replace
  range so mid-run messages stay. Late events from an abandoned LLM call are
  dropped by a per-call sequence guard. Stop lands in ~1s during the
  connect/TTFB phase too, not only during the body.
- **Undo ↔ parametric rebuild**: restore opens the snapshot before closing
  the replaced document (a failed open can no longer destroy unsaved work).
  Undo renames the document to the snapshot basename; history rows and the
  ƒ(x) rebuild now resolve by the restored Label. A failed rebuild restores
  the session variables. Parameters accept trailing comments and scientific
  notation, and unreplaced parameters are reported instead of silently
  keeping old values.
- **Modeling polish**: `extrude()` consumes the sketch on the clone only
  (fork chains work like CadQuery); `translate()` keeps the primitive tag so
  `.box().translate().shell()` works; `revolve` axis points are
  workplane-local (CadQuery semantics) and a geometrically closed profile
  works without `close()`; `rarray` validates spacings; the parser no longer
  executes a merely-quoted `<tool>` tag; repeated-error detection actually
  fires (normalized signatures).
- **Robustness**: the vision tools run off the main thread behind a nested
  event loop — pressing Stop abandons the call instead of freezing FreeCAD
  for minutes. The regression gate isolates `CADAGENT_DATA_DIR` and no
  longer wipes the user's real undo snapshots. `.env` moves to the user
  data root (read-only installs can save settings). Fillet/chamfer
  applied/skipped statistics reach the model result.
- Tests: 838 (mock suite). The FreeCAD behavior gate grew to 50 checks
  (mirror flip, blind hole, counterbore placement, 90° revolve) and passed
  on FreeCAD 1.1.1.

## v1.4.0 (2026-11-03)

The remaining roadmap items: assemblies, split loop actions, the workbench
icon on toolbar commands, viewport marks, Addon Manager metadata, and the
Chinese TS catalog.

- **Assembly**: `assemble_links(name, links)` creates an assembly document
  of `App::Link` objects. Each link names a source document and object,
  plus a placement (millimetres and yaw/pitch/roll degrees).
- **Loop actions**: `CallLlmAction`, `ExecuteToolsAction`, and `FinishAction`
  replace the single dataclass. A field from another kind is rejected.
- **Marks**: the Mark button writes the current 3D selection into the input
  as `[mark] label (name) face … at (x, y, z)`.
- **Icon**: toolbar commands use `CadAgentWorkbench.svg`.
- **Distribution**: `package.xml` for the Addon Manager. `CONTRIBUTING.md`
  and `adr/0001-stdlib-loop-and-translations.md`. Chinese UI text is
  `resources/translations/cadagent_zh.ts`. A `.qm` file is optional.
- `workplane(origin=(x, y, z))` sets a global origin. One `circle()` can be
  revolved without `close()`.
- Tests: 792 (mock suite). FreeCAD behavior script: 46 checks, including
  the assembly link and the circle-revolve torus, passed on FreeCAD 1.1.1.

## v1.3.0 (2026-11-03)

`Workplane("XZ")` and `Workplane("YZ")` now build geometry on those planes.
A sketch extrudes along the CadQuery normal: XY +Z, XZ −Y, YZ +X. `origin`
stays in global coordinates, and `.workplane(offset)` moves along that normal.
Holes, shell, and the default revolve axis use the same frame.

- **Planes**: box, cylinder, cone, sphere, torus, and extrude are oriented
  with the plane. Unknown names such as `"front"` still raise.
- **Streaming**: LLM reads no longer mark the socket timed-out, so a slow
  first byte does not abort the turn. Stop still closes the socket.
- **Chat**: a failed tool is one line in the panel. Expected execute
  failures are not FreeCAD `PrintError` popups.
- **Vessels**: a labeled cup or bowl that is only an open tube does not
  pass as finished. `.loft()`, `.faces()`, and `.cutThruAll()` are rejected
  before execution.
- Tests: 776 (mock suite). The FreeCAD behavior script is 44 checks,
  including the new plane orientation cases, and passed on FreeCAD 1.1.1.

## v1.2.0 (2026-11-03)

Modeling primitives and the engineering pass. CadQuery-style code can now
array holes, revolve a closed profile, shell a plain box or cylinder, and
fillet or chamfer selected edges. Stopping a turn no longer waits out the
full network timeout, and the panel follows Chinese when FreeCAD (or
`CADAGENT_LANG`) does.

- **Workplane**: `polarArray` / `rarray`, `hole` / `cboreHole`, `revolve`
  (with `moveTo` / `lineTo` / `threePointArc` / `close`), `shell` limited to
  a plain box or cylinder, and `fillet` / `chamfer` with an edge selector.
- **Parameters**: a column-0 `NAME = number` anywhere in a segment is
  extracted. Successful code history keeps the newest 50 segments
  (`MAX_CODE_HISTORY`) and says so when a rebuild drops older ones.
- **Stop**: LLM reads use one-second socket slices. Stop keeps the partial
  reply and marks the turn interrupted.
- **UI language**: `ui/strings.py` (`en` / `zh`), `CADAGENT_LANG` overrides
  the FreeCAD language preference.
- **CI**: GitHub Actions runs compileall, ruff (E/W/F, line length 100, no
  import sorting), and the mock pytest suite. The FreeCAD behavior script
  stays a local gate.
- Tests: 758 (mock suite, no FreeCAD).

## v1.1.0 (2026-10-31)

Parametric regeneration (ROADMAP 12.2): the parameter contract is now a
closed loop — edit values in the UI and the model rebuilds deterministically,
without an LLM call.

- **Code history**: every successfully executed `execute_code` segment is
  recorded (with its target document) and persisted with the session,
  replacing the never-populated `parametric_code` placeholder.
- **Rebuild engine** (`rebuild_with_params`): snapshots all involved
  documents first (rebuild is undoable; failures roll everything back),
  removes only cq_show-owned objects (user geometry untouched), replays the
  history with the new parameter values, and runs the CAD quality gate.
  Cross-segment variable continuity is preserved.
- **ƒ(x) button + parameter dialog**: editable table of the extracted
  parameters; invalid values are rejected in-dialog; running agent blocks
  rebuild with a clear message.
- Regression gate: the real-FreeCAD verification script gained Part D
  (build → rebuild OD 40→60 → undo → user object survives), now 35 checks.
- Tests: 693 → 714.

## v1.0.0 (2026-10-31)

First stable release. This version concludes the S0–S7 hardening plan
(70 catalogued issues from a full code & functional review — all resolved,
documented, or triaged to the roadmap).

### Data Integrity & Snapshots
- Snapshot stacks are now per-document: consecutive undo rolls back the
  correct document in multi-document workflows, with no duplicate documents.
- Lifecycle invariant enforced: a snapshot file exists on disk **iff** it is
  in a stack (restore deletes on success, pushes back on failure).
- `saveCopy`-based snapshots preserve `FileName`/`Label`/`isTouched`; untitled
  documents no longer get hijacked into saving over a snapshot file.
- Auto-fix retry failures no longer silently consume an undo level.
- Restore no longer forces the camera to isometric (fitAll only).

### Data Location & Migration
- User data moved out of the install directory to
  `<FreeCAD user data>/CadAgent/{sessions,snapshots,uploads,log}`
  (override: `CADAGENT_DATA_DIR`; existing data migrates automatically once).
- Log rotates at 5 MB with 3 backups.

### CQ Semantics (CadQuery alignment)
- `extrude(H)` rises from the workplane (z=0 → +H), **not** centered;
  `both=True` extrudes the full height symmetrically (z=-H → +H) for all
  sketch types.
- `Workplane("XZ"/"YZ")` fails honestly with reorientation guidance instead
  of silently building on XY; `origin=(x,y,z)` and `.workplane(offset=N)`
  are now honored.
- `cq_show` only manages objects it created (`cqobj_` Name prefix) —
  user objects with the same Label are never overwritten.

### Quality Gate & Self-Correction
- Structured topology issues with conservative fail on unknown codes;
  zero/tiny-volume detection; assembly-mode auto-downgrade for legitimate
  multi-part designs.
- Auto-fix results carry honest OK:/FAIL: first lines; all fixed code passes
  a compile gate before retry; shared `import cadquery` fixer no longer
  corrupts aliased imports.

### Agent Loop & Context
- Pi-inspired five-section compaction checkpoints and hybrid token
  estimation calibrated by provider usage.
- Steering queue: input sent mid-run is injected at the next LLM call
  boundary; stop no longer fakes success.
- Session store validates session ids (12-hex) before any filesystem access.

### UI Stability
- Per-turn state reset fixes the ReAct display wipe; steering input box;
  IME-composition-safe Enter; thread registry prevents Qt fatal destroys;
  link clicks restricted to http/https; safe HTML rendering (escaped cells,
  randomized sentinels); status bar shows the live parameter table.

### Security
- `SANDBOX_BUILTINS` renamed and documented as **not** a security boundary;
  Security Notes section added to both READMEs.

### Hygiene
- Dead code removed (~470 lines): unused LLM client functions, legacy
  single-shot prompts, controller dead fields, half-wired reasoning
  pipeline, duplicate InitGui activation blocks.
- AGENT/REACT prompts assembled from shared section constants
  (byte-identical to the previous text, drift-guarded by tests).

### Tests
- 576 → **693** unit tests plus a 30-check real-FreeCAD behavior regression
  script (`scripts/verify_freecad_behavior.py`).
