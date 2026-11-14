"""Assembly planning without FreeCAD."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from tests.helpers import install_sys_modules, restore_sys_modules

from agent.assembly import assemble_links, assemble_with, normalize_link, require_saved_source


def test_unsaved_source_is_rejected():
    class Doc:
        Name = "Shaft"
        FileName = ""

    class Obj:
        Document = Doc()

    try:
        require_saved_source(Obj())
        assert False, "an unsaved document cannot be linked"
    except ValueError as exc:
        assert "not saved" in str(exc)


def test_normalize_link_defaults_and_names():
    link = normalize_link({"document": "Shaft", "label": "Body", "z": "12"})
    assert link["document"] == "Shaft"
    assert link["object"] == "Body"
    assert link["z"] == 12.0
    assert link["yaw"] == 0.0


def test_normalize_link_rejects_a_bad_angle():
    try:
        normalize_link({"document": "A", "object": "B", "yaw": "north"})
        assert False, "yaw must be numeric"
    except ValueError as exc:
        assert "yaw" in str(exc)


def test_assemble_with_places_links_and_reports_missing_parts():
    placed = []

    def lookup(document, obj):
        if document == "Missing":
            return None
        return {"document": document, "object": obj}

    def open_assembly(name):
        return {"name": name}

    def add_link(document, link_name, source, pose):
        placed.append((document["name"], link_name, source, pose))

    asm, names = assemble_with(
        "Gearbox",
        [
            {"document": "Shaft", "object": "Axle", "z": 10, "yaw": 90},
            {"document": "Housing", "object": "Case 1", "x": 3},
        ],
        lookup, open_assembly, add_link,
    )
    assert asm == "Gearbox"
    assert names == ["Link_Axle_1", "Link_Case_1_2"]
    assert placed[0][3] == (0.0, 0.0, 10.0, 90.0, 0.0, 0.0)
    try:
        assemble_with(
            "Gearbox",
            [{"document": "Missing", "object": "Nope"}],
            lookup, open_assembly, add_link,
        )
        assert False, "a missing source must fail"
    except ValueError as exc:
        assert "Missing" in str(exc)


class TestAssembleLinksExecution:
    """assemble_links against a mocked FreeCAD (S11-R5): the execution layer
    previously only had the real-machine E1 happy path."""

    def test_rejects_name_collision_with_user_document(self):
        user_doc = MagicMock()
        obj = MagicMock()
        obj.TypeId = "Part::Feature"
        user_doc.Objects = [obj]

        fake = MagicMock()

        def get_doc(name):
            if name == "Model":
                return user_doc
            raise RuntimeError("No document named " + name)

        fake.getDocument = get_doc
        fake.newDocument = lambda n: MagicMock(Name=n, Objects=[])
        saved = install_sys_modules({"FreeCAD": fake})
        try:
            with pytest.raises(ValueError, match="non-link"):
                assemble_links(
                    "Model", [{"document": "Src", "object": "Body"}],
                )
        finally:
            restore_sys_modules(saved)

    def test_reuses_link_only_document(self):
        link_doc = MagicMock()
        existing = MagicMock()
        existing.TypeId = "App::Link"
        link_doc.Objects = [existing]

        source = MagicMock()
        source_doc = MagicMock()
        source_doc.FileName = "C:/model/Src.FCStd"
        source.Document = source_doc
        source_doc.getObject = lambda name: source if name == "Body" else None

        fake = MagicMock()

        def get_doc(name):
            if name == "Asm":
                return link_doc
            if name == "Src":
                return source_doc
            raise RuntimeError("No document named " + name)

        fake.getDocument = get_doc
        fake.Placement = MagicMock()
        fake.Vector = MagicMock()
        fake.Rotation = MagicMock()
        saved = install_sys_modules({"FreeCAD": fake})
        try:
            document = assemble_links(
                "Asm", [{"document": "Src", "object": "Body"}],
            )
            assert document is link_doc  # reused, not re-created
        finally:
            restore_sys_modules(saved)
