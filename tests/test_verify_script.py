"""Guard for the regression gate's data isolation (S11-R0).

The verify script's Part B/D exercise SnapshotManager and Part D calls
cleanup_all_snapshots(), which empties the whole snapshots directory at the
data root. ``CADAGENT_DATA_DIR`` must therefore point at the script's own
workdir BEFORE any part runs, otherwise running the gate on a developer
machine would wipe the user's real undo snapshots.

The script cannot be imported into a FreeCAD-less environment's runtime
parts, but its module body is stdlib-only, so ``main()`` is inspectable
without FreeCAD.
"""

import importlib.util
import inspect
import pathlib

_SCRIPT = (
    pathlib.Path(__file__).resolve().parent.parent
    / "scripts"
    / "verify_freecad_behavior.py"
)


def _load_script():
    spec = importlib.util.spec_from_file_location("verify_freecad_behavior", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_main_isolates_data_dir_before_any_part():
    mod = _load_script()
    src = inspect.getsource(mod.main)
    env_pos = src.index("CADAGENT_DATA_DIR")
    first_part = min(src.index(f"part_{p}(workdir)") for p in "abcde")
    assert env_pos < first_part


def test_parts_do_not_set_the_data_dir_themselves():
    """Isolation belongs to main() alone; a part resetting the env var would
    silently move later parts onto the real user data root."""
    mod = _load_script()
    for part in ("part_a", "part_b", "part_c", "part_d"):
        assert "CADAGENT_DATA_DIR" not in inspect.getsource(getattr(mod, part))
