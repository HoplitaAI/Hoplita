import html as _h

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
                             QScrollArea, QSizePolicy, QSplitter, QToolButton,
                             QVBoxLayout, QWidget)

from hoplita_i18n import t

INK = "#e6edf7"
LABEL = "#a9b6b5"
STAMP = "#8a9898"
BED = "#0b1214"
PANEL = "#0b1214"
LINE = "#1d2f36"
ERROR = "#f87171"


class _Pane(QWidget):

    def __init__(self, title, empty, mono, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.title = QLabel(title.upper())
        self.title.setStyleSheet(f"color:{LABEL}; font-size:12px; font-weight:600; "
                                 "letter-spacing:1px;")
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.text.setPlaceholderText(empty)
        self.text.setStyleSheet(
            f"QPlainTextEdit {{ background:{BED}; color:{INK}; border:1px solid {LINE}; "
            "border-radius:8px; padding:6px; }")
        f = QFont()
        if mono:
            f.setFamilies(["DejaVu Sans Mono", "Menlo", "Consolas", "monospace"])
            f.setPixelSize(11)
        else:
            f.setPixelSize(12)
        self.text.setFont(f)
        self.text.setMinimumHeight(24)
        lay.addWidget(self.title)
        lay.addWidget(self.text, 1)

    def clear(self):
        self.text.clear()

    def add(self, html_line):
        sb = self.text.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 2
        self.text.appendHtml(html_line)
        if at_bottom:
            sb.setValue(sb.maximum())

    def plain(self):
        return self.text.toPlainText()

    def html(self):
        return self.text.document().toHtml()


DONE = "#34d399"
FAILED = "#f87171"
DOING = "#fbbf24"
BOX = "#131f23"


def _family(tool):
    n = (tool or "").lower()
    if n in ("run_command", "exec_command") or n.startswith(("terminal_", "background_")):
        return "terminal"
    if "search" in n or n in ("recall", "grep"):
        return "search"
    if n.startswith(("browse", "browser_", "scrape", "fetch")) or "web" in n or "url" in n:
        return "web"
    if "file" in n or "dir" in n or n.startswith(("code_", "git_", "office_")) or "patch" in n:
        return "file"
    return "step"


_TINT = {"terminal": "#a78bfa", "search": "#7dd3fc", "web": "#f9a8d4",
         "file": "#5eead4", "step": "#d3dcdb"}


class RouteCanvas(QWidget):

    NODE_W, NODE_H, GAP_X, GAP_Y, MARGIN = 178, 56, 40, 30, 28
    TURN = 22
    LANE_H = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lanes = []
        self.setMinimumHeight(60)

    def set_route(self, route, chain):
        lanes = []
        if route:
            nodes = []
            for g in route:
                goal, _, tool = str(g.get("goal", "")).partition("→")
                tool, goal = tool.strip(), goal.strip()
                nodes.append((tool or goal, goal if tool else "",
                              str(g.get("status") or ""), None))
            lanes.append((t("tu.route_plan"), nodes))
        if chain:
            lanes.append((t("tu.route_chain", n=len(chain)),
                          [(str(c.get("tool", "")), str(c.get("args", "")), "", i + 1)
                           for i, c in enumerate(chain)]))
        self._lanes = lanes
        self._relayout()
        self.update()

    def _cols(self, width):
        m, w, g = self.MARGIN, self.NODE_W, self.GAP_X
        return max(1, (max(width, w + 2 * m) - 2 * m + g) // (w + g))

    def _place(self, width):
        from PyQt6.QtCore import QRectF
        cols = self._cols(width)
        y, out = self.MARGIN, []
        for title, nodes in self._lanes:
            ty = y
            y += self.LANE_H
            rects = []
            for i, _n in enumerate(nodes):
                r, c = divmod(i, cols)
                rects.append(QRectF(self.MARGIN + c * (self.NODE_W + self.GAP_X),
                                    y + r * (self.NODE_H + self.GAP_Y),
                                    self.NODE_W, self.NODE_H))
            rows = max(1, -(-len(nodes) // cols))
            y += rows * self.NODE_H + (rows - 1) * self.GAP_Y + self.MARGIN + 8
            out.append((title, ty, nodes, rects))
        return out, y

    def _relayout(self):
        _, h = self._place(self.width() or 520)
        self.setMinimumHeight(int(h))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._relayout()

    def paintEvent(self, ev):
        from PyQt6.QtCore import QPointF, QRectF
        from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(BED))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#131f23"))
        for gx in range(10, self.width(), 18):
            for gy in range(10, self.height(), 18):
                p.drawEllipse(QPointF(gx, gy), 0.9, 0.9)
        placed, _ = self._place(self.width())
        f_lane = QFont(self.font())
        f_lane.setPointSizeF(8.5)
        f_lane.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 112)
        f_name = QFont(self.font())
        f_name.setPointSizeF(10)
        f_name.setWeight(QFont.Weight.DemiBold)
        f_sub = QFont(self.font())
        f_sub.setPointSizeF(8.5)
        f_mono = QFont("monospace")
        f_mono.setPointSizeF(8.5)
        f_mono.setWeight(QFont.Weight.Bold)
        for title, ty, nodes, rects in placed:
            p.setFont(f_lane)
            p.setPen(QColor(LABEL))
            p.drawText(QRectF(self.MARGIN, ty, self.width() - 2 * self.MARGIN, self.LANE_H - 8),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, title.upper())
            pen = QPen(QColor("#3f4e4f"))
            pen.setWidthF(1.6)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for a, b in zip(rects, rects[1:]):
                s0 = QPointF(a.right(), a.center().y())
                e0 = QPointF(b.left(), b.center().y())
                path = QPainterPath(s0)
                if e0.x() > s0.x():
                    dx = (e0.x() - s0.x()) * 0.5
                    path.cubicTo(QPointF(s0.x() + dx, s0.y()), QPointF(e0.x() - dx, e0.y()), e0)
                else:
                    mid = (a.bottom() + b.top()) / 2
                    k = self.TURN
                    path.cubicTo(QPointF(s0.x() + k, s0.y()), QPointF(s0.x() + k, mid), QPointF(s0.x() - 4, mid))
                    path.lineTo(QPointF(e0.x() + 4, mid))
                    path.cubicTo(QPointF(e0.x() - k, mid), QPointF(e0.x() - k, e0.y()), e0)
                p.drawPath(path)
            for (name, sub, status, idx), r in zip(nodes, rects):
                fam = _family(name)
                tint = QColor(_TINT[fam])
                p.setPen(QPen(QColor("#2a4049"), 1))
                p.setBrush(QColor("#0e171a"))
                p.drawRoundedRect(r, 10, 10)
                tile = QRectF(r.left() + 11, r.top() + (r.height() - 32) / 2, 32, 32)
                bg = QColor(tint)
                bg.setAlpha(34)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg)
                p.drawRoundedRect(tile, 8, 8)
                self._mark(p, fam, tile, tint, f_mono)
                tx = tile.right() + 10
                tw = r.right() - tx - (22 if (status or idx) else 10)
                p.setFont(f_name)
                p.setPen(QColor(INK))
                fm = p.fontMetrics()
                p.drawText(QRectF(tx, r.top() + 9, tw, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(name, Qt.TextElideMode.ElideRight, int(tw)))
                if sub:
                    p.setFont(f_sub)
                    p.setPen(QColor(LABEL))
                    fm = p.fontMetrics()
                    p.drawText(QRectF(tx, r.top() + 29, tw, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                               fm.elidedText(sub, Qt.TextElideMode.ElideRight, int(tw)))
                if status:
                    col = {"done": DONE, "failed": FAILED, "doing": DOING}.get(status)
                    c = QPointF(r.right() - 13, r.top() + 13)
                    if col:
                        halo = QColor(col)
                        halo.setAlpha(50)
                        p.setBrush(halo)
                        p.setPen(Qt.PenStyle.NoPen)
                        p.drawEllipse(c, 6.5, 6.5)
                        p.setBrush(QColor(col))
                        p.drawEllipse(c, 3.5, 3.5)
                    else:
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.setPen(QPen(QColor(STAMP), 1.2))
                        p.drawEllipse(c, 3.5, 3.5)
                elif idx:
                    p.setFont(f_sub)
                    p.setPen(QColor(STAMP))
                    p.drawText(QRectF(r.right() - 26, r.top() + 5, 20, 16),
                               Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(idx))
                p.setPen(QPen(QColor("#3f4e4f"), 1.2))
                p.setBrush(QColor(BED))
                for px in (r.left(), r.right()):
                    p.drawEllipse(QPointF(px, r.center().y()), 4, 4)
        p.end()

    @staticmethod
    def _mark(p, fam, tile, tint, f_mono):
        from PyQt6.QtCore import QPointF, QRectF
        from PyQt6.QtGui import QPainterPath, QPen
        pen = QPen(tint, 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = tile.center().x(), tile.center().y()
        if fam == "terminal":
            p.setFont(f_mono)
            p.drawText(tile, Qt.AlignmentFlag.AlignCenter, ">_")
        elif fam == "file":
            path = QPainterPath(QPointF(cx - 6, cy - 8))
            path.lineTo(QPointF(cx + 2, cy - 8))
            path.lineTo(QPointF(cx + 6, cy - 4))
            path.lineTo(QPointF(cx + 6, cy + 8))
            path.lineTo(QPointF(cx - 6, cy + 8))
            path.closeSubpath()
            p.drawPath(path)
            p.drawLine(QPointF(cx - 3, cy), QPointF(cx + 3, cy))
            p.drawLine(QPointF(cx - 3, cy + 4), QPointF(cx + 3, cy + 4))
        elif fam == "search":
            p.drawEllipse(QPointF(cx - 2, cy - 2), 5.5, 5.5)
            p.drawLine(QPointF(cx + 2.2, cy + 2.2), QPointF(cx + 7, cy + 7))
        elif fam == "web":
            p.drawEllipse(QPointF(cx, cy), 7.5, 7.5)
            p.drawEllipse(QRectF(cx - 3.2, cy - 7.5, 6.4, 15))
            p.drawLine(QPointF(cx - 7.5, cy), QPointF(cx + 7.5, cy))
        else:
            p.drawEllipse(QPointF(cx, cy), 6, 6)
            p.setBrush(tint)
            p.drawEllipse(QPointF(cx, cy), 2, 2)


class TurnView(QWidget):

    closed = pyqtSignal()
    full_toggled = pyqtSignal()
    save_chain = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("turnView")
        self.setMinimumWidth(300)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"#turnView {{ background:{PANEL}; }}")
        self._rid = 0
        self._shown = 0
        self._tool_lines = 0
        self._rounds = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 12, 10)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.heading = QLabel("")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setStyleSheet(f"color:{INK}; font-size:13px; font-weight:600;")
        self.full_button = QToolButton()
        self.close_button = QToolButton()
        for btn, glyph, tip, sig in ((self.full_button, "⤢", t("tu.full_tip"), self.full_toggled),
                                     (self.close_button, "✕", t("tu.hide"), self.closed)):
            btn.setText(glyph)
            btn.setAutoRaise(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setStyleSheet(
                f"QToolButton {{ color:{LABEL}; border:none; font-size:13px; padding:2px 6px; }} "
                f"QToolButton:hover {{ color:{INK}; }}")
            btn.clicked.connect(sig.emit)
        head.addWidget(self.heading, 1)
        self.route_button = QToolButton()
        self.route_button.setText(t("tu.route_button"))
        self.route_button.setCheckable(True)
        self.route_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.route_button.setToolTip(t("tu.route_tip"))
        self.route_button.setStyleSheet(
            f"QToolButton {{ color:{LABEL}; border:1px solid {LINE}; border-radius:8px; "
            f"font-size:12px; padding:2px 8px; }} QToolButton:hover {{ color:{INK}; }} "
            f"QToolButton:checked {{ color:{INK}; background:{BOX}; }}")
        self.route_button.toggled.connect(self._route_view)
        self.route_button.setVisible(False)
        head.addWidget(self.route_button)
        head.addWidget(self.full_button)
        head.addWidget(self.close_button)
        lay.addLayout(head)
        self.route = QWidget()
        rl = QVBoxLayout(self.route)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        self.route_canvas = RouteCanvas()
        self.route_scroll = QScrollArea()
        self.route_scroll.setWidget(self.route_canvas)
        self.route_scroll.setWidgetResizable(True)
        self.route_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.route_scroll.setStyleSheet(f"QScrollArea{{background:{BED};border:1px solid {LINE};border-radius:8px;}}")
        rl.addWidget(self.route_scroll, 1)
        keep = QHBoxLayout()
        keep.setSpacing(6)
        self.keep_line = QLabel("")
        self.keep_line.setStyleSheet(f"color:{LABEL}; font-size:12px;")
        self.keep_line.setWordWrap(True)
        keep.addWidget(self.keep_line, 1)
        self.keep_buttons = {}
        for kind, key in (("skill", "tu.keep_skill"), ("lesson", "tu.keep_lesson")):
            b = QToolButton()
            b.setText(t(key))
            b.setObjectName(f"keep_{kind}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                f"QToolButton {{ color:{INK}; background:{BOX}; border:1px solid {LINE}; "
                f"border-radius:8px; padding:3px 10px; font-size:12px; }} "
                f"QToolButton:hover {{ border-color:{LABEL}; }} "
                f"QToolButton:disabled {{ color:{STAMP}; }}")
            b.clicked.connect(lambda _=False, k=kind: self.save_chain.emit(k))
            keep.addWidget(b)
            self.keep_buttons[kind] = b
        rl.addLayout(keep)
        self.route.setVisible(False)
        lay.addWidget(self.route, 1)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(8)
        self.split.setStyleSheet(f"QSplitter::handle {{ background:{PANEL}; }}")
        self.reasoning = _Pane(t("tu.reasoning"), t("tu.reasoning_none"), mono=False)
        self.tools = _Pane(t("tu.card_title", n=0), t("tu.tools_none"), mono=True)
        self.split.addWidget(self.reasoning)
        self.split.addWidget(self.tools)
        self.split.setStretchFactor(0, 2)
        self.split.setStretchFactor(1, 3)
        lay.addWidget(self.split, 1)

    def sizeHint(self):
        return QSize(520, 520)

    def rid(self):
        return self._rid

    def set_full(self, on):
        self.full_button.setText("⤡" if on else "⤢")
        self.full_button.setToolTip(t("tu.panel_tip") if on else t("tu.full_tip"))

    def lines_shown(self):
        return self._shown

    def show_turn(self, rid, rec, heading):
        if int(rid) != self._rid:
            self.route_button.setChecked(False)
        self._rid = int(rid)
        self._shown = 0
        self._tool_lines = 0
        self._rounds = 0
        self.reasoning.clear()
        self.tools.clear()
        self.follow(rec, heading)
        if rec.get("done"):
            for pane in (self.reasoning, self.tools):
                pane.text.moveCursor(QTextCursor.MoveOperation.Start)
                pane.text.verticalScrollBar().setValue(0)

    def follow(self, rec, heading):
        lines = list(rec.get("lines") or [])
        for ts, kind, text in lines[self._shown:]:
            self._add(ts, kind, text)
        self._shown = len(lines)
        self.heading.setText(heading)
        self._paint_route(rec)
        self.tools.title.setText(t("tu.card_title", n=self._tool_lines).upper())

    def _route_view(self, on):
        self.route.setVisible(bool(on))
        self.split.setVisible(not on)

    def _paint_route(self, rec):
        route, chain = rec.get("route") or [], rec.get("chain") or []
        self.route_button.setVisible(bool(route or chain))
        if not (route or chain):
            self.route_button.setChecked(False)
            return
        self.route_canvas.set_route(route, chain)
        for b in self.keep_buttons.values():
            b.setVisible(bool(chain))
        if chain and not self.keep_line.property("busy"):
            self.keep_line.setText(t("tu.keep_hint"))
        elif not chain:
            self.keep_line.setText("")

    def set_saving(self, kind):
        self.keep_line.setProperty("busy", True)
        self.keep_line.setText(t("tu.keep_saving"))
        for b in self.keep_buttons.values():
            b.setEnabled(False)

    def set_saved(self, kind, ok, error=""):
        self.keep_line.setProperty("busy", False)
        self.keep_line.setText(t("tu.keep_saved") if ok else t("tu.keep_failed", e=error or "?"))
        for b in self.keep_buttons.values():
            b.setEnabled(True)

    def _add(self, ts, kind, text):
        stamp = f'<span style="color:{STAMP}">[{_h.escape(str(ts))}]</span> '
        kind = str(kind)
        if kind.startswith("thought"):
            try:
                n = int(kind.split("/", 1)[1])
            except (IndexError, ValueError):
                n = len(str(text))
            self._rounds += 1
            label = _h.escape(t("tu.think", n=n))
            if not text:
                self.reasoning.add(f'{stamp}<span style="color:{LABEL}">{label}'
                                   f'{_h.escape(t("tu.think_gone"))}</span>')
                return
            self.reasoning.add(f'{stamp}<span style="color:{LABEL}">{label}</span>')
            self.reasoning.add(f'<span style="color:{INK};white-space:pre-wrap">'
                               f'{_h.escape(str(text)).replace(chr(10), "<br>")}</span><br>')
            return
        self._tool_lines += 1
        col = ERROR if kind == "error" else INK
        self.tools.add(f'{stamp}<span style="color:{col};white-space:pre-wrap">'
                       f'{_h.escape(str(text)).replace(chr(10), "<br>")}</span>')
