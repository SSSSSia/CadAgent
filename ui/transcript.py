"""Selectable native conversation with a disclosure per contiguous group of steps."""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QPainter, QPen, QTextCursor, QTextTable
from PySide6.QtWidgets import QTextBrowser

from ui.turn_progress import trail_html


@dataclass
class _Trail:
    table: QTextTable | None = None
    rows: list = field(default_factory=list)
    collapsed: bool = False
    touched: bool = False


class TranscriptBrowser(QTextBrowser):
    """Keep the transcript in one QTextDocument for search, selection and links."""

    colors = None

    def __init__(self):
        super().__init__()
        self.reset_steps()

    def resizeEvent(self, event):
        # The live status strip, tabs and expanding editor change the chat
        # height *after* a message has already scrolled to the end.
        bar = self.verticalScrollBar()
        following = bar.maximum() == bar.value()
        super().resizeEvent(event)
        if following:
            bar.setValue(bar.maximum())

    def clear(self):
        self.reset_steps()
        super().clear()

    def reset_steps(self):
        self._pressed_action = ""
        self.trails = []
        self._recent = 0
        self.end_steps()

    def next_request(self, *, compact):
        """Keep the latest turn expanded. Respect manual choices and reading position."""
        self.end_steps()
        bar = self.verticalScrollBar()
        if compact and bar.maximum() - bar.value() <= 50:
            for i in range(self._recent, len(self.trails)):
                trail = self.trails[i]
                if not trail.touched and not trail.collapsed and trail.table is not None:
                    trail.collapsed = True
                    self._render_steps(i)
            bar.setValue(bar.maximum())
        self._recent = len(self.trails)

    def end_steps(self):
        self._current = None

    def decorate(self, start, role):
        table = self.document().frameAt(start + 1)
        if isinstance(table, QTextTable):
            table.setProperty("cadRole", role)
            return table

    def append_steps(self, rows):
        doc = self.document()
        if (self._current is None or self._current.table is None
                or self._current.table.lastPosition() + 1 != doc.characterCount() - 1):
            # A steering message or a separate response must stay in order.
            self._current = _Trail()
            self.trails.append(self._current)
        self._current.rows.extend(rows)
        self._render_steps(len(self.trails)-1)

    def shows_last_step(self, text):
        if not self._current or self._current.collapsed or self._current.rows[-1][1] != text:
            return False
        table = self._current.table
        if table is None:
            return False
        cursor = table.cellAt(table.rows()-1, 2).firstCursorPosition()
        return self.viewport().rect().contains(self.cursorRect(cursor))

    def toggle_steps(self, index):
        if 0 <= index < len(self.trails):
            trail = self.trails[index]
            if trail.table is not None:
                trail.touched = True
                trail.collapsed = not trail.collapsed
                return self._render_steps(index)

    def _render_steps(self, index):
        trail = self.trails[index]
        doc = self.document()
        size = doc.characterCount()
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        # Include both Qt table boundary characters, never the following
        # message. Other groups keep their own table's live document positions.
        if trail.table is not None:
            start, end = trail.table.firstPosition()-1, trail.table.lastPosition()+1
            cur.setPosition(start)
            cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cur.removeSelectedText()
        else:
            start = end = size - 1
            cur.setPosition(start)
        cur.insertHtml(trail_html(trail.rows, self.colors, index, trail.collapsed))
        cur.endEditBlock()
        trail.table = self.decorate(start, "closed" if trail.collapsed else "steps")
        self.viewport().update()
        return end, doc.characterCount() - size

    @staticmethod
    def _action_rect(layout, table, column):
        cell = table.cellAt(0, column).firstCursorPosition().block()
        return layout.blockBoundingRect(cell).adjusted(-10, -5, 10, 5)

    def _action_at(self, pos):
        # Include the button's padding in the hit target. Only host-generated
        # action rows are eligible. Ordinary links and text use native handling.
        table = self.cursorForPosition(pos).currentTable()
        if table is None or table.property("cadRole") != "actions":
            return ""
        layout = self.document().documentLayout()
        point = pos + self._scroll_offset()
        for i in range(table.columns()):
            if self._action_rect(layout, table, i).contains(point):
                cur = table.cellAt(0, i).firstCursorPosition()
                cur.movePosition(QTextCursor.MoveOperation.NextCharacter)
                return cur.charFormat().anchorHref()
        return ""

    def _scroll_offset(self):
        return QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed_action = self._action_at(event.position().toPoint())
            if self._pressed_action:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self._action_at(event.position().toPoint()):
            self.viewport().setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed_action:
            key, self._pressed_action = self._pressed_action, ""
            if key == self._action_at(event.position().toPoint()):
                self.anchorClicked.emit(QUrl(key))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        # Qt's rich text subset ignores border-radius. Draw on the viewport
        # below the selectable text using the document's actual wrapped layout.
        if self.colors:
            painter = QPainter(self.viewport())
            try:
                painter.setRenderHint(QPainter.Antialiasing)
                offset = self._scroll_offset()
                painter.translate(-offset)
                self._paint_surfaces(painter, event.rect().translated(offset))
            finally:
                painter.end()
        super().paintEvent(event)

    def _paint_surfaces(self, painter, visible):
        c = self.colors
        doc = self.document()
        layout = doc.documentLayout()
        for table in doc.rootFrame().childFrames():
            role = table.property("cadRole")
            if not role:
                continue
            box = layout.frameBoundingRect(table)
            # QTextDocument returns the first content origin with the full
            # table size (including the first cell's padding).
            origin = table.cellAt(0, 0).format().toTableCellFormat()
            box.translate(-origin.leftPadding(), -origin.topPadding())
            if not box.intersects(visible):
                continue
            painter.setPen(Qt.NoPen)
            if role in ("user", "result"):
                if role == "user":
                    cell = table.cellAt(0, 1).firstCursorPosition().block()
                    box.setLeft(layout.blockBoundingRect(cell).left()-12)
                painter.setBrush(QColor(c.user_bubble_bg if role == "user" else c.preview_bg))
                painter.drawRoundedRect(box.adjusted(0, 3, 0, -3), 10, 10)
            elif role == "actions":
                for i in range(table.columns()):
                    rect = self._action_rect(layout, table, i)
                    painter.setBrush(QColor(c.user_bubble_bg if i == 0 else c.preview_bg))
                    painter.drawRoundedRect(rect, 7, 7)
            elif role in ("steps", "closed"):
                self._paint_steps(painter, layout, table, box, role == "closed")

    def _paint_steps(self, painter, layout, table, box, closed):
        c = self.colors
        x = box.left()+8
        first = table.cellAt(0, 0).firstCursorPosition().block()
        y = layout.blockBoundingRect(first).center().y()
        painter.setPen(QPen(QColor(c.status_idle), 1.6, Qt.SolidLine, Qt.RoundCap))
        arrow = ((-2, -4), (2, 0), (-2, 4)) if closed else ((-4, -2), (0, 2), (4, -2))
        painter.drawPolyline([QPointF(x+a, y+b) for a, b in arrow])
        if closed or table.rows() < 2:
            return
        points = []
        for row in range(1, table.rows()):
            cur = table.cellAt(row, 1).firstCursorPosition()
            block = layout.blockBoundingRect(cur.block())
            points.append((QPointF(x, block.center().y()), cur.charFormat().foreground().color()))
        painter.setPen(QPen(QColor(c.border), 1.4))
        painter.drawLine(points[0][0], points[-1][0])
        painter.setPen(QPen(QColor(c.chat_bg), 2.2))
        for point, ink in points:
            painter.setBrush(ink)
            painter.drawEllipse(point, 4, 4)
