"""Unit coverage of the panel's independent activity counters and stale readings."""
from types import SimpleNamespace as Obj

import pytest

from ui.evidence_watch import EvidenceWatch, marked_request
from ui.local_reading import reading_summary
from ui.run_journal import Journal
from ui.strings import t
from ui.theme import _LIGHT_COLORS


@pytest.fixture
def app():
    pose = Obj(Base=(0, 1, 2), Rotation=Obj(Q=(1, 0, 0, 0)))
    shape = Obj(isNull=lambda: False, hashCode=lambda: 4672, Orientation="Forward")
    obj = Obj(Name="Body", ID=8, State=[], Shape=shape, getGlobalPlacement=lambda: pose)
    doc = Obj(Name="Design", Uid="A", getObject=lambda _: obj)
    obj.Document = doc
    return Obj(ActiveDocument=doc, obj=obj, pose=pose)


@pytest.mark.parametrize("change", [
    "doc", "uid", "replaced", "moved_parent", "hash", "orientation", "Touched", "Invalid", "missing",
    "null", "removed", "edit_reverted", "activated",
])
def test_latch_invalidation_even_if_reverted(app, change):
    w = EvidenceWatch()
    w.bind(app, "Design.Body", "A:8")
    assert w.pin and not w.stale(app)
    doc = app.ActiveDocument
    if change == "doc":
        app.ActiveDocument = None
    elif change == "uid":
        doc.Uid = "B"
    elif change == "replaced":
        app.obj.ID += 1
    elif change == "moved_parent":
        app.pose.Base = (1, 1, 2)
    elif change == "hash":
        app.obj.Shape.hashCode = lambda: 4673
    elif change == "orientation":
        app.obj.Shape.Orientation = "Reversed"
    elif change == "missing":
        doc.getObject = lambda _: None
    elif change == "null":
        app.obj.Shape.isNull = lambda: True
    elif change == "removed":
        w.slotDeletedObject(app.obj)
    elif change == "edit_reverted":
        w.slotChangedObject(app.obj, "Width")
    elif change == "activated":
        w.slotActivateDocument(Obj(Name="Other"))
    else:
        app.obj.State = [change]
    assert w.stale(app)
    app.ActiveDocument = doc
    doc.Uid, app.obj.ID = "A", 8
    app.obj.State.clear()
    app.pose.Base = (0, 1, 2)
    assert w.stale(app)
    w.reset()
    assert not w.stale(app)


def test_visibility_labels_other_document_do_not_invalidate_or_grant_verification(app):
    w = EvidenceWatch()
    w.bind(app, "Design.Body")
    for prop in ("Label", "Label2", "Visibility"):
        w.slotChangedObject(app.obj, prop)
    w.slotChangedObject(Obj(Document=Obj(Name="Other")), "Shape")
    assert not w.stale(app)
    w.bind(app, "Design.Body", "A:42")
    assert w.stale(app)
    w.bind(app, "Missing.Body")
    assert w.stale(app)


def test_html_marks_exact_uncovered_unicode_segments_only():
    text = "<img>加长\n改色"
    spans = [dict(start=5, end=6), dict(start=5, end=7), dict(start=0, end=80),
             dict(start=-1, end=2), dict(start=True, end=4), dict(start=8, end=10)]
    html, marked = marked_request(text, {"coverage": {"uncovered": spans}, "gaps": {"uncovered": spans}}, "red")
    assert marked and "<img>" not in html and "&lt;img&gt;" in html
    assert "<u>改色</u>" in html and html.count("加") == html.count("长") == 1
    assert "<br>" in html
    assert marked_request(text, {}, "red")[1] is False


@pytest.mark.parametrize("language", ["zh", "en"])
def test_measure_button_translations_resolve_to_a_local_read(monkeypatch, language):
    from agent.local_actions import local_action

    monkeypatch.setenv("CADAGENT_LANG", language)
    request = local_action(t("panel_meas_cmd"))
    assert request.tool == "verify_geometry" and request.args == {}


LAYERS = dict(system=300, tools=110, history=20, current=45)


@pytest.mark.parametrize("language", ["zh", "en"])
def test_timing_distinguishes_tool_invocations_extraction_and_missing_reports(monkeypatch, language):
    monkeypatch.setenv("CADAGENT_LANG", language)
    ticks = iter([0., 1., 2., 3., 4., 5., 9.])
    monkeypatch.setattr("ui.run_journal.time", Obj(monotonic=lambda: next(ticks)))
    journal = Journal("agent", 7)
    journal.begin_request(True, LAYERS)
    journal.finish_request("ok", {"prompt_tokens": 43, "completion_tokens": 10})
    journal.finish_request("ok", {"total_tokens": 5000})
    journal.begin_request(False, LAYERS)
    journal.finish_request("failed", {"total_tokens": 65, "prompt_tokens": True})
    journal.tool(dict(label="Edit", status="failed", advice="<unsafe>", detail="&"), .75)
    journal.begin_request(False, LAYERS)
    journal.finish_request("cancel")
    assert journal.usage == {"prompt_tokens": (1, 43), "completion_tokens": (1, 10), "total_tokens": (2, 118)}
    assert journal.requests == 3 and journal.extractions == 1 and journal.tools == 1
    assert journal.request_seconds == 6 and journal.tool_seconds == .75
    journal.show_usage = True
    html = journal.html(_LIGHT_COLORS)
    assert "3/7" in html and "2/3" in html and "1/3" in html and "118" in html
    assert t("panel_transport") in html
    assert "&lt;unsafe&gt;" in html and "<unsafe>" not in html
    journal.toggle(3)
    assert "&lt;unsafe&gt;" not in journal.html(_LIGHT_COLORS)


@pytest.mark.parametrize("bad", [None, {}, {"total_tokens": 0}, {"total_tokens": -3},
                                 {"completion_tokens": "12"}, {"prompt_tokens": 10**12}])
def test_pending_interrupted_and_invalid_usage_never_imply_zero(bad):
    journal = Journal("agent", 6)
    journal.begin_request(False, LAYERS)
    journal.begin_request(False, LAYERS)
    journal.finish_request("failed", bad)
    assert journal.entries[0]["status"] == "unknown"
    assert journal.usage == {}
    journal.show_usage = True
    html = journal.html(_LIGHT_COLORS)
    assert "0/2" in html and "—" in html


def test_replay_bounded_does_not_estimate_calls_or_tokens():
    journal = Journal("history")
    for _ in range(300):
        journal.tool(dict(label="Test", detail="No status", advice="", status="unknown"))
    assert len(journal.entries) == len(journal.expanded) == 200
    journal.toggle(1)
    assert 1 not in journal.expanded
    assert journal.requests == 0 and journal.tools == 300
    assert t("panel_totals") not in journal.html(_LIGHT_COLORS)


@pytest.mark.parametrize("key,value,expected", [
    ("volume", 799.5, "799.5"), ("size", (10., 10., 8.), "10 × 10 × 8"),
    ("center", (-5, 6, 2.), "(-5, 6, 2)"), ("solid_count", 2, "2"),
])
def test_reading_values_come_from_geometry_not_generated_prose(key, value, expected):
    shape = Obj(Volume=800., Solids=[1], optimalBoundingBox=lambda *_: Obj(
        XMin=-5., XMax=5., YMin=-2., YMax=8., ZMin=-1., ZMax=7.))
    text = reading_summary(shape, {key: value}, mismatch=True)
    assert expected in text
    assert t("read_matches") not in text
    assert t("read_matches") in reading_summary(shape, {key: value})
    assert "800 mm³" in reading_summary(shape, {})
