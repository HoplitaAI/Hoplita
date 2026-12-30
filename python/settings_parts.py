import re

from PyQt6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QValidator
from PyQt6.QtWidgets import (QAbstractSpinBox, QBoxLayout, QComboBox, QDoubleSpinBox, QFrame,
                             QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSpinBox,
                             QVBoxLayout, QWidget)

import kit
from side_nav import line_icon

LAYOUT = {
    "chat": [
        ("answers", ["CHAT.agentic_max_iterations", "CHAT.timeout", "CHAT.max_tokens"], []),
        ("long", ["CHAT.context_length", "CHAT.compact_threshold", "CHAT.compact_ahead", "CHAT.compact_keep_recent"],
         ["CHAT.compact_timeout"]),
        ("keeps", ["CHAT.history_transcript", "CHAT.session_inject_context"], []),
        ("review", ["CHAT.qa_review", "CHAT.qa_max_rounds", "CHAT.qa_budget_chars"], []),
        ("tools", ["CHAT.fence_by_default", "CHAT.fence_hide", "CHAT.client_tool_timeout", "CHAT.max_threads"],
         ["AGENTIC.tool_result_max_chars", "AGENTIC.defer_tool_schemas", "AGENTIC.hot_tools"]),
    ],
    "plans": [
        ("approve", ["CHAT.plan_approval", "CHAT.plan_auto_limit", "CHAT.plan_ack_timeout"], []),
        ("team", ["CHAT.multi_max_parallel", "CHAT.plan_max_subtasks", "CHAT.escalate_on_stall"],
         ["CHAT.plan_max_expansions", "CHAT.multi_max_retries", "CHAT.subtask_timeout"]),
        ("council", ["CHAT.council_max_rounds", "CHAT.council_gate_timeout"], []),
    ],
    "web": [
        ("browser", ["BROWSER.headless", "BROWSER.use_vision", "BROWSER.max_steps_default"],
         ["BROWSER.flash_mode", "BROWSER.structured_output", "BROWSER.use_thinking",
          "BROWSER.user_agent"]),
        ("pages", ["CRAWL4AI.max_depth", "CRAWL4AI.max_pages", "CRAWL4AI.max_urls",
                   "CRAWL4AI.timeout"], []),
        ("docs", ["RAG.search_k", "RAG.min_similarity_score"],
         ["RAG.chunk_size", "RAG.chunk_overlap", "RAG.max_chunk_chars"]),
    ],
    "search": [
        ("engine", ["SEARCH.provider"], []),
        ("PERPLEXITY", ["PERPLEXITY.api_key", "PERPLEXITY.model"], ["PERPLEXITY.url"]),
        ("FIRECRAWL", ["FIRECRAWL.api_key", "FIRECRAWL.limit"],
         ["FIRECRAWL.max_chars", "FIRECRAWL.url"]),
        ("EXA", ["EXA.api_key", "EXA.mode", "EXA.type", "EXA.limit"], ["EXA.max_chars", "EXA.url"]),
        ("TAVILY", ["TAVILY.api_key", "TAVILY.depth", "TAVILY.include_answer", "TAVILY.limit"],
         ["TAVILY.url"]),
    ],
    "hands": [
        ("consent", ["HANDS.remote_model", "HANDS.local_hosts", "HANDS.consent_timeout"], []),
        ("moves", ["HANDS.verify", "HANDS.action_delay", "HANDS.screenshot_max_width"],
         ["HANDS.op_timeout", "HANDS.pixel_backend"]),
    ],
    "memory": [
        ("lessons", ["LESSONS.enabled", "LESSONS.extract_on_feedback", "LESSONS.inject_on_chat"], []),
        ("skills", ["SKILLS.ask_which"], []),
        ("improve", ["REVIEW.enabled", "REVIEW.max_iterations"], []),
        ("curate", ["MEMORY.auto_review", "MEMORY.review_every_hours"], ["MEMORY.review_facts"]),
    ],
    "app": [
        ("window", ["APP.language", "APP.effects", "APP.hoplite", "APP.ask_key", "APP.board_key", "APP.log_tools_to_notes"], []),
        ("machines", ["MCP.sync_on_boot", "MCP.sync_every_min"], []),
        ("server", ["APP.quit_stops_mcp", "MCP.url"], []),
    ],
}

NEEDS = {
    "CHAT.qa_max_rounds": ("CHAT.qa_review", ("auto", "always")),
    "CHAT.qa_budget_chars": ("CHAT.qa_review", ("auto", "always")),
    "CHAT.plan_auto_limit": ("CHAT.plan_approval", ("auto",)),
    "CHAT.plan_ack_timeout": ("CHAT.plan_approval", ("auto", "always")),
    "LESSONS.extract_on_feedback": ("LESSONS.enabled", ("true",)),
    "LESSONS.inject_on_chat": ("LESSONS.enabled", ("true",)),
    "HANDS.action_delay": ("HANDS.verify", ("true",)),
    "HANDS.consent_timeout": ("HANDS.remote_model", ("ask",)),
    "REVIEW.max_iterations": ("REVIEW.enabled", ("true",)),
    "AGENTIC.hot_tools": ("AGENTIC.defer_tool_schemas", ("true",)),
    "PERPLEXITY": ("SEARCH.provider", ("perplexity",)),
    "FIRECRAWL": ("SEARCH.provider", ("firecrawl",)),
    "EXA": ("SEARCH.provider", ("exa",)),
    "TAVILY": ("SEARCH.provider", ("tavily",)),
}

SECONDS = {"CHAT.timeout", "CHAT.compact_timeout", "CHAT.client_tool_timeout",
           "CHAT.plan_ack_timeout", "CHAT.subtask_timeout", "CHAT.council_gate_timeout",
           "CRAWL4AI.timeout", "HANDS.consent_timeout", "HANDS.op_timeout", "IMAGE.timeout"}
MINUTES = {"MCP.sync_every_min"}
HOURS = {"MEMORY.review_every_hours"}
PERCENT = {"CHAT.compact_threshold", "RAG.min_similarity_score"}
UNIT = {"CHAT.max_tokens": "tokens", "CHAT.context_length": "tokens",
        "CHAT.qa_budget_chars": "chars", "AGENTIC.tool_result_max_chars": "chars",
        "RAG.max_chunk_chars": "chars", "FIRECRAWL.max_chars": "chars", "EXA.max_chars": "chars",
        "RAG.chunk_size": "words", "RAG.chunk_overlap": "words",
        "HANDS.screenshot_max_width": "px"}
ZERO = {"CHAT.context_length": "auto", "CHAT.compact_timeout": "auto",
        "CHAT.subtask_timeout": "nolimit", "CHAT.plan_auto_limit": "ask",
        "CHAT.plan_max_expansions": "off", "CHAT.multi_max_retries": "none",
        "MCP.sync_every_min": "off", "CRAWL4AI.max_depth": "page", "CRAWL4AI.max_urls": "nolimit",
        "FIRECRAWL.max_chars": "all", "EXA.max_chars": "all",
        "MEMORY.review_facts": "auto"}

_SPAN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(d|h|min|m|s)?", re.I)


def say_span(secs):
    if secs >= 172800 and secs % 86400 == 0:
        return f"{int(secs) // 86400} d"
    h, rest = divmod(int(secs), 3600)
    m, s = divmod(rest, 60)
    return " ".join(b for b in (f"{h} h" if h else "", f"{m} min" if m else "",
                                f"{s} s" if s or not (h or m) else "") if b)


def read_span(text):
    total, last, found = 0.0, None, False
    if _SPAN.sub("", text).strip():
        return None
    for n, unit in _SPAN.findall(text):
        unit = (unit or {None: "s", "d": "h", "h": "min", "min": "s", "s": "s"}[last]).lower()
        unit = "min" if unit == "m" else unit
        total += float(n.replace(",", ".")) * {"d": 86400, "h": 3600, "min": 60, "s": 1}[unit]
        last, found = unit, True
    return round(total) if found else None


class Number(QSpinBox):

    def __init__(self, zero="", unit="", scale=0, parent=None):
        super().__init__(parent)
        self._scale = scale
        self._zero = zero
        self._unit = f" {unit}" if unit else ""
        self._words = {"", "0", "auto", zero.strip().lower()} if zero else set()
        self.setSpecialValueText(zero)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)

    def _bare(self, text):
        text = (text or "").strip().lower()
        unit = self._unit.strip().lower()
        return text[:-len(unit)].strip() if unit and text.endswith(unit) else text

    def textFromValue(self, v):
        if self._scale:
            return say_span(v * self._scale)
        s = f"{v:,}".replace(",", "\u202f") if v >= 10000 else str(v)
        return s + self._unit

    def _read(self, text):
        t = self._bare(text)
        if t in self._words:
            return 0
        if self._scale:
            if self._scale >= 60 and re.fullmatch(r"\d+", t):
                return int(t)
            v = read_span(t)
            return None if v is None else round(v / self._scale)
        t = re.sub(r"[\s\u202f.,']", "", t)
        m = re.fullmatch(r"(\d+)(k|m)?", t)
        return int(m[1]) * {"k": 1000, "m": 1000000, None: 1}[m[2]] if m else None

    def validate(self, text, pos):
        v, S = self._read(text), QValidator.State
        if v is None:
            t = self._bare(text)
            part = any(w.startswith(t) for w in self._words) or re.fullmatch(
                r"[\d\s\u202f.,']*\s*[a-z]*", t) or self._scale
            return (S.Intermediate if part else S.Invalid), text, pos
        return (S.Acceptable if self.minimum() <= v <= self.maximum() else S.Intermediate), text, pos

    def valueFromText(self, text):
        v = self._read(text)
        return self.value() if v is None else v

    def fixup(self, text):
        v = self._read(text)
        v = self.value() if v is None else max(self.minimum(), min(self.maximum(), v))
        return self._zero if v == 0 and self._zero else self.textFromValue(v)

    def stepBy(self, n):
        v = self.value()
        if self._scale == 1:
            step = 5 if v + n < 60 else 30 if v + n < 300 else 60 if v + n < 3600 else 600
        else:
            step = max(1, 10 ** (len(str(abs(v))) - 2)) if v >= 1000 else 1
        self.setValue(v + n * step)
        self.selectAll()


class Percent(QDoubleSpinBox):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDecimals(4)
        self.setSingleStep(0.01)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)

    def textFromValue(self, v):
        return f"{v * 100:.4g} %"

    def valueFromText(self, text):
        try:
            return float(text.replace("%", "").replace(",", ".").strip()) / 100
        except ValueError:
            return self.value()

    def validate(self, text, pos):
        ok = re.fullmatch(r"\s*\d{0,3}([.,]\d*)?\s*%?\s*", text)
        if not ok:
            return QValidator.State.Invalid, text, pos
        inside = re.search(r"\d", text) and self.minimum() <= self.valueFromText(text) <= self.maximum()
        return (QValidator.State.Acceptable if inside else QValidator.State.Intermediate), text, pos


class Decimal(QDoubleSpinBox):

    def __init__(self, unit="", parent=None):
        super().__init__(parent)
        self.setDecimals(2)
        self.setSingleStep(0.1)
        self.setSuffix(f" {unit}" if unit else "")
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)

    def textFromValue(self, v):
        return f"{v:.4g}"


class WheelGuard(QObject):

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Wheel and not obj.hasFocus():
            ev.ignore()
            return True
        return False


class Row(QWidget):

    def __init__(self, name, line="", control=None, wide=False):
        super().__init__()
        self.name, self.line, self.control = name, line, control
        self._flash = 0.0
        self.lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.lay.setContentsMargins(18, 12, 18, 12)
        self.lay.setSpacing(20)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.title = kit.label(name, 14, kit.INK, 500, True)
        words.addWidget(self.title)
        self.under = kit.label(line, 13, kit.INK2, 400, True)
        words.addWidget(self.under)
        if not line:
            self.under.hide()
        self.lay.addLayout(words, 1)
        if control is not None:
            if wide:
                control.setFixedWidth(280)
            self.lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._need = max(control.sizeHint().width(), control.minimumWidth()) + 250 if control else 0
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

    def minimumSizeHint(self):
        s = super().minimumSizeHint()
        s.setWidth((self.control.minimumSizeHint().width() if self.control else 0) + 40)
        return s

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        D = QBoxLayout.Direction
        want = D.TopToBottom if self.width() < self._need else D.LeftToRight
        if self.lay.direction() != want:
            self.lay.setDirection(want)
            self.lay.setSpacing(8 if want == D.TopToBottom else 20)
            if self.control is not None:
                self.lay.setAlignment(self.control, Qt.AlignmentFlag.AlignLeft if want == D.TopToBottom
                                      else Qt.AlignmentFlag.AlignVCenter)

    def flash(self):
        run = QVariantAnimation(self)
        run.setDuration(1400)
        run.setStartValue(1.0)
        run.setEndValue(0.0)

        def step(v):
            self._flash = v
            self.update()
        run.valueChanged.connect(step)
        run.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def paintEvent(self, _ev):
        p = QPainter(self)
        if self._flash > 0:
            c = QColor(kit.ACC)
            c.setAlphaF(0.20 * min(1.0, self._flash * 1.6))
            p.fillRect(self.rect(), c)
        if self.y() > 2:
            p.fillRect(QRectF(18, 0, self.width() - 36, 1), QColor(kit.LINE))
        p.end()


class Lined(QWidget):

    def __init__(self, inner=None):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        if inner is not None:
            self.lay.addWidget(inner)

    def paintEvent(self, _ev):
        p = QPainter(self)
        if self.y() > 2:
            p.fillRect(QRectF(18, 0, self.width() - 36, 1), QColor(kit.LINE))
        p.end()


class Panel(QWidget):

    def __init__(self, title="", fine_text=""):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.title = kit.label(title, 13, kit.INK, 600)
        self.title.setContentsMargins(2, 0, 0, 0)
        v.addWidget(self.title)
        if not title:
            self.title.hide()
        self.box = QFrame()
        self.box.setObjectName("setpanel")
        self.box.setStyleSheet(f"#setpanel {{ background:{kit.PANEL}; border:1px solid {kit.LINE2}; "
                               f"border-radius:12px; }}")
        self.rows = QVBoxLayout(self.box)
        self.rows.setContentsMargins(1, 1, 1, 1)
        self.rows.setSpacing(0)
        v.addWidget(self.box)
        self._fine_text = fine_text
        self.fold = self.fine = None

    def add(self, w):
        at = self.rows.count() - (2 if self.fold else 0)
        self.rows.insertWidget(at, w)
        return w

    def add_fine(self, w):
        if self.fold is None:
            self.fold = QPushButton("  " + self._fine_text)
            self.fold.setCheckable(True)
            self.fold.setCursor(Qt.CursorShape.PointingHandCursor)
            self.fold.setStyleSheet(
                f"QPushButton {{ text-align:left; padding:0 16px; min-height:38px; max-height:38px; "
                f"background:transparent; border:none; border-top:1px solid {kit.LINE}; border-radius:0; "
                f"color:{kit.INK2}; font-size:13px; font-weight:500; }} "
                f"QPushButton:hover, QPushButton:focus {{ color:{kit.INK}; }}")
            self.fine = QWidget()
            f = QVBoxLayout(self.fine)
            f.setContentsMargins(0, 0, 0, 0)
            f.setSpacing(0)
            self.fine.hide()
            self.rows.addWidget(self.fold)
            self.rows.addWidget(self.fine)
            self.fold.toggled.connect(self._folded)
            self._folded(False)
        self.fine.layout().addWidget(w)
        return w

    def _folded(self, on):
        self.fine.setVisible(on)
        ic = line_icon("chevron_down", kit.INK2, 14, 2.0)
        if not on:
            from PyQt6.QtGui import QIcon, QTransform
            pix = ic.pixmap(28, 28).transformed(QTransform().rotate(-90))
            ic = QIcon(pix)
        self.fold.setIcon(ic)


class SaveBar(QFrame):

    def __init__(self, discard, save, on_discard, on_save):
        super().__init__()
        self.setObjectName("savebar")
        self.setStyleSheet(f"#savebar {{ background:#101b1f; border-top:1px solid {kit.LINE3}; }}")
        h = QHBoxLayout(self)
        h.setContentsMargins(40, 0, 24, 0)
        h.setSpacing(10)
        self.text = kit.label("", 13, kit.INK, 500)
        h.addWidget(self.text, 1)
        self.no = kit.button(discard, "quiet", slot=on_discard)
        self.yes = kit.button(save, "accent", slot=on_save, tip="Ctrl+S")
        h.addWidget(self.no)
        h.addWidget(self.yes)
        self._on = False
        self._run = QVariantAnimation(self)
        self._run.valueChanged.connect(self.setFixedHeight)
        self._run.finished.connect(lambda: self.setVisible(self._on))
        self.setFixedHeight(0)
        self.hide()

    def show_for(self, text):
        on = bool(text)
        if on:
            self.text.setText(text)
        if on == self._on:
            return
        self._on = on
        self._run.stop()
        self._run.setStartValue(self.height() if self.isVisible() else 0)
        self._run.setEndValue(56 if on else 0)
        self._run.setDuration(kit.ms(170))
        self.setVisible(True)
        self._run.start()


def soon(owner, fn):
    clock = QTimer(owner)
    clock.setSingleShot(True)
    clock.setInterval(0)
    clock.timeout.connect(fn)
    return clock
