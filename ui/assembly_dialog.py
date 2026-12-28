"""Local editor for saved solids, world placements and rigid planar mates."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets as W

from core.assembly_plan import ANGLES, TRANSLATION, compile_assembly
from ui.strings import t


def _sources():
    import FreeCAD as app

    for doc in app.listDocuments().values():
        if not doc.FileName or doc.Partial:
            continue
        internal = {o.Name for body in doc.Objects if body.TypeId == "PartDesign::Body" for o in body.Group}
        for obj in doc.Objects:
            if obj.Name in internal or obj.TypeId == "App::Link" or not obj.isDerivedFrom("Part::Feature"):
                continue
            try:
                if not obj.Shape.isNull() and obj.Shape.Solids:
                    yield f"{doc.Label} / {obj.Label}  ({doc.Name}.{obj.Name})", (doc.Name, obj.Name)
            except (RuntimeError, ReferenceError):
                continue


def _numbers(labels):
    row = W.QHBoxLayout()
    fields = []
    for key in labels:
        if key:
            row.addWidget(W.QLabel(key))
        box = W.QDoubleSpinBox()
        box.setDecimals(6)
        box.setRange(-1e8, 1e8)
        box.setKeyboardTracking(False)
        row.addWidget(box, 1)
        fields.append(box)
    return row, fields


def _anchor():
    field = W.QComboBox()
    field.addItem(t("assembly_origin"), "")
    for direction in ("X", "-X", "Y", "-Y", "Z", "-Z"):
        field.addItem(t("assembly_face", axis=direction), direction)
    return field


class AssemblyDialog(W.QDialog):
    """Do not create or save any document while editing or cancelling a layout."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("make_assembly"))
        self.resize(760, 470)
        self.plan = None
        self._items = []
        self._current = -1
        self._serial = 0
        self._sources = list(_sources())
        self._identities = self._current_sources()

        layout = W.QVBoxLayout(self)
        hint = W.QLabel(t("assembly_hint") if self._sources else t("assembly_missing"))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        top = W.QFormLayout()
        self.name = W.QLineEdit("Assembly")
        top.addRow(t("assembly_name"), self.name)
        layout.addLayout(top)
        body = W.QHBoxLayout()
        layout.addLayout(body, 1)
        left = W.QVBoxLayout()
        body.addLayout(left)
        self.listing = W.QListWidget()
        self.listing.setMaximumWidth(155)
        left.addWidget(self.listing)
        manage = W.QHBoxLayout()
        self.plus, self.minus = W.QPushButton(t("assembly_add")), W.QPushButton(t("assembly_remove"))
        for button in (self.plus, self.minus):
            manage.addWidget(button)
        left.addLayout(manage)
        self.editor = W.QWidget()
        form = W.QFormLayout(self.editor)
        form.setContentsMargins(5, 0, 0, 0)
        form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
        body.addWidget(self.editor, 1)
        self.source = W.QComboBox()
        for title, _ in self._sources:
            self.source.addItem(title)
        form.addRow(t("assembly_source"), self.source)
        self.parent_choice = W.QComboBox()
        form.addRow(t("assembly_parent"), self.parent_choice)
        self.here, self.there = _anchor(), _anchor()
        form.addRow(t("assembly_from"), self.here)
        form.addRow(t("assembly_at"), self.there)
        self.align = W.QComboBox()
        for key in ("", "opposed", "parallel"):
            self.align.addItem(t("assembly_" + (key or "manual")), key)
        form.addRow(t("assembly_rotation"), self.align)
        row, self.xyz = _numbers("XYZ")
        form.addRow(t("assembly_position"), row)
        row, self.ypr = _numbers(("Z", "Y", "X"))
        form.addRow(t("assembly_angles"), row)
        row, (self.twist,) = _numbers(("",))
        form.addRow(t("assembly_twist"), row)
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(QtCore.Qt.PlainText)
        layout.addWidget(self.status)
        self.buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        layout.addWidget(self.buttons)
        ok = self.buttons.button(W.QDialogButtonBox.Ok)
        ok.setText(t("assembly_create"))
        self.buttons.button(W.QDialogButtonBox.Cancel).setText(t("cancel"))
        ok.setEnabled(bool(self._sources))
        self.plus.setEnabled(bool(self._sources))
        self.minus.setEnabled(False)
        self.editor.setEnabled(bool(self._sources))
        self.listing.currentRowChanged.connect(self._select)
        self.parent_choice.currentIndexChanged.connect(self._enable)
        self.align.currentIndexChanged.connect(self._enable)
        self.plus.clicked.connect(self._add)
        self.minus.clicked.connect(self._remove)
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        if self._sources:
            self._add()

    def _current_sources(self):
        import FreeCAD as app

        docs = app.listDocuments()
        return {(doc, obj): (docs[doc].Uid, docs[doc].getObject(obj).ID)
                for _, (doc, obj) in self._sources if doc in docs and docs[doc].getObject(obj)}

    def _enable(self):
        mate = bool(self.parent_choice.currentData())
        directed = mate and bool(self.align.currentData())
        for choice in (self.here, self.there, self.align):
            choice.setEnabled(mate)
        for angle in self.ypr:
            angle.setEnabled(not directed)
        self.twist.setEnabled(directed)

    def _store(self):
        if self._current < 0:
            return
        row = self._items[self._current]
        row.update(source=self.source.currentIndex(), parent=self.parent_choice.currentData(),
                   here=self.here.currentIndex(), there=self.there.currentIndex(), align=self.align.currentIndex(),
                   values=[box.value() for box in [*self.xyz, *self.ypr, self.twist]])

    def _select(self, index):
        self._store()
        self._current = index
        if index < 0:
            return
        data = self._items[index]
        self.source.setCurrentIndex(data["source"])
        self.parent_choice.clear()
        self.parent_choice.addItem(t("assembly_world"), "")
        for row in self._items[:index]:
            self.parent_choice.addItem(row["id"], row["id"])
        self.parent_choice.setCurrentIndex(max(0, self.parent_choice.findData(data["parent"])))
        self.here.setCurrentIndex(data["here"])
        self.there.setCurrentIndex(data["there"])
        self.align.setCurrentIndex(data["align"])
        for box, value in zip([*self.xyz, *self.ypr, self.twist], data["values"]):
            box.setValue(value)
        self._enable()

    def _add(self):
        self._serial += 1
        name = f"Part{self._serial}"
        self._items.append(dict(id=name, source=len(self._items) % len(self._sources), parent="",
                                here=0, there=0, align=0, values=[0.0]*7))
        self.listing.addItem(name)
        self.listing.setCurrentRow(len(self._items)-1)
        self.minus.setEnabled(len(self._items) > 1)

    def _remove(self):
        index = self._current
        if len(self._items) <= 1 or index < 0:
            return
        if any(item["parent"] == self._items[index]["id"] for item in self._items):
            self.status.setText(t("assembly_in_use"))
            return
        self._current = -1
        self._items.pop(index)
        self.listing.blockSignals(True)
        self.listing.takeItem(index)
        self.listing.setCurrentRow(min(index, len(self._items)-1))
        self.listing.blockSignals(False)
        self._select(self.listing.currentRow())
        self.minus.setEnabled(len(self._items) > 1)
        self.status.clear()

    def _submit(self):
        from agent.assembly_constraints import preview_assembly

        self._store()
        links = []
        for row in self._items:
            doc, obj = self._sources[row["source"]][1]
            values = row["values"]
            spec = dict(id=row["id"], document=doc, object=obj, **dict(zip(TRANSLATION, values[:3])))
            if row["parent"]:
                mate = {"to": row["parent"]}
                for field, widget, index in (("from", self.here, row["here"]), ("at", self.there, row["there"])):
                    axis = widget.itemData(index)
                    mate[field] = dict(kind="plane", direction=axis) if axis else [0, 0, 0]
                if row["align"]:
                    if not row["here"] or not row["there"]:
                        self.status.setText(t("assembly_need_faces"))
                        return
                    mate.update(align=self.align.itemData(row["align"]), twist=values[-1])
                spec["mate"] = mate
            if "align" not in spec.get("mate", {}):
                spec.update(dict(zip(ANGLES, values[3:6])))
            links.append(spec)
        try:
            if self._identities != self._current_sources():
                raise ValueError(t("local_target_changed"))
            plan = compile_assembly({"name": self.name.text().strip(), "links": links})
            preview_assembly(plan)
        except (ValueError, RuntimeError, ReferenceError, TypeError) as exc:
            self.status.setText(t("local_failed", detail=str(exc)))
            return
        self.plan = plan
        self.accept()
