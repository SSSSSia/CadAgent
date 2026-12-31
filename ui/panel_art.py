"""Small scalable drawings local to the CadAgent dock. No external resources."""
from __future__ import annotations


_PATHS = {
    "new": "M12 4v16M4 12h16",
    "params": "M3 7h4m5 0h9M3 17h10m5 0h3M7 5h5v4H7zM13 15h5v4h-5z",
    "measure": "M3 15 15 3l6 6L9 21zM7 11l2 2m1-5 3 3m0-6 2 2",
    "mark": "M12 22C10 19 4 13 4 10a8 8 0 1 1 16 0c0 3-6 9-8 12ZM15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z",
    "undo": "M9 4 3 10l6 6M4 10h10a7 7 0 0 1 7 7v2",
    "image": "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"
             "M3 17l5-5 3 3 5-5 5 5M10 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0Z",
    "latest": "M12 3v14m-6-6 6 6 6-6M5 21h14",
    "send": "M12 20V4M5 11l7-7 7 7",
    "stop": "M6 6h12v12H6z",
}


def _render(body, width, height):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer

    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
           f'fill="none" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
    pixmap = QPixmap(width * 2, height * 2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    try:
        QSvgRenderer(svg.encode("ascii")).render(painter)
    finally:
        painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def install_icons(panel, colors):
    """Use a dimensioned axonometric sketch only while the conversation is empty."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon

    c = colors
    try:
        panel.sketch.setPixmap(_render(f'''
            <g stroke="{c.agent_bubble_border}" stroke-width="1">
              <path d="M12 37 58 60 104 37 M12 44 58 67 104 44 M35 29 81 52 M35 52 81 29" opacity=".4"/>
              <path d="M24 18 33 13 M24 51 33 46 M27 17V49 M24 14l6 6 M24 46l6 6"/>
              <path d="M61 61 88 47 M66 56l5 5 M85 46l5 5"/>
            </g>
            <g stroke="{c.button_primary}" stroke-width="1.6">
              <path fill="{c.user_bubble_bg}" d="M36 16 60 4 84 16 60 28Z"/>
              <path fill="{c.chat_bg}" d="M36 16 60 28V55L36 43Z"/>
              <path fill="{c.user_bubble_bg}" d="M60 28 84 16V43L60 55Z"/>
              <path stroke-dasharray="3 4" stroke-width="1" d="M60 4V31L36 43 M60 31 84 43"/>
              <ellipse cx="60" cy="16" rx="10" ry="5" fill="{c.chat_bg}"/>
            </g>''', 116, 72))
        for name, button in (("new", panel.new_chat), ("params", panel.btn_params),
                             ("measure", panel.btn_measure), ("undo", panel.btn_undo),
                             ("mark", panel.btn_mark), ("image", panel.btn_attach),
                             ("latest", panel.latest), ("send", panel.btn_send), ("stop", panel.btn_stop)):
            color = c.button_text if name == "send" else c.status_error if name == "stop" else c.tool_text
            fill = color if name == "stop" else "none"
            glyph = f'<path stroke="{color}" fill="{fill}" stroke-width="1.8" d="{_PATHS[name]}"/>'
            button.setIcon(QIcon(_render(glyph, 24, 24)))
            button.setIconSize(QSize(17, 17))
    except ImportError:
        # FreeCAD packages without QtSvg keep the same labelled actions.
        panel.sketch.hide()
        panel.new_chat.setText("+")
