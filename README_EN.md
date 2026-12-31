# CadAgent — FreeCAD CAD Agent Workbench

**v1.4.1**

[中文](README.md)

[![CI](https://github.com/SSSSSia/CadAgent/actions/workflows/ci.yml/badge.svg)](https://github.com/SSSSSia/CadAgent/actions/workflows/ci.yml)

Build geometry in FreeCAD from natural language, retain editable features and inspect the actual material added or removed by a revision. Use the workbench directly or bring parameter proposals from another tool for local review.

**Try a bounded edit.** Deepen one hole by 5 mm and preserve the rest. A proposal can match the target depth, envelope and volume while displacing a different hole. A declared change boundary prevents the workbench from applying that proposal. [See the comparison and interchange format](adr/0003-reviewed-parameter-edits.md).

## Features

- **Structured modeling** — Store an editable graph with the model. Check parameters, references, coordinates and Boolean relationships before evaluation. Repair individual fields of a rejected draft during the same turn.
- **CadQuery-style extension** — The included `cq.Workplane` API calls FreeCAD Part directly. It supports arrays, holes, revolutions, limited shelling, fillets and chamfers.
- **Completion and correction** — Compare committed solids with the requested dimensions. Stop on confirmation, no further evidence or an exhausted budget. Unconfirmed items remain visible.
- **Natural language design** — Start with a brief description and refine the shape and dimensions over subsequent turns. Unspecified dimensions stay provisional.
- **Eight agent tools** — Modeling, verification, camera, undo, export and image tools are selected for the current task.
- **Parametric Rebuild** — Named parameters at column 0 (e.g. `OD = 200`, anywhere in the segment) are extracted automatically and injected into later turns' context; click **Parameters** above the input field to edit values and rebuild the model deterministically (replays this session's most recent successful segments with zero LLM calls; snapshots first, fully undoable). Open **••• → Activity** to see the current parameter summary.
- **Multi-document parts and assemblies** — Create parts in separate documents. `assemble_links(name, links)` places them in one assembly document with `App::Link`, including position and rotation. Multi-solid groups are still recognized in assembly mode
- **Enhanced Geometry Analysis** — Detects cylinders, cones, spheres, helix surfaces, hole patterns, symmetry, and wall thickness
- **CAD Quality Gate** — Automatic geometry quality check after each code execution (solid integrity, topology validity, dimension sanity). Blocks agent from finishing when quality fails.
- **CAD Helper Functions** — Built-in CQ-style Workplane API and legacy helpers (extract_solid, safe_fuse, safe_cut) to prevent common boolean operation errors
- **Visual Auxiliary Verification** — capture_view and analyze_image provide supplementary visual checks
- **Revision and recovery** — The agent can revise a rejected draft within the request budget. Rollbacks show a reason when evidence is available. Technical details open on demand.
- **Progressive Context Injection** — Automatically injects phase-aware reference snippets based on current agent state (first execution, quality failure, repeated errors, approaching iteration limit), saving tokens and focusing LLM attention
- **Classified Quality Feedback** — When quality gate fails, injects specific fix instructions based on failure type (NO_SOLID, MULTI_SOLID, COMPOUND_SHAPE, etc.) instead of generic "fix geometry"
- **STL/OBJ Export** — Supports STEP/IGES/STL/OBJ export formats; STL is suitable for 3D printing. Automatic quality check before export
- **Smart Clarification Policy** — Automatically assumes reasonable defaults (clearance holes, wall thickness, origin position), only asks user when critical dimensions are missing
- **Build progress** — The banner shows the current action. Chat keeps a concise record of the work, observations and measured results. You can add instructions or stop a running request.
- **UI language** — Follows the FreeCAD language (Chinese or English). Override with `CADAGENT_LANG`. Chinese strings live in `resources/translations/cadagent_zh.ts`
- **Viewport marks** — Pick a face or edge in the 3D view, then press **Mark**. The selection is inserted as a `[mark]` line
- **Undo/Rollback** — Automatic document snapshot before each code execution. Stacks are per document, with a global cap of 10 (`MAX_SNAPSHOTS`)
- **Session Management** — Multi-turn conversation history persists across FreeCAD sessions
- **Dual-Mode Support** — Automatically adapts to both Tool Calling and ReAct XML LLM calling modes
- **Token Budget Management** — Automatically trims history messages to prevent exceeding API context length limits
- **Settings Dialog** — GUI for configuring API, model, and Agent parameters with 7 provider presets and connection testing

## Architecture

```
Modeling loop
  Request → constraints and coverage → feature graph or Python → FreeCAD → measurements
  Failed check → draft correction or rollback → fresh measurements → completion or open issues

Code Execution Flow:
  LLM generates: cq.Workplane("XY").box(10,20,30).cut(hole)
    → cq module translates: .box() → Part.makeBox(), .cut() → safe_cut()
    → FreeCAD viewport shows 3D model in real-time

Available tools (8)
  apply_features     — Create, edit or repair a feature plan
  verify_geometry    — Measure position, dimensions, holes and volume
  set_view           — Adjust the camera without editing geometry
  execute_code       — Execute CadQuery-style code to create/modify geometry (with CAD quality gate)
  undo_last          — Undo the last code execution by restoring a document snapshot
  export_step        — Export document to STEP/IGES/STL/OBJ file (with pre-export quality check)
  capture_view       — Capture 3D viewport and analyze with vision model
  analyze_image      — Analyze a user-uploaded reference image
```

## Installation

1. Rename this project folder to `CadAgent` and copy it to FreeCAD's `Mod/` directory:
   - **Windows**: `%APPDATA%\FreeCAD\Mod\` or `<FreeCAD installation directory>\Mod\`
   - **Linux**: `~/.FreeCAD/Mod/`
   - **macOS**: `~/Library/Preferences/FreeCAD/Mod/`

   Example final path: `.../Mod/CadAgent/InitGui.py`

2. Copy `.env.example` to `.env` and fill in your API configuration:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` with your provider's details (see `.env.example` for more examples):
   ```env
   API_BASE_URL=https://api.siliconflow.cn/v1
   API_KEY=sk-your-api-key-here
   MODEL_NAME=Pro/zai-org/GLM-5.1
   ```
   Any OpenAI-compatible API provider works: SiliconFlow, OpenAI, DeepSeek, ZhipuAI, Qwen, Moonshot, local Ollama, etc.

   Alternatively, use **CadAgent Settings** from the FreeCAD menu or the **Settings** button in the panel to configure via GUI with provider presets and connection testing.

3. Restart FreeCAD and select the **CadAgent** workbench from the dropdown menu.

## Usage

1. Switch to the **CadAgent** workbench — the chat panel opens automatically on the right
2. Describe the part you want to design, for example:
   - "Design a flanged cylinder, OD 200mm, flange radius 125mm, height 400mm, with 12 bolt holes"
   - "Create an L-bracket 100x50x30"
3. Click **Send**. The agent uses a feature graph or Python. Enter “top view” or “fit all” to change the view locally.
4. Check the measurements and outstanding requirements. Use “measure dimensions and volume” for a local reading.
5. Choose **Update** to add instructions while a turn is running or **Stop** to interrupt it. Use **Parameters** to rebuild with different inputs and **Undo** to restore a snapshot.
6. Use **+** for a new chat or choose a saved conversation from the dropdown. Open **•••** for Activity, settings and session management.

### Reading the build history

Select **Work log** to expand or collapse a turn. Measurements and actions stay visible. Older steps fold on the next request unless you reopened them or are reading earlier messages. Select **↓** to jump to the latest message.

- **Plan** and **Preflight** describe proposed checks and possible conflicts before building. No solid has been measured at this stage.
- **Build**, **Found** and **Change** follow the actual order of attempts. A discarded trial leaves the previous draft as the starting point. Dimension arrows show changes to inputs.
- **Measured** and **Recheck** report specific readings. Review the draft's shape and open **Checks** to distinguish assumptions, private trials and document geometry.
- When the turn stops without a model, **Edit request** copies the text back for you to revise and send. It leaves existing drafts alone. Attach images and marks again when needed.
- Saved conversations are historical. Use **Measure** to inspect the current part.

### Local construction and independent acceptance

In an empty workspace or empty document, try “新建长方体，最小角点(-2,3,-4)，XYZ尺寸32×18×24。从(30,9,5)沿-X钻半径2.5、深9的盲孔。” Then send “仅把盲孔深度改成 12 毫米，其余保持不变。”

For a fully specified subset of Chinese requests, CadAgent constructs an editable feature graph locally. It compares material, holes and declared relations with the request before and after publication. Supported operations include world-space blocks, cylinders defined by endpoints, ordered booleans, centered end projections and blind axial drilling at explicit entries. Equal-valued drivers require a unique geometric match. Ambiguity, extra instructions or an occupied document leave creation to the usual agent flow, which can call a model.

Select one whole output object in the tree and open **CAD tools → Independent geometry check…**. Choose the full construction text, a JSON specification, or an independent BREP in the same world frame. A change check also needs the pre-edit BREP. Use trusted local inputs and new names for exports. The report's candidate digest corresponds to the BREP exported from this dialog. Acceptance covers only the declared checks.

A script or an external agent such as Codex or Claude Code can export a candidate BREP and check it against independently maintained inputs. Run this from the plugin directory with FreeCAD Python. The command opens no document and needs no model settings.

```powershell
..\..\bin\python.exe -I -B -X utf8 scripts/check_cad_contract.py --brep candidate.brep --spec checks.json
```

This example `checks.json` checks only the solid count and the stated bore group.

```json
{"version":1,"requirements":[{"kind":"solid_count","value":1},{"kind":"bore_group","axis":"X","diameter":5,"depth":9,"count":1,"through":false,"positions":[{"Y":9,"Z":5}],"entry":{"side":"max","value":30}}]}
```

Use `--request "complete construction text"` or `--reference expected.brep` in place of `--spec checks.json`. The JSON verdict and exit code cover the supplied conditions only. Exit 0 means verified, 1 means a measured mismatch, and 2 means unconfirmed, including unsupported text. See the [versioned data contract and bounded edit example](adr/0002-independent-geometry-checks.md).

### Review a parameter edit

1. On a CadAgent feature graph with editable parameters, open **Parameters → Review edit**. Edit the values by hand, or export the current parameter list and ask another tool to fill in only `changes` in a copy. Use **Import proposed values** to review it locally.
2. Optionally provide the complete final construction text or an independent JSON specification. A `change` compares to the original live body. Preview alone checks agreement with the approved draft.
3. Choose **Preview 3D changes**. Inspect added material in green and removed material in orange-red. Any failed or unknown declared check blocks the reviewed edit. Changing the values invalidates the preview.
4. Choose **Apply reviewed edit**. The workbench verifies the live output before committing. Reopen **Parameters → Review edit → Save previous edit report** while the revision and session are still current.

The user chooses all files. The workbench does not send them to an external service. Reviewed parameter edits require a CadAgent feature graph with editable parameters. The independent checker can also examine solids from scripts and imports.

### Reading the panel

Chat shows the latest status beside the tabs. In Checks, the status belongs to the selected report. A verified result covers the recognized requirements backed by measurements. Editing or moving the object, changing the active document, or reopening a conversation leaves earlier readings available for reference. Measure again before using them.

- **Chat** shows the current action and the previous observation. The recap distinguishes preflight findings, measured results and provisional design choices. When a retry changes one identifiable cutter length, it shows the before and after values. Open **View checks** for the evidence or **Design notes** and **Full reply** for the accompanying model text. Rejected summaries stay in local history and are marked as untrusted.
- **Checks** lists discrepancies and unknowns first. It identifies inherited requirements, protected values and rejected candidates. Sample locations and operation details follow the measurements. When the original request is available, you can review it and draft a clarification or correction. Drafting leaves existing input intact and requires an explicit send.
- Open **••• → Activity** for requests, extractions, tool calls and retries. After a failure, **View details** opens the same page. **Back** returns to the previous tab. Expand **Usage** for reported tokens and the number of calls supplying each figure. The context estimate appears at the bottom. The text count includes extraction and excludes vision requests and HTTP retries. A dash means data is unavailable. Restoring a session shows up to 200 recent tool records without estimating past usage.
- **Direct modeling** is the workbench default for open-ended creations. The agent calls FreeCAD Python with a complete construction. On failure the edit rolls back and the agent can try again, up to three requests in total. After success, the host fits the view and reports measured overall dimensions without another model call. The draft may lack an editable feature graph. Function and appearance still need review.
- Enable **••• → Precise modeling** before sending to use feature planning and spatial checks for open-ended requests in this panel. Explicit dimensions, protected edits, measurements and read-only requests retain their own handling. **Checks** separates user requirements, design assumptions and FreeCAD measurements.
- For open-ended graphs the host selects probes before evaluating the shape. It can inspect backing material, both exits of a through opening, joints and free passages. Accepted probes stay fixed on retries. Explicit user constraints take precedence. These local observations leave use, appearance and comfort for review.
- Graphs support signed rotation about a pivot, round sections swept along a three-point arc and curved connections on a support. The initial view can favor measured access directions. See the [design and progress notes](adr/0004-open-design-progress.md).
- Checks cover solid counts, world bounds, balls of material or empty space, directional sections, straight openings, sealed cavities, connectivity and minimum separation. A point without a radius only establishes local membership. Sections measure total material along a ray. An opening also checks a clear radius to the exterior and four lateral rays. Local samples cannot certify every surface, appearance or function.
- If the request defines a complete material reference, FreeCAD tests the proposed checks against that reference before accepting them. Inconsistent checks can be corrected while retaining the unexecuted graph. Once accepted, the criteria are locked. FreeCAD evaluates the graph privately and measures the document again before commit. Python output must pass the same checks. Failed or inconclusive spatial checks block publication. A successful comparison with AI assumptions still needs user review.
- A turn allows one automatic correction with independent material comparison. Pure translation must preserve all material. Extending a cut must remove only the required clearance. When the failed region can be localized, numeric patches are restricted to the affected branch. A failed trial that loses previously passing spatial checks does not replace the earlier measured draft. A document change invalidates that draft.
- A graph with unused parameters can receive one extra in-memory diagnosis after basic compilation to report simultaneous spatial problems. This never publishes a shape or relaxes validation. Three failed briefs or spatial checks stop retries and leave the report accessible in chat. All retries share the overall request budget.
- **Replan** ends graph repair after three faults during automatic sampling. An open-ended creation can switch once to Python if the host already permits it, no checks have frozen and no protected edits are pending. The new proposal must supply check points before construction. FreeCAD measures the resulting geometry. An invalid declaration stops this attempt. Once accepted, the checks remain fixed for subsequent repairs. Python output may lack an editable feature graph.
- If a connection cannot fit, preflight reports its span limit at the planned position. Intersections upstream can reduce the available extent. Only geometry measurements can establish what material actually remains.
- New single-body graphs report disjoint joins masked by later additions. Join a connecting part first. Groups of separate cutters and legacy replay retain their original behavior.
- Use `.center(u, v)` or `.transformed(offset=(u, v, n))` before sketching to shift a local workplane. Existing solids stay fixed. Nonzero rotations require `.rotate()` on a solid.
- The agent offers `capture_view` only for requested screenshots or visual review.
- **Measure** reads the current solid locally and keeps your draft. The local comparison command currently takes Chinese input, such as `核对当前模型的整体尺寸是否为 40×25×8 mm`. Each local reading covers only the values it measured.

When all explicit relations have fixed user coordinates and directions or can be independently located on a fully specified reference solid, the feature tool uses host-selected checks. Reference points are labeled in **Checks** and require a full material comparison as well. Missing references, multiple possible cavities or unrecognized dimensions disable reference sampling. Additional submitted checks remain binding.

### Openings, paths and cut volumes

- `open_void` requires a connection to the exterior, including through a winding passage. `sealed_void` requires isolation. A predicted opening at an automatic point can flag a questionable sealing assumption before modeling. Only the resulting shape can supply evidence.
- When the explicit requirement is exterior access and the plan adds a straight opening, a predicted obstruction prompts review of that assumption before building. The host never silently removes a check or cuts through a wall. Requested openings and frozen criteria still require measurement.
- Failed openings, clear paths and material paths can report the world coordinates of a measured obstruction or gap in travel order. Tangency, a shortfall in radius alone or an inconclusive Boolean operation leaves the original reading intact.
- `opening` with `backed: true` also requires rear material in the wall solid. A unique directed opening with an explicit opposite wall can activate this check. A world bottom applies only to +Z. Total material along one ray cannot establish uniform wall thickness.
- `clear_path` and `material_path` test the entire segment between `at` and `to`. An optional `radius` includes the end balls. For an automatically sampled clear path, select two ends, for example `@tool.min.Y` and `@tool.max.Y`.
- Set `keep_clear: true` on a cut only when its removed region must remain empty. Each rebuild measures the actual removed material with the current parameters and follows its placements, including pattern copies. Inconclusive results block publication. The check supports up to eight cuts and 32 placed regions with unique paths to the output. Ordinary cuts allow later additions. Native conversion declines graphs with this protection.

### Protected edits

The repair tool lists local parameters and literal numeric fields separately. Existing formulas, shared drivers and frozen criteria stay protected. A preflight error during sampling leaves the brief open for correction along with the graph.

For a request such as “Change the projection along -Y from 7 mm to 11 mm, keep everything else unchanged”, the host locates a unique supporting shoulder and end face. It tests the entire original section before proposing a local parameter change. A unique driver and independent bidirectional material agreement are required. A taper, step, multiple tips, an ambiguous direction or an inconsistent starting length prevents automatic editing.

### Automatic sampling and linked dimensions

For feature plans, the host can choose interior points before constructing a solid. **Checks** shows the source and coordinates of each automatic sample. Samples come from retained material, the overlap of a tool and its stock, or two distinct branches. Candidate measurements never guide the search. Retries keep the original world points. Measure again after a parameter edit.

| Structured input | Meaning |
|---|---|
| `{"kind":"opening","at":"auto","axis":"+Z"}` | Select the unique removal region. FreeCAD tests the outward path and material on four transverse rays. |
| `{"kind":"connected","at":"@a","to":"@b"}` | Sample each branch separately and test membership in the same solid. |
| `{"kind":"filled","at":"@a.min.Z"}` | Find retained material on the centerline toward the low Z end. Use `@row[0]` for the first pattern member. |
| `"@a.center.X"` | In a length or coordinate field, use the midpoint of the upstream world X interval. |
| `{"terms":{"@a.size.Z":1,"t":-1},"offset":1}` | Subtract parameter t from the Z span of a and add 1 mm. |

- Combine `min`, `max`, `center` or `size` with X, Y or Z. The solver requires proven extrema and rechecks the source solid before consuming each link. Cycles, missing references and uncertain post-cut bounds block publication. Angles and counts cannot reference lengths.
- Dashed arrows in **••• → Activity → Feature graph** show dimension links. Editing upstream parameters recomputes dependent positions and sizes. FCStd stores the formulas. Plans with these links currently cannot be converted using `/native`.
- Omitting `at` or `to` in a graph check is equivalent to `"auto"`. When all recognized relations are openings with explicit world points and directions, the host can supply those checks if the graph only declares assumptions and a solid count. A supplied list must still cover the user’s requirements.
- Preserve user-specified coordinates. Ambiguous regions, unresolved attachments and inconclusive searches require a more specific feature or literal XYZ. Without a cutter the host only tries the center of an exact envelope for air. Python extensions use literal XYZ. Successful samples cover the listed locations and relationships only.

### Positioning by two references

`attach` moves a copy of the input. Existing world-space `anchor` and reference centroids keep their meaning. Alternatively, use `source` to select geometry on the input and `reference.node` for the target. Both selectors support `{"kind":"bounds","at":["min","center","max"]}` for low X, center Y and high Z. Omit `align` to translate only. The optional `offset` is in world XYZ.

```json
{"id":"placed","op":"attach","input":"part",
 "source":{"kind":"plane","direction":"-Z"},
 "reference":{"node":"base","kind":"plane","direction":"X"},
 "align":"mate","gap":0}
```

- `mate` opposes two outward plane normals. Offset is in-plane and `gap` is nonnegative. Trimmed faces must overlap in projection. The solver also checks the minimum distance and solid interference.
- `coaxial` aligns circle, cylinder or straight edge axes. Supply both directions and only offset along the target axis. Coaxiality alone does not prove fit.
- Alignment uses the minimum rotation with a deterministic perpendicular axis for a half turn. There is no separate twist angle. Disambiguate selectors by radius, position, distance or adjacency. Placements that depend on actual faces cannot supply pre-build measurement points or length references.

### Linking checks to geometry

In **Checks**, use **Highlight** to mark matching faces temporarily or **Zoom to feature** to frame them. Select a face or an edge in FreeCAD and use **Find selected geometry** to bring matching checks to the top. Clear the highlight or leave Checks to remove the overlay. The geometry, existing selection and undo history stay intact. The camera keeps the last framing.

Location requires independent remeasurement and an unambiguous match on the current single solid. Historical, rejected and ambiguous results cannot locate a face. Checks for uniform circular groups compare the wording with the measured axis, count, center, diameters, spacing and through depth. Missing evidence keeps the check open.

- **Parameters** supports search by name or input path, filters, old and new values and downstream impact. Hidden edits remain in the draft. Unknown units are shown as a dash. Preview material changes and differences from prior requirements before applying intentional edits.
- **••• → Activity → Feature graph** shows the active object's saved graph. Select a node to inspect upstream inputs, downstream consumers and direct drivers. Review rejected operations and subsequent attempts in the second tab. The graph shows design values. Dependencies are not inferred for scripts or imported solids without a saved plan.
- **••• → Activity → Session usage** keeps numerical summaries for up to 200 closed Agent turns per session. Automatic local edits are included. Standalone local commands are excluded. Old data is never inferred. Enter two rates per million tokens in the same currency to estimate text cost for fully reported input and output counts. Rates disappear when the dialog closes. The estimate excludes caching, tiers, vision and transport retries.

From the plugin directory, run `..\..\bin\python.exe -I -B -X utf8 scripts/verify_workbench.py` with FreeCAD's interpreter. The test uses temporary documents and simulated providers. Add `--panel-only --dark` to check the narrow dark dock and viewport links.

### CAD tools and offline commands

Use **CAD tools** next to the session selector or enter one of the commands below. These paths work offline. Native conversion and assembly use FreeCAD 1.1.1 modules. Finish any open feature edit first.

| Command | Action |
|---|---|
| `/edit width=42` or `/feature base.size[0]=42` | Set a saved parameter or solve a uniquely driven feature input. Check dependencies in Parameters. |
| `/native` | Copy the active graph into a new document with constrained sketches, variables and PartDesign features. |
| `/native verify` | Read native dimensions, rebuild the graph, and compare positions, validity and solid material. Recompute before verification. |
| `/graph` | Verify the native copy and export to a new editable graph document. |
| `/assembly` | Select saved source solids, placements and rigid mates. A verified new file is saved under `assemblies` in the data directory. |
| `/assembly verify` | Check identities, placements, mate residuals, material and interference. Overlap above 0.000001 mm³ counts as interference. Up to 128 Boolean intersections are evaluated. Unconfirmed pairs are reported separately. |
| `/assembly update` | Resolve current source geometry and verify before committing. Save the open assembly to retain updates. Manual pose or constraint conflicts block the update. |

Native conversion supports single-body sequences of additive and subtractive features based on rectangles, circles and polygons, including revolutions. Fixed patterns expand into individual steps. Edit the variable set and direct dimensions. Only intact native copies generated by CadAgent can be read back. Imported sketches, intersections, driven instance counts, arbitrary Boolean trees and manual changes to feature order may prevent conversion. The source stays open.

Keep all source files when sharing an assembly. A planar anchor uses the area centroid of one matching face. Offsets use the world or parent source frame. Angles are in degrees. A member may have one rigid parent. Cycles and kinematic joints are unsupported. Use FreeCAD undo in native and assembly documents.

To save in a different directory, save the source parts first and use **CAD tools → Save linked assembly copy…**. FreeCAD 1.1.1 can retain the previous relative paths on a regular Save As. The plugin creates a new subfolder and rebuilds links at the destination. It writes only the assembly file. When moving the files together, keep the relative directory structure. Reopen the copy and run `/assembly verify`.

## Requirements

- FreeCAD >= 1.1 (with PySide6; the behavior gate runs on 1.1.1)
- Any LLM service with an OpenAI-compatible Chat Completions API (function calling support recommended for best results)

## File Structure

```
CadAgent/
├── Init.py               # FreeCAD module entry point
├── InitGui.py            # Workbench registration and panel loading
├── agent/
│   ├── __init__.py
│   ├── controller.py     # Agent controller (session state, run results)
│   ├── loop.py           # Pure-logic state machine (AgentLoop), returns LoopAction (with progressive context injection)
│   ├── prompts.py        # System prompts (CQ-style, Tool Calling + ReAct, with planning guidance and clarification policy)
│   ├── references.py     # Progressive reference snippet constants (auto-injected based on state)
│   ├── react_parser.py   # ReAct XML tag parser
│   ├── tool_defs.py      # Tool JSON Schema definitions (LLM function calling)
│   ├── tool_dispatch.py  # Registry-based tool routing and dispatch
│   ├── tools.py          # Tools, execution context and CQ injection
│   ├── feature_model.py  # Graph evaluation, incremental edits and pre-commit checks
│   ├── native_features.py # Native sketch and PartDesign conversion in both directions
│   ├── assembly_constraints.py # Rigid mates, updates and interference checks
│   ├── cq.py             # CadQuery-style chain API (Workplane class, runtime translation layer)
│   ├── cad_helpers.py    # CAD helper functions (extract_solid, safe_fuse, safe_cut, cq_show, etc.)
│   ├── assembly.py       # Assembly composition (assemble_links, App::Link + placement)
│   ├── annotate.py       # Viewport marks (selected face/point written as [mark])
│   └── code_fixes.py     # Code pre-check, auto-fixes, error hints (including CQ-specific patterns)
├── core/
│   ├── __init__.py
│   ├── config.py         # Environment config, .env loading (data root first), runtime reload
│   ├── paths.py          # User data root resolution (CADAGENT_DATA_DIR)
│   ├── llm_client.py     # LLM API client (OpenAI-compatible + streaming)
│   ├── logger.py         # Dual logging (FreeCAD Console + file)
│   ├── session.py        # ChatSession management (with parameter table and parametric code)
│   ├── session_store.py  # Session disk persistence
│   ├── doc_analyzer.py   # Document geometry analysis (FreeCAD layer)
│   ├── geometry_analyzer.py # Pure-data geometry analysis (cones, spheres, helix, hole patterns, symmetry, wall thickness)
│   ├── quality.py        # CAD quality gate (structured pass/fail analysis, with "do not claim" guardrails)
│   ├── vision_client.py  # Vision model API client (screenshot and image analysis)
│   ├── text_utils.py     # Text processing utilities
│   ├── snapshot.py       # Document snapshot system (undo/rollback)
│   └── token_budget.py   # Token budget management
├── ui/
│   ├── __init__.py
│   ├── panel.py          # Chat-style dock panel (mixin composition + thread orchestration)
│   ├── panel_ui.py       # Panel UI construction (layouts, widgets, styling)
│   ├── panel_stream.py   # Streaming output rendering (chat bubbles, 80ms batched updates)
│   ├── panel_session.py  # Session list management (switching, history restore)
│   ├── panel_status.py   # Reactive status bar (elapsed time, iteration count, tool name display)
│   ├── params_dialog.py  # Parameter editor (deterministic rebuild)
│   ├── strings.py        # UI string catalog (en/zh, CADAGENT_LANG override)
│   ├── chat_renderer.py  # Markdown → HTML rendering (with syntax highlighting)
│   ├── theme.py          # Light/dark mode theme colors
│   └── settings_dialog.py # Settings dialog (7 provider presets, connection test)
├── scripts/
│   ├── verify_freecad_behavior.py  # FreeCAD kernel checks
│   ├── verify_workbench.py         # FreeCAD GUI checks
│   └── benchmark_cad.py           # Fixed-response and optional online benchmarks
├── tests/                # Unit tests (no FreeCAD dependency)
├── .env.example          # API config template
├── .gitignore
├── LICENSE
├── README.md             # Chinese documentation
└── README_EN.md          # English documentation
```

## Technical Details

- **CQ Runtime Translation Layer** — `agent/cq.py` is about 1000 lines. Each `Workplane` method calls the FreeCAD Part API directly. LLMs write CadQuery-style chain code; `box()`→`Part.makeBox()`, `cut()`→`safe_cut()`, `translate()` returns new objects (avoiding FreeCAD's in-place mutation trap). Extrude follows the workplane normal (`both=True` extrudes symmetrically). `XY` is +Z, `XZ` is −Y, and `YZ` is +X. `origin` is global, and `.workplane(offset=N)` moves along that normal. Also included: `polarArray`/`rarray`, `hole`/`cboreHole`, `revolve` of a closed profile, `shell` limited to a plain box or cylinder, and `fillet`/`chamfer` with an edge selector.
- **Dual-Layer Architecture** — AgentLoop (pure-logic state machine) separated from UI thread orchestration, independently testable
- **Thread Safety** — LLM API calls run in a background QThread; FreeCAD API operations (tool execution) return to the main thread via Signal/Slot
- **Standard Library Only** — HTTP requests use `urllib` — no external Python package dependencies (CadQuery not installed)
- **Compatibility** — Automatically detects whether the model supports Tool Calling, falls back to ReAct XML tag mode; error hints support both CQ-style and native FreeCAD API patterns
- **Placement and revision benchmark** — Use `--suite relations` with the benchmark and audit commands to test a face placement, its revision and an offset passage. The report counts actual final graph relationships in `published_links`. Paired reporting keeps directional evidence separate from full material comparisons. The `agreed` metric requires both the analytic check and the appropriate independent audit.
- **Spatial benchmark** — With FreeCAD Python, run `-I -B -X utf8 scripts/benchmark_cad.py --suite spatial --output trial.json --geometry-dir trial-brep` for fixed responses. Adding `--online` uses the configured service and may incur charges. Run `-I -B -X utf8 scripts/audit_cad_geometry.py --report trial.json --geometry-dir trial-brep --output audit.json` separately with fresh output paths. The audit checks both material differences for fixed references and only the specified ray relations for the undimensioned task. Use `--intent-only` with the workbench script for an offline GUI check.
- **Regression tests** — Run `python -m pytest tests` for logic tests. Use FreeCAD's Python for the offline [kernel](scripts/verify_freecad_behavior.py) and [workbench](scripts/verify_workbench.py) checks. For independent material checks and repeated trials see the [geometry audit](scripts/audit_cad_geometry.py) and [trial summary](scripts/summarize_cad_repeats.py).

## Security Notes

CadAgent executes LLM-generated Python code directly in your local FreeCAD Python process:

- **This is not a sandbox.** The `execute_code` namespace uses a builtin whitelist (`SANDBOX_BUILTINS`), but `__import__` is unrestricted — generated code can read/write files, make network requests, and run system commands. The whitelist only turns common typos into clear errors; it is **not a security boundary**.
- **Prompt injection is an inherent risk.** The model can be tricked by conversation content, reference images, or document context into generating malicious code.
- **Recommendations**: run only in environments where you trust the LLM service and input sources; do not run session files from unknown origins on machines holding sensitive data; rotate your key at the provider if you suspect leakage.
- **API key management**: keys live in the repo-root `.env` (excluded by `.gitignore` — never commit or screenshot it); restart FreeCAD after changing the key.

## Data Location

User data is stored under `CadAgent/` in the FreeCAD user data directory (override with the `CADAGENT_DATA_DIR` environment variable; legacy data in the install directory is migrated automatically on first run):

```
<FreeCAD user data dir>/CadAgent/
├── sessions/    # session history (JSON)
├── snapshots/   # undo snapshots (.FCStd)
├── assemblies/  # linked assemblies (.FCStd), keep the corresponding source files
├── uploads/     # reference images
└── log/         # runtime log (5MB auto-rotation, 3 backups)
```

## License

MIT License — see [LICENSE](LICENSE) for details.
