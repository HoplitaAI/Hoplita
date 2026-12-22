from PyQt6.QtCore import QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate

import kit

TASK, DEPTH, NOTE = (Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1,
                     Qt.ItemDataRole.UserRole + 2)
STEP = 26
STATES = {"doing": kit.ACC, "review": "#8fb8ff", "done": kit.TEAL}
PRIORITY = {"high": kit.RED, "medium": kit.ACC, "low": kit.INK2}


class TaskRows(QStyledItemDelegate):
    def sizeHint(self, opt, ix):
        d = ix.data(TASK) or {}
        if d.get("kind") == "line":
            return QSize(100, 40)
        return QSize(100, 52 if (d.get("description") or "").strip() else 38)

    def paint(self, p, opt, ix):
        d = ix.data(TASK)
        if not isinstance(d, dict):
            super().paint(p, opt, ix)
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        (self._line if d.get("kind") == "line" else self._task)(p, opt, ix, d)
        p.restore()

    def _line(self, p, opt, ix, d):
        r, mid = opt.rect.adjusted(12, 6, -14, 0), Qt.AlignmentFlag.AlignVCenter
        state, title = ix.data(NOTE) or ("", ix.data())
        f = kit.font(13, 600)
        p.setFont(f)
        p.setPen(QColor(kit.INK))
        room = r.width() - 120
        text = QFontMetrics(f).elidedText(title, Qt.TextElideMode.ElideRight, room)
        p.drawText(r, mid, text)
        if state:
            x = r.left() + QFontMetrics(f).horizontalAdvance(text) + 12
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(STATES.get(d.get("state"), kit.INK2)))
            p.drawEllipse(QRectF(x, r.center().y() - 2.5, 6, 6))
            p.setFont(kit.font(12))
            p.setPen(QColor(kit.INK2))
            p.drawText(QRect(x + 12, r.top(), 140, r.height()), mid, state)

    def _task(self, p, opt, ix, d):
        r = opt.rect
        chosen = bool(opt.state & QStyle.StateFlag.State_Selected)
        if chosen or opt.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#16262b" if chosen else "#101b1f"))
            p.drawRoundedRect(QRectF(r).adjusted(4, 1, -4, -1), 8, 8)
        depth, (level, said) = ix.data(DEPTH) or 0, ix.data(NOTE) or ("medium", "")
        done = max(0, min(100, int(d.get("progress") or 0)))
        x, y, mid = r.left() + 14 + depth * STEP, r.top() + 19, Qt.AlignmentFlag.AlignVCenter
        if depth:
            p.setPen(QPen(QColor(kit.LINE3), 1.3))
            p.drawLine(x - STEP + 8, r.top(), x - STEP + 8, y)
            p.drawLine(x - STEP + 8, y, x - 5, y)
        ring = QRectF(x, y - 8, 16, 16)
        p.setPen(QPen(QColor(kit.LINE3), 2))
        p.setBrush(QColor(kit.TEAL) if done == 100 else Qt.BrushStyle.NoBrush)
        if done == 100:
            p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(ring)
        if done == 100:
            p.setPen(QPen(QColor("#0b1214"), 1.9))
            p.drawLine(int(x + 4), y, int(x + 7), y + 3)
            p.drawLine(int(x + 7), y + 3, int(x + 12), y - 3)
        elif done:
            p.setPen(QPen(QColor(kit.TEAL), 2.4))
            p.drawArc(ring, 90 * 16, int(-360 * 16 * done / 100))
        right = r.right() - 16
        p.setFont(kit.font(12))
        p.setPen(QColor(kit.INK2))
        p.drawText(QRect(right - 44, r.top(), 44, 38), mid | Qt.AlignmentFlag.AlignRight, f"{done} %")
        w = QFontMetrics(kit.font(12)).horizontalAdvance(said)
        p.setPen(QColor(PRIORITY.get(level, kit.INK2)))
        p.drawText(QRect(right - 62 - w, r.top(), w + 4, 38), mid, said)
        left = int(x + 28)
        room = right - 74 - w - left
        f = kit.font(13, 400 if done == 100 else 500)
        p.setFont(f)
        p.setPen(QColor(kit.INK2 if done == 100 else kit.INK))
        p.drawText(QRect(left, r.top(), room, 38), mid,
                   QFontMetrics(f).elidedText(str(d.get("title") or ""), Qt.TextElideMode.ElideRight, room))
        about = " ".join(str(d.get("description") or "").split())
        if about:
            f = kit.font(12)
            p.setFont(f)
            p.setPen(QColor(kit.INK2))
            room = right - left
            p.drawText(QRect(left, r.top() + 28, room, 18), mid,
                       QFontMetrics(f).elidedText(about, Qt.TextElideMode.ElideRight, room))
