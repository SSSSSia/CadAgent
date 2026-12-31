"""Native Qt dock. The composer stays put while the evidence page changes."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets as W

from ui.strings import t


class _ElidedLabel(W.QLabel):
    """Let long document names and status messages shrink without widening the dock."""

    def __init__(self):
        super().__init__()
        self.setTextFormat(QtCore.Qt.PlainText)
        self.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter
        painter = QPainter(self)
        rect = self.contentsRect()
        painter.setPen(self.palette().color(self.foregroundRole()))
        text = self.fontMetrics().elidedText(self.text(), QtCore.Qt.ElideRight, rect.width())
        painter.drawText(rect, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, text)
        painter.end()


class _ElidedCombo(W.QComboBox):
    """Keep the full item in the popup and fit the closed label to the dock."""

    def paintEvent(self, event):
        option = W.QStyleOptionComboBox()
        self.initStyleOption(option)
        style = W.QStyle
        rect = self.style().subControlRect(style.CC_ComboBox, option, style.SC_ComboBoxEditField, self)
        option.currentText = self.fontMetrics().elidedText(
            option.currentText, QtCore.Qt.ElideRight, max(0, rect.width() - 6))
        painter = W.QStylePainter(self)
        painter.drawComplexControl(style.CC_ComboBox, option)
        painter.drawControl(style.CE_ComboBoxLabel, option)
        painter.end()


def _combo():
    combo = _ElidedCombo()
    combo.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(6)
    combo.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
    return combo


def _browser(slot):
    browser = W.QTextBrowser()
    browser.setOpenExternalLinks(False)
    browser.setOpenLinks(False)
    browser.anchorClicked.connect(slot)
    browser.setFrameShape(W.QFrame.NoFrame)
    browser.document().setDefaultStyleSheet("p,div,pre,h1,h2,h3,h4 { margin:0; padding:0; }")
    return browser


def _button(key, slot=None, tip=None):
    button = W.QPushButton(t(key))
    if slot:
        button.clicked.connect(slot)
    if tip:
        button.setToolTip(t(tip))
    return button


class _PanelUIMixin:
    def _setup_ui(self):
        self.setMinimumSize(340, 448)
        self.setFeatures(W.QDockWidget.DockWidgetClosable | W.QDockWidget.DockWidgetMovable
                         | W.QDockWidget.DockWidgetFloatable)
        self.container = W.QWidget()
        self.container.setObjectName("CadAgentDock")
        layout = W.QVBoxLayout(self.container)
        layout.setContentsMargins(8, 7, 8, 6)
        layout.setSpacing(6)

        from ui.panel_models import model_menu
        sessions = W.QHBoxLayout()
        self.session_combo = _combo()
        self.session_combo.setAccessibleName(t("panel_sessions"))
        self.session_combo.currentIndexChanged.connect(self._on_session_selected)
        sessions.addWidget(self.session_combo, 1)
        self.btn_models = _button("model_menu", tip="model_menu_tip")
        self.btn_models.setMenu(model_menu(self))
        sessions.addWidget(self.btn_models)
        self.btn_session = W.QToolButton()
        self.btn_session.setText("•••")
        self.btn_session.setAccessibleName(t("panel_more"))
        self.btn_session.setToolTip(t("panel_more"))
        menu = W.QMenu(self.btn_session)
        self.btn_new_session = menu.addAction(t("new_session_title"))
        self.btn_new_session.triggered.connect(self._on_new_session)
        self.btn_delete_session = menu.addAction(t("delete_session_tip"))
        self.btn_delete_session.triggered.connect(self._on_delete_session)
        menu.addSeparator()
        self.btn_activity = menu.addAction(t("panel_steps"))
        self.btn_activity.triggered.connect(self._open_activity)
        self.btn_settings = menu.addAction(t("settings_tip"))
        self.btn_settings.triggered.connect(self._on_settings)
        self.btn_session.setPopupMode(W.QToolButton.InstantPopup)
        self.btn_session.setMenu(menu)
        sessions.addWidget(self.btn_session)
        layout.addLayout(sessions)

        self.banner = W.QFrame()
        self.banner.setObjectName("ModelState")
        banner = W.QVBoxLayout(self.banner)
        banner.setContentsMargins(10, 7, 8, 7)
        banner.setSpacing(2)
        heading = W.QHBoxLayout()
        self.model_status = W.QLabel()
        self.model_status.setTextFormat(QtCore.Qt.PlainText)
        self.model_status.setObjectName("StatusTitle")
        self.model_status.setWordWrap(True)
        self.model_label = _ElidedLabel()
        heading.addWidget(self.model_status)
        heading.setSpacing(10)
        heading.addWidget(self.model_label, 1)
        banner.addLayout(heading)
        self.model_detail = W.QLabel()
        self.model_detail.setTextFormat(QtCore.Qt.PlainText)
        self.model_detail.setWordWrap(True)
        banner.addWidget(self.model_detail)
        layout.addWidget(self.banner)

        self.views = W.QStackedWidget()
        self.pages = W.QTabWidget()
        self.pages.setDocumentMode(True)
        self.pages.tabBar().setExpanding(False)
        self.pages.setUsesScrollButtons(True)
        self.chat_display = _browser(self._on_chat_anchor)
        self.pages.addTab(self.chat_display, t("panel_chat"))
        checks = W.QWidget()
        check_layout = W.QVBoxLayout(checks)
        check_layout.setContentsMargins(0, 5, 0, 0)
        check_layout.setSpacing(4)
        self.report_combo = _combo()
        self.report_combo.setAccessibleName(t("panel_checks"))
        self.report_combo.currentIndexChanged.connect(self._select_report)
        self.check_display = _browser(self._on_geometry_link)
        check_layout.addWidget(self.report_combo)
        location = W.QHBoxLayout()
        self.btn_related = _button("view_from_selection", self._find_selected)
        self.btn_clear_highlight = _button("view_clear", self._clear_location, "view_clear_tip")
        location.addWidget(self.btn_related)
        location.addWidget(self.btn_clear_highlight)
        location.addStretch()
        check_layout.addLayout(location)
        self.locate_hint = W.QLabel()
        self.locate_hint.setTextFormat(QtCore.Qt.PlainText)
        self.locate_hint.setWordWrap(True)
        check_layout.addWidget(self.locate_hint)
        check_layout.addWidget(self.check_display, 1)
        check_buttons = W.QHBoxLayout()
        self.btn_request = _button("panel_original", self._show_original)
        self.btn_suggest = _button("panel_action", self._draft_response, "panel_draft_tip")
        check_buttons.addWidget(self.btn_request)
        check_buttons.addStretch()
        check_buttons.addWidget(self.btn_suggest)
        check_layout.addLayout(check_buttons)
        self.pages.addTab(checks, t("panel_checks"))
        self.views.addWidget(self.pages)
        self.activity = W.QWidget()
        actions = W.QHBoxLayout()
        self.btn_back = _button("panel_back", self._close_activity)
        self.btn_back.setShortcut("Esc")
        self.btn_process = _button("process_map", self._open_process)
        self.btn_history = _button("usage_history", self._open_history)
        actions.addWidget(self.btn_back)
        actions.addStretch()
        actions.addWidget(self.btn_process)
        actions.addWidget(self.btn_history)
        activity_layout = W.QVBoxLayout(self.activity)
        activity_layout.setContentsMargins(0, 5, 0, 0)
        activity_layout.addLayout(actions)
        self.steps_display = _browser(self._on_activity_link)
        activity_layout.addWidget(self.steps_display, 1)
        self.views.addWidget(self.activity)
        layout.addWidget(self.views, 1)

        tools = W.QHBoxLayout()
        tools.setSpacing(4)
        self.btn_params = _button("params_title", self._on_params_button, "params_tip")
        self.btn_measure = _button("panel_meas", self._measure_now, "panel_meas_tip")
        self.btn_undo = _button("undo", self._on_undo, "undo_tip")
        self.btn_mark = _button("mark", self._on_mark, "mark_tip")
        for btn in (self.btn_params, self.btn_measure, self.btn_undo, self.btn_mark):
            tools.addWidget(btn)
        self.btn_undo.setEnabled(False)
        self.params_label = _ElidedLabel()
        self.params_label.hide()
        activity_layout.addWidget(self.params_label)
        self.btn_stop = _button("stop", self._on_stop, "panel_stop_hint")
        self.btn_stop.setObjectName("StopAction")
        self.btn_stop.hide()
        self.btn_stop.setEnabled(False)
        tools.addWidget(self.btn_stop)
        layout.addLayout(tools)

        self.draft_hint = W.QLabel(t("panel_draft_busy"))
        self.draft_hint.setWordWrap(True)
        self.draft_hint.hide()
        layout.addWidget(self.draft_hint)
        composer = W.QHBoxLayout()
        self.text_input = W.QTextEdit()
        self.text_input.setPlaceholderText(t("panel_input"))
        self.text_input.setAcceptRichText(False)
        self.text_input.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.text_input.setFixedHeight(48)
        self.text_input.textChanged.connect(self._on_input_text_changed)
        self.text_input.textChanged.connect(self.draft_hint.hide)
        self.text_input.installEventFilter(self)
        composer.addWidget(self.text_input, 1)
        self.btn_attach = _button("panel_attach", self._on_attach_image, "attach_tip")
        self.btn_attach.setMaximumWidth(72)
        self.btn_send = _button("send", self._on_send)
        self.btn_send.setObjectName("SendAction")
        for btn in (self.btn_attach, self.btn_send):
            btn.setFixedHeight(36)
            composer.addWidget(btn)
        layout.addLayout(composer)

        status = W.QHBoxLayout()
        self.status_label = _ElidedLabel()
        self.status_label.setText(t("ready"))
        self.token_label = _ElidedLabel()
        self.token_label.setTextFormat(QtCore.Qt.PlainText)
        self.btn_details = _button("panel_details", self._open_activity)
        self.btn_details.setFlat(True)
        self.btn_details.setObjectName("DetailsButton")
        self.btn_details.hide()
        status.addWidget(self.status_label, 7)
        activity_layout.addWidget(self.token_label)
        status.addWidget(self.btn_details)
        layout.addLayout(status)
        self.setWidget(self.container)
        self._setup_status()
        self._apply_dynamic_styles()
        self._setup_inspection()
        self.chat_display.setPlaceholderText(t("welcome"))
        self._refresh_session_list()
        self._update_undo_button_state()

    def _apply_dynamic_styles(self):
        c = self._get_colors()
        from PySide6.QtGui import QColor, QPalette
        # Some FreeCAD styles keep the original light foreground on a
        # newly-created dark dock. Pair explicit backgrounds with text.
        palette = self.container.palette()
        for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
            palette.setColor(role, QColor(c.text))
        palette.setColor(QPalette.PlaceholderText, QColor(c.status_idle))
        self.container.setPalette(palette)
        self.container.setStyleSheet(f"""
            QWidget#CadAgentDock {{ background:{c.chat_bg}; }}
            QLabel {{ font-size:12px; color:{c.status_idle}; }}
            QComboBox, QPushButton, QToolButton {{ color:{c.text}; background:{c.combo_bg}; border-radius:4px;min-width:0;min-height:16px;
                border:1px solid {c.border}; font-size:12px; padding:5px 8px; }}
            QComboBox {{ padding-right:20px; }}
            QToolButton::menu-indicator {{ image:none; }}
            QComboBox QAbstractItemView {{color:{c.text}; background:{c.chat_bg}; selection-background-color:{c.selection_bg};
                selection-color:{c.selection_text}; }}
            QComboBox:hover, QPushButton:hover, QToolButton:hover,
            QTextEdit:focus, QComboBox:focus, QToolButton:focus, QPushButton:focus {{ border-color:{c.button_primary}; }}
            QComboBox:disabled, QToolButton:disabled, QPushButton:disabled {{color:{c.button_disabled}; background:transparent;}}
            QPushButton#SendAction {{color:{c.button_text};background:{c.button_primary};font-weight:600;
                border:0;padding:5px 13px;font-size:13px;}}
            QPushButton#SendAction:hover {{background:{c.button_primary_hover};}}
            QPushButton#StopAction {{background:{c.status_error};color:{c.chat_bg};font-weight:600;}}
            QPushButton#SendAction:disabled, QPushButton#StopAction:disabled {{background:{c.button_disabled};}}
            QPushButton#DetailsButton {{padding:3px 4px; color:{c.button_primary}; background:transparent;
                border:1px solid transparent;}}
            QPushButton#DetailsButton:hover, QPushButton#DetailsButton:focus {{ border-color:{c.button_primary}; }}
            QTextEdit {{color:{c.text};placeholder-text-color:{c.status_idle};min-width:0;border:1px solid {c.border}; border-radius:5px; padding:5px; font-size:14px;
                background:{c.input_bg}; selection-background-color:{c.selection_bg};selection-color:{c.selection_text};}}
            QTextBrowser {{color:{c.text};background:{c.chat_bg};border:none; padding:4px; font-size:14px;}}
            QPushButton:pressed {{background:{c.user_bubble_bg};}}
            QTabBar::tab {{background:transparent; border:none; padding:8px 10px; color:{c.status_idle};
                border-bottom:2px solid transparent; font-size:13px;}}
            QTabBar::tab:selected {{color:{c.button_primary};border-bottom-color:{c.button_primary};font-weight:600;}}
            QTabWidget::pane {{border:none;border-top:1px solid {c.border};}}
        """)

    def _on_input_text_changed(self):
        height = self.text_input.document().size().height()
        self.text_input.setFixedHeight(int(max(48, min(height + 16, self.height() // 5, 130))))
