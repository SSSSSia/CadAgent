"""Native Qt dock. The composer stays put while the evidence page changes."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets as W

from ui.strings import t


class _WorkingDots(W.QWidget):
    """Use the existing elapsed-time tick. No estimated percentages."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(24, 14)
        self._step = 0
        self.hide()

    def advance(self):
        if self.isVisible():
            self._step = (self._step + 1) % 3
            self.update()

    def paintEvent(self, event):
        from PySide6.QtGui import QColor, QPainter
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        ink = QColor(self.color)
        for i in range(3):
            ink.setAlpha(255 if i == self._step else 80)
            painter.setBrush(ink)
            painter.drawEllipse(QtCore.QPointF(4+i*8, 7), 2.3, 2.3)
        painter.end()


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
        if self.objectName() == "Conversations" and self.currentData():
            # Dates distinguish sessions in the popup. Give the closed
            # control's available width to the user's request.
            option.currentText = option.currentText.rsplit(" | ", 1)[0]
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


def _browser(slot, *, chat=False):
    from ui.transcript import TranscriptBrowser
    browser = TranscriptBrowser() if chat else W.QTextBrowser()
    browser.setOpenExternalLinks(False)
    browser.setOpenLinks(False)
    browser.anchorClicked.connect(slot)
    browser.setFrameShape(W.QFrame.NoFrame)
    browser.document().setDefaultStyleSheet("p,div,pre,h1,h2,h3,h4 { margin:0; padding:0; }")
    return browser


class _QuickButton(W.QPushButton):
    """Keep the action name readable when the dock cannot also fit its icon."""

    def __init__(self, key, slot, tip):
        super().__init__(t(key))
        self.setObjectName("QuickAction")
        self.setSizePolicy(W.QSizePolicy.Preferred, W.QSizePolicy.Fixed)
        self.setToolTip(t(tip))
        self.clicked.connect(slot)

    def minimumSizeHint(self):
        hint = self.sizeHint()
        hint.setWidth(min(hint.width(), self.fontMetrics().horizontalAdvance(self.text()) + 18))
        return hint

    def paintEvent(self, event):
        if self.width() >= self.sizeHint().width() or self.icon().isNull():
            return super().paintEvent(event)
        from PySide6.QtGui import QIcon
        option = W.QStyleOptionButton()
        self.initStyleOption(option)
        option.icon = QIcon()
        painter = W.QStylePainter(self)
        painter.drawControl(W.QStyle.CE_PushButton, option)
        painter.end()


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
        self.session_combo.setObjectName("Conversations")
        self.session_combo.setAccessibleName(t("panel_sessions"))
        self.session_combo.currentIndexChanged.connect(self._on_session_selected)
        sessions.addWidget(self.session_combo, 1)
        self.new_chat = W.QToolButton()
        self.new_chat.setObjectName("NewChat")
        self.new_chat.setToolTip(t("new_session_title"))
        self.new_chat.setAccessibleName(t("new_session_title"))
        sessions.addWidget(self.new_chat)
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
        self.new_chat.clicked.connect(self.btn_new_session.trigger)
        self.btn_new_session.changed.connect(lambda: self.new_chat.setEnabled(self.btn_new_session.isEnabled()))
        self.btn_delete_session = menu.addAction(t("delete_session_tip"))
        self.btn_delete_session.triggered.connect(self._on_delete_session)
        menu.addSeparator()
        self.precise_mode = menu.addAction(t("panel_precise"))
        self.precise_mode.setCheckable(True)
        self.precise_mode.setToolTip(t("panel_precise_tip"))
        menu.setToolTipsVisible(True)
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
        self.banner.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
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
        self.working = _WorkingDots()
        heading.addWidget(self.working)
        banner.addLayout(heading)
        self.model_detail = W.QLabel()
        self.model_detail.setTextFormat(QtCore.Qt.PlainText)
        self.model_detail.setWordWrap(True)
        banner.addWidget(self.model_detail)

        self.views = W.QStackedWidget()
        self.pages = W.QTabWidget()
        self.pages.setDocumentMode(True)
        self.pages.tabBar().setExpanding(False)
        self.pages.tabBar().setDrawBase(False)
        self.pages.setUsesScrollButtons(True)
        self.result_badge = W.QLabel()
        self.result_badge.setTextFormat(QtCore.Qt.PlainText)
        self.result_badge.setAlignment(QtCore.Qt.AlignCenter)
        self.result_badge.setObjectName("ResultBadge")
        corner = W.QFrame()
        corner.setObjectName("Corner")
        pill = W.QVBoxLayout(corner)
        pill.setContentsMargins(2, 5, 2, 5)
        pill.addWidget(self.result_badge)
        self.pages.setCornerWidget(corner)
        self.result_badge.hide()
        self.chat_display = _browser(self._on_chat_anchor, chat=True)
        chat = W.QWidget()
        chat.setFocusProxy(self.chat_display)
        chat_layout = W.QVBoxLayout(chat)
        chat_layout.setContentsMargins(0, 4, 0, 0)
        chat_layout.setSpacing(3)
        chat_layout.addWidget(self.banner)
        chat_layout.addWidget(self.chat_display, 1)
        self.pages.addTab(chat, t("panel_chat"))
        self._setup_welcome()
        checks = W.QWidget()
        check_layout = W.QVBoxLayout(checks)
        check_layout.setContentsMargins(0, 5, 0, 0)
        check_layout.setSpacing(4)
        self.report_combo = _combo()
        self.report_combo.setAccessibleName(t("panel_checks"))
        self.report_combo.currentIndexChanged.connect(self._select_report)
        self.check_display = _browser(self._on_geometry_link)
        checks.setFocusProxy(self.check_display)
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
        self.btn_params = _QuickButton("params_title", self._on_params_button, "params_tip")
        self.btn_measure = _QuickButton("panel_meas", self._measure_now, "panel_meas_tip")
        self.btn_undo = _QuickButton("undo", self._on_undo, "undo_tip")
        self.btn_mark = _QuickButton("mark", self._on_mark, "mark_tip")
        self.latest = W.QToolButton()
        self.latest.setText("↓")
        self.latest.setToolTip(t("chat_latest"))
        self.latest.setAccessibleName(t("chat_latest"))
        self.latest.setObjectName("JumpToLatest")
        self.latest.setFixedSize(28, 28)
        self.latest.clicked.connect(lambda: self._scroll_bottom(True))
        self.latest.hide()
        scroll = self.chat_display.verticalScrollBar()
        scroll.rangeChanged.connect(self._sync_latest)
        scroll.valueChanged.connect(self._sync_latest)
        self.pages.currentChanged.connect(self._sync_latest)
        self.views.currentChanged.connect(self._sync_latest)
        for btn in (self.btn_params, self.btn_measure, self.btn_mark, self.btn_undo):
            if btn is self.btn_undo:
                tools.addStretch()
                tools.addWidget(self.latest)
            tools.addWidget(btn)
        self.btn_undo.setEnabled(False)
        self.params_label = _ElidedLabel()
        self.params_label.hide()
        activity_layout.addWidget(self.params_label)
        self.btn_stop = _button("stop", self._on_stop, "panel_stop_hint")
        self.btn_stop.setObjectName("StopAction")
        self.btn_stop.hide()
        self.btn_stop.setEnabled(False)
        layout.addLayout(tools)

        self.draft_hint = W.QLabel(t("panel_draft_busy"))
        self.draft_hint.setWordWrap(True)
        self.draft_hint.hide()
        layout.addWidget(self.draft_hint)
        self.composer = W.QFrame()
        self.composer.setObjectName("Composer")
        composer = W.QVBoxLayout(self.composer)
        composer.setContentsMargins(8, 5, 7, 7)
        composer.setSpacing(3)
        self.text_input = W.QTextEdit()
        self.text_input.setObjectName("MessageInput")
        self.text_input.setAccessibleName(t("panel_input"))
        self.text_input.setToolTip(t("panel_input_keys"))
        self.text_input.setFrameShape(W.QFrame.NoFrame)
        self.text_input.setPlaceholderText(t("panel_input"))
        self.precise_mode.toggled.connect(lambda _: self._update_input_hint(self._turn_active))
        self.text_input.setAcceptRichText(False)
        self.text_input.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.text_input.setFixedHeight(48)
        self.text_input.textChanged.connect(self._on_input_text_changed)
        self.text_input.textChanged.connect(self.draft_hint.hide)
        self.text_input.installEventFilter(self)
        composer.addWidget(self.text_input, 1)
        self.btn_attach = _button("panel_attach", self._on_attach_image, "attach_tip")
        self.btn_attach.setObjectName("QuickAction")
        self.btn_send = _button("send", self._on_send)
        self.btn_send.setObjectName("SendAction")
        self.btn_send.setToolTip(t("panel_input_keys"))
        actions = W.QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(self.btn_attach)
        actions.addStretch()
        actions.addWidget(self.btn_stop)
        actions.addWidget(self.btn_send)
        for btn in (self.btn_attach, self.btn_stop, self.btn_send):
            btn.setFixedHeight(32)
        composer.addLayout(actions)
        layout.addWidget(self.composer)

        status = W.QHBoxLayout()
        self.status_label = _ElidedLabel()
        self.status_label.setText(t("ready"))
        self.token_label = _ElidedLabel()
        self.token_label.setTextFormat(QtCore.Qt.PlainText)
        self.input_keys = W.QLabel(t("panel_input_keys"))
        self.input_keys.setObjectName("InputHint")
        self.btn_details = _button("panel_details", self._open_activity)
        self.btn_details.setFlat(True)
        self.btn_details.setObjectName("DetailsButton")
        self.btn_details.hide()
        status.addWidget(self.status_label, 7)
        activity_layout.addWidget(self.token_label)
        status.addWidget(self.input_keys)
        status.addWidget(self.btn_details)
        layout.addLayout(status)
        self._setup_status()
        self._status_timer.timeout.connect(self.working.advance)
        self._apply_dynamic_styles()
        self.setWidget(self.container)
        self._setup_inspection()
        self.chat_display.setAccessibleDescription(t("welcome"))
        self._refresh_session_list()
        self._update_undo_button_state()

    def _update_input_hint(self, running):
        key = "panel_precise_input" if self.precise_mode.isChecked() else "panel_input"
        self.text_input.setPlaceholderText(t("panel_update" if running else key))

    def _setup_welcome(self):
        # This is an overlay, so an empty transcript stays empty on copy,
        # history restore, and the first streaming cursor replacement.
        viewport = self.chat_display.viewport()
        overlay = W.QVBoxLayout(viewport)
        overlay.setContentsMargins(12, 0, 12, 0)
        self.welcome = W.QWidget(viewport)
        self.welcome.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.welcome.setMinimumWidth(266)
        self.welcome.setMaximumWidth(340)
        box = W.QVBoxLayout(self.welcome)
        box.setSpacing(8)
        self.sketch = W.QLabel()
        welcome = W.QLabel(t("panel_start"))
        welcome.setObjectName("WelcomeTitle")
        tip = W.QLabel(t("panel_start_tip"))
        tip.setWordWrap(True)
        for child in (self.sketch, welcome, tip):
            child.setAlignment(QtCore.Qt.AlignCenter)
            box.addWidget(child)
        overlay.addWidget(self.welcome, 0, QtCore.Qt.AlignCenter)
        self.chat_display.textChanged.connect(self._sync_welcome)

    def _sync_latest(self, *_):
        bar = self.chat_display.verticalScrollBar()
        self.latest.setVisible(self.pages.currentIndex() == 0 and self.views.currentWidget() == self.pages
                               and bar.maximum()-bar.value() > 50)

    def _sync_welcome(self):
        self.welcome.setVisible(self.chat_display.document().isEmpty() and not self._turn_active)

    def _focus_composer(self, focused):
        self.composer.setProperty("active", focused)
        self.composer.style().unpolish(self.composer)
        self.composer.style().polish(self.composer)
        self.composer.update()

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
            QWidget#CadAgentDock {{ background:{c.chat_bg}; font-family:"Segoe UI","Microsoft YaHei UI",sans-serif; }}
            QLabel {{ font-size:13px; color:{c.status_idle}; background:transparent; }}
            QFrame#Corner {{background:{c.chat_bg};border:none;}}
            QLabel#InputHint {{font-size:11px;}}
            QLabel#WelcomeTitle {{ font-size:18px; font-weight:600; color:{c.text}; }}
            QComboBox, QPushButton, QToolButton {{ color:{c.text}; background:{c.combo_bg}; border-radius:6px;
                min-width:0;min-height:18px;border:1px solid transparent; font-size:13px; padding:5px 8px; }}
            QComboBox {{ padding-right:20px; }}
            QComboBox#Conversations {{font-weight:600;padding-right:5px;}}
            QToolButton::menu-indicator {{ image:none; }}
            QToolButton#JumpToLatest {{border-radius:14px;color:{c.button_primary};
                background:{c.user_bubble_bg};padding:0;font-size:16px;}}
            QComboBox QAbstractItemView {{color:{c.text}; background:{c.chat_bg}; selection-background-color:{c.selection_bg};
                selection-color:{c.selection_text}; }}
            QPushButton#QuickAction, QPushButton#DetailsButton {{color:{c.tool_text};background:transparent;
                border:1px solid transparent; padding:4px 7px;}}
            QPushButton#DetailsButton {{color:{c.button_primary};padding:2px 4px;}}
            QPushButton#QuickAction:hover, QPushButton#DetailsButton:hover {{background:{c.preview_bg};}}
            QComboBox:disabled, QToolButton:disabled, QPushButton:disabled, QPushButton#QuickAction:disabled {{
                color:{c.button_disabled}; background:transparent;}}
            QPushButton#SendAction {{color:{c.button_text};background:{c.button_primary};font-weight:600;
                border:1px solid {c.button_primary};padding:4px 12px;border-radius:7px;}}
            QPushButton#SendAction:hover {{background:{c.button_primary_hover};}}
            QPushButton#StopAction {{background:{c.input_bg};color:{c.status_error};border:1px solid {c.border};}}
            QPushButton#StopAction:hover {{border-color:{c.status_error};}}
            QPushButton#SendAction:disabled, QPushButton#StopAction:disabled {{background:{c.combo_bg};
                color:{c.button_disabled}; border-color:{c.border};}}
            QComboBox:hover, QPushButton:hover, QToolButton:hover,
            QComboBox:focus, QToolButton:focus, QPushButton:focus, QPushButton#QuickAction:focus,
            QPushButton#DetailsButton:focus, QPushButton#StopAction:focus {{ border-color:{c.button_primary}; }}
            QPushButton#SendAction:focus {{ border-color:{c.text}; }}
            QFrame#Composer {{background:{c.input_bg}; border:1px solid {c.border}; border-radius:11px;}}
            QFrame#Composer[active="true"] {{border-color:{c.button_primary};}}
            QTextEdit {{color:{c.text};placeholder-text-color:{c.status_idle};min-width:0;border:none;padding:2px;
                font-size:14px;background:{c.input_bg}; selection-background-color:{c.selection_bg};
                selection-color:{c.selection_text};}}
            QTextBrowser {{color:{c.text};background:{c.chat_bg}; border:none; padding:4px; font-size:14px;}}
            QTextBrowser:focus {{selection-background-color:{c.selection_bg};}}
            QPushButton:pressed, QPushButton#QuickAction:pressed {{background:{c.user_bubble_bg};}}
            QTabBar::tab {{background:transparent; border:none; padding:8px 12px; color:{c.status_idle};
                border-bottom:2px solid transparent; font-size:13px;}}
            QTabBar::tab:hover {{color:{c.button_primary};}}
            QTabBar::tab:selected {{color:{c.button_primary};border-bottom-color:{c.button_primary};font-weight:600;}}
            QTabWidget::pane {{border:none;border-top:1px solid {c.preview_bg};}}
            QScrollBar:vertical {{
                background:{c.chat_bg};width:9px;margin:0;border:none;}}
            QScrollBar::handle:vertical {{background:{c.border};border-radius:3px;min-height:28px;}}
            QScrollBar::handle:vertical:hover {{background:{c.agent_bubble_border};}}
            QScrollBar::sub-line:vertical,QScrollBar::add-line:vertical {{height:0;background:transparent;border:none;}}
            QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent;}}
        """)
        from ui.panel_art import install_icons
        self.working.color = c.button_primary
        self.chat_display.colors = c
        install_icons(self, c)

    def _on_input_text_changed(self):
        height = self.text_input.document().size().height()
        self.text_input.setFixedHeight(int(max(48, min(height + 16, self.height() // 5, 130))))
