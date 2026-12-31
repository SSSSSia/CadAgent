"""Interactive view of the active document's saved feature dependencies."""
from __future__ import annotations

from html import escape

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W

from ui.process_graph import descendants, features, graph_key
from ui.run_journal import _STATUS
from ui.strings import current_lang, t
from ui.theme import get_theme_colors


def _tr(zh, en):
    return zh if current_lang() == "zh" else en


def _label(op):
    labels = dict(box="长方体", cylinder="圆柱体", extrude="拉伸", revolve="旋转", arc_sweep="圆弧扫掠",
                  add_arch="跨接圆杆",
                  linear_pattern="线性阵列", polar_pattern="环形阵列", translate="平移", rotate="绕轴旋转", attach="附着",
                  cut="差集", union="并集", intersect="交集", input="输入", reference="参照",
                  left="左输入", right="右输入", dimension="尺寸引用")
    return _tr(labels.get(op, op), op.replace("_", " ").title())


def _selector_text(spec):
    kind = spec["kind"]
    if kind == "bounds":
        labels = {"min": _tr("最小", "min"), "center": _tr("居中", "center"), "max": _tr("最大", "max")}
        return "  ".join(f"{axis} {labels[k]}" for axis, k in zip("XYZ", spec["at"]))
    titles = {"plane": _tr("平面", "Plane"), "line": _tr("直边", "Line"),
              "cylinder": _tr("圆柱面", "Cylinder"), "circle": _tr("圆边", "Circle")}
    parts = [titles[kind]]
    if "direction" in spec:
        parts.append((_tr("法向 ", "normal ") if kind == "plane" else _tr("轴向 ", "axis ")) + spec["direction"])
    if "radius" in spec:
        parts.append(f'R {spec["radius"]:.7g} mm')
    if "position" in spec:
        pt = ", ".join(f"{x:.7g}" for x in spec["position"])
        parts.append(f'({pt}) ± {spec["distance"]:.7g} mm')
    if "adjacent" in spec:
        parts.append(_tr("相邻 ", "next to ") + _selector_text(spec["adjacent"]))
    return "  ".join(parts)


class _Node(W.QGraphicsRectItem):
    def __init__(self, dialog, feature, number, width):
        super().__init__(0, 0, width, 64)
        self.dialog, self.name = dialog, feature.name
        self.setCursor(C.Qt.PointingHandCursor)
        self.setToolTip(escape(feature.name))
        self.top = W.QGraphicsSimpleTextItem(self)
        self.title = W.QGraphicsSimpleTextItem(self)
        self.top.setPos(12, 7)
        self.title.setPos(12, 31)
        header = f"{number:02d}    " + _label(feature.operation)
        self.top.setText(G.QFontMetrics(self.top.font()).elidedText(header, C.Qt.ElideRight, width-20))
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.title.setText(G.QFontMetrics(font).elidedText(feature.name, C.Qt.ElideRight, width-20))

    def mousePressEvent(self, event):
        if event.button() == C.Qt.LeftButton:
            self.dialog.select(self.name, focus=False)
        event.accept()


class ProcessDialog(W.QDialog):
    def __init__(self, parent, state, journal):
        super().__init__(parent)
        self.setWindowTitle(t("process_map"))
        self.resize(900, 588)
        self.colors = c = get_theme_colors()
        self.setStyleSheet(
            f"QDialog {{background:{c.chat_bg}; color:{c.text};}}"
            f"QLabel {{color:{c.text};}}"
            f"QTextBrowser {{background:{c.chat_bg}; color:{c.text}; padding:5px;}}"
            f"QComboBox, QPushButton, QTabBar::tab {{background:{c.combo_bg}; color:{c.text};"
            f"border:1px solid {c.border}; border-radius:4px; padding:4px 8px;}}"
            f"QComboBox QAbstractItemView {{background:{c.chat_bg}; color:{c.text};}}"
            f"QTabWidget::pane {{border:1px solid {c.border};}}"
            f"QTabBar::tab:selected, QPushButton:hover {{color:{c.button_primary};"
            f"border-color:{c.button_primary};}}")
        self.features = features(state["plan"], selector_text=_selector_text) if state else {}
        self.params = state["plan"].get("params", {}) if state else {}
        self.focus_name = ""
        self.nodes, self.paths = {}, []
        self.attempts = [e for e in journal.entries if "feature_node" in e]
        self.link_attempts = bool(state and graph_key(state) == journal.graph_key)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        head = W.QHBoxLayout()
        title = W.QLabel(t("process_map") + f"   ·   {len(self.features)}")
        title.setStyleSheet("font-weight:600;font-size:17px")
        head.addWidget(title)
        head.addStretch()
        self.choose = W.QComboBox()
        self.choose.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choose.setMinimumContentsLength(16)
        self.choose.setAccessibleName(_tr("选择特征", "Select feature"))
        for name in self.features:
            self.choose.addItem(name)
        self.choose.currentTextChanged.connect(self.select)
        head.addWidget(self.choose)
        self.scene = W.QGraphicsScene(self)
        self.view = W.QGraphicsView(self.scene)
        self.view.setRenderHint(G.QPainter.Antialiasing)
        self.view.setDragMode(W.QGraphicsView.ScrollHandDrag)
        self.view.setBackgroundBrush(G.QColor(self.colors.preview_bg))
        self.view.setFrameShape(W.QFrame.NoFrame)
        self.view.setMinimumHeight(145)
        for text, callback in ((_tr("适合窗口", "Fit"), self.fit), ("−", lambda: self.zoom(.8)),
                               ("+", lambda: self.zoom(1.25))):
            button = W.QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            button.setEnabled(bool(self.features))
            if len(text) == 1:
                button.setFixedWidth(36)
            head.addWidget(button)
        layout.addLayout(head)
        caption = W.QLabel()
        caption.setTextFormat(C.Qt.PlainText)
        caption.setWordWrap(True)
        caption.setStyleSheet(f"color:{self.colors.status_idle}")
        caption.setText(_tr("箭头指向下游，虚线表示尺寸引用。图中数值为设计输入。",
                            "Arrows point downstream. Dashed lines show dimension links. Values are design inputs.")
                        if state else _tr("当前对象没有可读取的结构化图，无法从脚本或外部实体推断依赖。",
                                          "No saved graph for the active object. Dependencies cannot be inferred from scripts or imported solids."))
        layout.addWidget(caption)
        self.choose.setEnabled(bool(self.features))
        self.detail = W.QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(self._jump)
        self.detail.setFrameShape(W.QFrame.NoFrame)
        self.attempt_view = W.QTextBrowser()
        self.attempt_view.setOpenLinks(False)
        self.attempt_view.anchorClicked.connect(self._jump)
        self.attempt_view.setFrameShape(W.QFrame.NoFrame)
        self.tabs = W.QTabWidget()
        self.tabs.addTab(self.detail, _tr("特征与驱动", "Feature and inputs"))
        self.tabs.addTab(self.attempt_view, _tr("本轮特征提交", "Feature attempts") + f"  {len(self.attempts)}")
        split = W.QSplitter(C.Qt.Vertical)
        split.addWidget(self.view)
        split.addWidget(self.tabs)
        split.setSizes([270, 230] if any(f.links for f in self.features.values()) else [320, 180])
        split.setChildrenCollapsible(False)
        layout.addWidget(split, 1)
        self._attempt_history()
        if self.features:
            self._draw()
            self.select(state["plan"]["output"])
            C.QTimer.singleShot(0, self, self.fit)
        else:
            self.view.hide()
            self.tabs.setCurrentIndex(1)
            self.tabs.setTabEnabled(0, False)

    def _jump(self, url):
        if url.scheme() == "node" and url.path() in self.features:
            self.select(url.path())
            self.tabs.setCurrentIndex(0)

    def _link(self, name):
        return f'<a style="color:{self.colors.button_primary}" href="node:{escape(name)}">{escape(name)}</a>'

    def _attempt_history(self):
        html = []
        for e in self.attempts:
            name = e["feature_node"]
            failed = e["status"] == "failed"
            color = self.colors.status_error if failed else self.colors.status_idle
            row = f'<b style="color:{color}">#{e["id"]}　{escape(t(_STATUS[e["status"]]))}</b>'
            if failed and name in self.features and self.link_attempts:
                row += "　" + _tr("查看当前同名特征", "Current feature of the same name") + "　" + self._link(name)
            html.append("<p>" + row + "　" + escape(e["detail"]) + "<br>" + escape(e["advice"]) + "</p>")
        empty = _tr("本轮没有可追溯的特征提交。历史工具摘要可在执行记录中查看。",
                    "No live feature attempts. See Activity for historical tool summaries.")
        self.attempt_view.setHtml("".join(html) or empty)

    def _draw(self):
        depth = {}
        for f in self.features.values():
            depth[f.layer] = max(depth.get(f.layer, 0), f.lane + 1)
        # Reduce empty horizontal space before shrinking the text on deeper graphs.
        width, gap = (116, 36) if len(depth) >= 5 else (172, 82)
        for n, f in enumerate(self.features.values(), 1):
            block = self.nodes[f.name] = _Node(self, f, n, width)
            block.setPos((width+gap) * f.layer, 94 * (f.lane - (depth[f.layer] - 1) / 2))
            self.scene.addItem(block)
        for target, f in self.features.items():
            end = self.nodes[target].pos()
            for i, (role, source) in enumerate(f.parents):
                start = self.nodes[source].pos()
                x, y = start.x()+width, start.y()+32
                u, v = end.x(), end.y() + 8 + 48*(i+1)/(len(f.parents)+1)
                path = G.QPainterPath(C.QPointF(x, y))
                if f.layer == self.features[source].layer + 1:
                    path.cubicTo(x+gap/2, y, u-gap/2, v, u, v)
                else:
                    top = -max(depth.values())*47 - 16 - 8*i
                    turn = gap / 3
                    path.lineTo(x+turn, y)
                    path.lineTo(x+turn, top)
                    path.lineTo(u-turn, top)
                    path.lineTo(u-turn, v)
                    path.lineTo(u, v)
                path.moveTo(u-8, v-5)
                path.lineTo(u, v)
                path.lineTo(u-8, v+5)
                edge = self.scene.addPath(path)
                edge.setData(0, role)
                edge.setZValue(-1)
                self.paths.append((source, target, edge))
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-20, -20, 20, 20))

    def fit(self):
        self.view.resetTransform()
        if self.features:
            self.view.fitInView(self.scene.sceneRect(), C.Qt.KeepAspectRatio)
            if self.view.transform().m11() > 1.25:
                self.view.resetTransform()
                self.view.scale(1.25, 1.25)

    def zoom(self, factor):
        scale = self.view.transform().m11()
        factor = min(3, max(.05, scale * factor)) / scale
        self.view.scale(factor, factor)

    def select(self, name, focus=True):
        if name not in self.features:
            return
        self.focus_name = name
        with C.QSignalBlocker(self.choose):
            self.choose.setCurrentText(name)
        c = self.colors
        f = self.features[name]
        adjacent = {p for _, p in f.parents}.union(f.children)
        for key, item in self.nodes.items():
            active = key == name
            item.setPen(G.QPen(G.QColor(c.button_primary if key in adjacent or active else c.border), 1.5))
            item.setBrush(G.QColor(c.button_primary if active else c.chat_bg))
            item.top.setBrush(G.QColor(c.button_text if active else c.status_idle))
            item.title.setBrush(G.QColor(c.button_text if active else c.agent_bubble_text))
        for start, end, edge in self.paths:
            pen = G.QPen(G.QColor(c.button_primary if name in (start, end) else c.status_idle), 1.75)
            if edge.data(0) == "dimension":
                pen.setStyle(C.Qt.DashLine)
            edge.setPen(pen)
        if focus:
            self.view.ensureVisible(self.nodes[name])
        parents = "　".join(_label(role) + " " + self._link(p) for role, p in f.parents)
        downstream = descendants(self.features, name)
        children = "　".join(self._link(p) for p in downstream)
        drivers = "　".join(f"{escape(k)} = {self.params[k]:.9g}" for k in f.drivers)
        names = {"source": _tr("源参照", "Source"), "reference": _tr("目标参照", "Target"),
                 "gap": _tr("间距", "Gap"), "offset": _tr("世界偏移", "World offset")}

        def display(k, v):
            if k == "keep_clear":
                return _tr("保留切除空间", "Protect removed volume")
            if k == "align":
                return _tr("平面配合", "Plane mate") if v == "mate" else _tr("共轴", "Coaxial")
            key = names.get(k, k) if f.operation == "attach" else k
            return key + " " + v + (" mm" if k in ("gap", "offset") else "")

        values = ("<br>" if f.operation == "attach" else "　").join(escape(display(k, v)) for k, v in f.values)
        links = "<br>".join(escape(link) for link in f.links)
        html = [f"<p><b>{escape(name)}　·　{_label(f.operation)}</b></p>"]
        for label, text in ((_tr("依赖", "Depends on"), parents),
                            (_tr("下游影响", "Downstream"), children),
                            (_tr("直接驱动", "Direct drivers"), drivers),
                            (_tr("联动公式", "Linked inputs"), links),
                            (_tr("解析值", "Resolved inputs"), values)):
            if text:
                html.append(f'<p style="margin:4px 0"><span style="color:{c.status_idle}">{label}　</span>{text}</p>')
        if not f.children:
            html.append(f'<b style="color:{c.button_primary}">' + _tr("最终输出", "Output") + '</b>')
        self.detail.setHtml("".join(html))
