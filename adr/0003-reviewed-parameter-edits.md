# 0003 Reviewed parameter edits in FreeCAD

## Decision

Allow a person, a script or a general agent to propose numeric parameter changes. Keep the editable revision, user-approved checks, three-dimensional preview and final transaction under FreeCAD's control. This is a local file interface. A provider, a remote connection and an MCP server are unnecessary.

Use a general coding agent for a one-off script, a batch job or a new modeling algorithm. The workbench earns its place when a user must keep modifying an existing model, show the actual material difference and recover the prior revision. These checks are equally useful when a coding agent supplied the proposal.

## Hands-on comparison

In an empty document, enter the following text. The host can directly build this fully specified request.

> 创建长方体，最小角点(-38,-21,0)，XYZ尺寸76×42×18。从(-19,0,18)沿-Z钻直径8、深6的盲孔。从(19,0,18)沿-Z钻直径6、深8的盲孔。

Open **Parameters → Review edit**. Increase the depth of the first blind hole to 11 mm. Choose **Check against final construction…** and paste the intended final definition.

> 创建长方体，最小角点(-38,-21,0)，XYZ尺寸76×42×18。从(-19,0,18)沿-Z钻直径8、深11的盲孔。从(19,0,18)沿-Z钻直径6、深8的盲孔。

Choose **Preview 3D changes**. Only material under the first hole should be removed. The measured difference should be 80π mm³ and additions zero. Also change the other bore's radius as a negative control. The workbench should reject that preview. Restore the other radius, preview again, apply and use Undo.

For an independent check of the changed area, use this [version 1 specification](0002-independent-geometry-checks.md). The workbench takes the current body as the baseline. This example limits the direction and region of changes and verifies the requested bore. It does not constrain every detail inside the permitted box.

```json
{
  "version": 1,
  "requirements": [
    {"kind": "bore_group", "axis": "Z", "count": 1, "diameter": 8, "depth": 11,
     "through": false, "positions": [{"X": -19, "Y": 0}], "entry": {"side": "max", "value": 18}}
  ],
  "change": {"operation": "remove", "regions": [{"min": [-24, -5, 6], "max": [-14, 5, 13]}]}
}
```

The [kernel regression](../scripts/verify_reviewed_edit.py) uses the same geometry with an additional independent position driver. A second candidate moves the other hole from X=19 to X=21 mm. Both candidates have the same volume, surface area, target depth and external dimensions. The displaced hole adds 94.191349 mm³ of material elsewhere and removes the same amount from the opposite side. The scope check rejects it. The [workbench regression](../scripts/verify_review_ui.py) exercises the dialog, preview, undo and export using synthetic proposals.

## Data interchange

Export a fresh parameter list from the active revision. Give a copy to the generator if desired. The file contains the schema `cadagent.edit/1`, a `revision_sha256` tying the graph to this document and object, the current parameters with their dimensions and feature dependencies, and an empty `changes` object. The fields disclose design information. Share only what the recipient may see.

Modify only `changes`. For the local construction above the replacement field is `"changes": {"bore1_depth": 11}`. Use the actual keys from the exported list. Keep the original numeric types in the read-only fields. The importer accepts up to 128 changed, existing, finite numeric values and a 256 KiB file. It rejects duplicate keys, stale identifiers, changed metadata, additional fields and invalid feature inputs. The revision hash detects stale proposals. It does not authenticate a sender.

The user separately selects a final construction or a checks file. A proposal cannot include its own acceptance criteria. Importing it changes the dialog only. Even without independent conditions the user must preview and confirm an imported edit. In that case the report states only that the output matches the reviewed preview. A manual edit that has never entered review retains the normal parameter workflow.

## Guarantees and limits

- The preview carries the original and candidate BREP, parameter patch, graph revisions, document and output identity. Changing the input invalidates it. The host compares a fresh private build and the tentative live output with the reviewed geometry. It repeats the declared checks on the live output before commit. A missing undo snapshot, changed object set, different revision, failed measurement or unknown condition blocks the reviewed edit.
- `cadagent.review/1` records both revisions, the patch, FreeCAD version, target digest if present, signed material amounts, largest changed component bounds and the live measurement rows. The in-memory report belongs to the last reviewed revision in this session. Export it before undo or switching sessions. Report digests identify inputs and do not prove authorship.
- The check concerns the selected CadAgent feature output. It cannot establish downstream assembly compatibility, engineering suitability or preservation of unrelated documents. A preview overlay is a visualization. Acceptance uses the actual solid. Static imports and general Python replay have no equivalent revision-bound parameter handoff.
