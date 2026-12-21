import html as _h

import requests
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                             QPushButton, QScrollArea, QVBoxLayout, QWidget)

from hoplita_i18n import t

_BG = "#0b1214"
_INK = "#f2e8d5"
_TEXT = "#e6edf7"
_MUTED = "#a9b6b5"
_KIND_COLOR = {"lesson": "#eecb88", "skill": "#34d399", "bug": "#f87171",
               "model": "#fbbf24"}
_CARD = ("#revcard{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,"
         "stop:0 #131f23, stop:1 #0b1214);border:1px solid #1d2f36;"
         "border-radius:12px;}")
_BTN = ("QPushButton{background:#0b1214;border:1px solid #1d2f36;border-radius:8px;"
        "padding:6px 14px;color:%s;}"
        "QPushButton:hover{border-color:%s;color:#f4f7fc;}")


def _mcp(w, path, body=None, timeout=30):
    url = f"{w._mcp_url}{path}"
    try:
        r = (requests.get(url, timeout=timeout) if body is None
             else requests.post(url, json=body, timeout=timeout))
        return r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


def _label(text, color=_TEXT, size=12, bold=False, rich=False):
    lb = QLabel(text)
    lb.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    lb.setWordWrap(True)
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lb.setStyleSheet(f"QLabel{{color:{color};font-size:{size}px;"
                     f"{'font-weight:600;' if bold else ''}"
                     "background:transparent;border:none;}")
    return lb


def _button(text, accent="#eecb88", ink=_TEXT):
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(_BTN % (ink, accent))
    return b



def ask_note(w, title):
    dlg = QDialog(w)
    dlg.setWindowTitle(t("review.mark_title"))
    dlg.setStyleSheet(f"QDialog{{background:{_BG};}}")
    dlg.resize(480, 300)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(18, 16, 18, 14)
    lay.setSpacing(10)
    lay.addWidget(_label(t("review.mark_title"), _INK, 16, True))
    if title:
        lay.addWidget(_label(title, _MUTED, 12))
    lay.addWidget(_label(t("review.mark_hint")))
    note = QPlainTextEdit()
    note.setPlaceholderText(t("review.note_placeholder"))
    note.setStyleSheet("QPlainTextEdit{background:#0b1214;border:1px solid #1d2f36;"
                       f"border-radius:8px;color:{_TEXT};padding:6px;}}")
    lay.addWidget(note, 1)
    now = QCheckBox(t("review.now"))
    now.setStyleSheet(f"QCheckBox{{color:{_TEXT};}}")
    lay.addWidget(now)
    row = QHBoxLayout()
    row.addStretch()
    cancel = _button(t("btn.cancel"), ink=_MUTED)
    ok = _button(t("review.queue_it"), "#eecb88")
    row.addWidget(cancel)
    row.addWidget(ok)
    lay.addLayout(row)
    cancel.clicked.connect(dlg.reject)
    ok.clicked.connect(dlg.accept)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return note.toPlainText().strip(), now.isChecked()


def _queued(w, res, now, where_tab=None):
    if not isinstance(res, dict) or not res.get("ok"):
        err = (res or {}).get("error", "?") if isinstance(res, dict) else "?"
        w.add_message(t("review.mark_fail", err=err), "system")
        return
    if now:
        r2 = _mcp(w, "/review/now", {"item": res.get("id", "")})
        if not r2.get("started"):
            w.add_message(t("review.now_fail", err=r2.get("error", "?")), "system")
            return
        w.add_message(t("review.started"), "system")
    else:
        w.add_message(t("review.queued"), "system")


def mark_tab(w, tab_id):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or not any(m.get("role") == "user" for m in ctx.history or []):
        w.add_message(t("review.nothing"), "system")
        return
    got = ask_note(w, getattr(ctx, "title", "") or "")
    if got is None:
        return
    note, now = got
    sid = getattr(ctx, "session_uuid", None)
    hist = [m for m in ctx.history if isinstance(m, dict)]
    title = getattr(ctx, "title", "") or ""

    def work():
        if sid:
            return _mcp(w, "/review/mark", {"uuid": sid, "on": True, "note": note})
        return _mcp(w, "/review/conversation",
                    {"messages": hist, "note": note, "title": title})
    w._bg(work, lambda res: _queued(w, res, now))


def mark_session(w, uuid, title, on, done=None):
    if on:
        got = ask_note(w, title)
        if got is None:
            return
        note, now = got
    else:
        note, now = "", False

    def work():
        return _mcp(w, "/review/mark", {"uuid": uuid, "on": bool(on), "note": note})

    def fin(res):
        if on:
            _queued(w, res, now)
        if done:
            done()
    w._bg(work, fin)


def thumbs_down(w, messages, note, title="", session=""):
    msgs = [m for m in messages or [] if isinstance(m, dict)]
    if not msgs:
        return
    w._bg(lambda: _mcp(w, "/review/turn", {"messages": msgs, "note": note or "",
                                           "title": title or "",
                                           "session": session or ""}))



_KIND_KEY = {"lesson": "review.kind_lesson", "skill": "review.kind_skill",
             "bug": "review.kind_bug", "model": "review.kind_model"}
_STATE_KEY = {"asks": "review.state_asks",
              "queued": "review.state_queued", "reviewing": "review.state_reviewing",
              "done": "review.state_done", "failed": "review.state_failed"}
_STAGE_KEY = {"starting": "review.stage_reading", "reading": "review.stage_reading",
              "diagnosing": "review.stage_diagnosing",
              "rehearsing": "review.stage_rehearsing"}


def _check_line(check):
    st = (check or {}).get("state", "")
    if st == "better" and "calls_standard" in check:
        return t("review.check_steps", std=str(check.get("calls_standard", 0)),
                 cand=str(check.get("calls_candidate", 0))), "#34d399"
    if st == "better":
        return t("review.check_better", std=f"{check.get('standard', 0):.2f}",
                 cand=f"{check.get('candidate', 0):.2f}"), "#34d399"
    if st == "unverified":
        return t("review.check_unverified", why=check.get("why") or "?"), "#fbbf24"
    if st == "not_applicable":
        return t("review.check_na"), _MUTED
    return "", _MUTED


def _attempts_html(check):
    out = []
    for key, head in (("standard_attempt", t("review.without_fix")),
                      ("candidate_attempt", t("review.with_fix"))):
        a = (check or {}).get(key) or {}
        if not a:
            continue
        rows = [f"<b>{_h.escape(head)}</b>"]
        if a.get("ran"):
            rows.append(_h.escape(t("review.read")) + " " + _h.escape("; ".join(a["ran"][:8])))
        if a.get("would"):
            rows.append(_h.escape(t("review.would")) + " " + _h.escape("; ".join(a["would"][:8])))
        rows.append(_h.escape(t("review.answer")) + " " + _h.escape((a.get("reply") or "—")[:900]))
        out.append("<br>".join(rows))
    return "<br><br>".join(out)


class ReviewPanel(QWidget):
    def __init__(self, w, parent=None):
        super().__init__(parent)
        self.w = w
        self.setObjectName("reviewpanel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 6, 0, 0)
        outer.setSpacing(8)
        outer.addWidget(_label(t("review.tray_title"), _INK, 14, True))
        outer.addWidget(_label(t("review.tray_hint")))
        self.queue_line = _label("", _MUTED, 12)
        qrow = QHBoxLayout()
        qrow.addWidget(self.queue_line, 1)
        self.now_btn = _button(t("review.now_btn"), "#eecb88")
        self.now_btn.clicked.connect(self._now)
        qrow.addWidget(self.now_btn)
        outer.addLayout(qrow)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{border:none;background:transparent;}")
        self.inner = QWidget()
        self.inner.setStyleSheet("background:transparent;")
        self.list = QVBoxLayout(self.inner)
        self.list.setSpacing(10)
        self.list.setContentsMargins(0, 0, 6, 0)
        scroll.setWidget(self.inner)
        outer.addWidget(scroll, 1)
        self.timer = QTimer(self)
        self.timer.setInterval(4000)
        self.timer.timeout.connect(self.refresh)
        self.refresh()

    def refresh(self):
        def work():
            return (_mcp(self.w, "/review/status"), _mcp(self.w, "/review/proposals"),
                    _mcp(self.w, "/review/items"))
        self.w._bg(work, self._fill)

    def _fill(self, got):
        try:
            st, props, its = got
        except Exception:
            return
        while self.list.count():
            it = self.list.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        busy = (st or {}).get("busy") if isinstance(st, dict) else None
        counts = (st or {}).get("counts") or {} if isinstance(st, dict) else {}
        parts = [t("review.queue_counts", queued=counts.get("queued", 0),
                   done=counts.get("done", 0))]
        if busy:
            parts.append(t(_STAGE_KEY.get(busy.get("stage"), "review.stage_reading")))
        elif isinstance(st, dict) and st.get("enabled"):
            parts.append(t("review.idle_after", n=st.get("quiet_minutes", 2)))
        self.queue_line.setText(" · ".join(parts))
        self.now_btn.setEnabled(not busy and counts.get("queued", 0) > 0)
        if busy:
            self.timer.start()
        else:
            self.timer.stop()
        props = (props or {}).get("proposals") or [] if isinstance(props, dict) else []
        if not props:
            self.list.addWidget(_label(t("review.no_proposals"), _MUTED, 12))
        for p in props:
            self.list.addWidget(self._card(p))
        its = (its or {}).get("items") or [] if isinstance(its, dict) else []
        if its:
            self.list.addWidget(_label(t("review.queue_head").upper(), _TEXT, 11, True))
            for it in its[:40]:
                self.list.addWidget(self._item_row(it))
        self.list.addStretch()

    def _card(self, p):
        card = QWidget()
        card.setObjectName("revcard")
        card.setStyleSheet(_CARD)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(5)
        kind = p.get("kind", "")
        head = QHBoxLayout()
        chip = _label(t(_KIND_KEY.get(kind, "review.kind_lesson")),
                      _KIND_COLOR.get(kind, _TEXT), 11, True)
        head.addWidget(chip)
        head.addWidget(_label(p.get("title") or t("sess.untitled"), _MUTED, 11), 1)
        lay.addLayout(head)
        _det = p.get("detour") or None
        _kept = p.get("saved_route") or None
        lay.addWidget(_label(t("review.detour_what", calls=str(_det.get("calls", 0)),
                               sterile=str(_det.get("sterile", 0))) if _det
                             else t("review.saved_what", route=" → ".join(_kept)) if _kept
                             else p.get("what", ""), _INK, 14, True))
        if _det and _det.get("why"):
            lay.addWidget(_label(t("review.qa_said", w=_det["why"]), _TEXT, 12))
        if p.get("quote"):
            lay.addWidget(_label(t("review.your_words", q=p["quote"]), _TEXT, 12))
        if p.get("cause"):
            lay.addWidget(_label(t("review.cause", c=p["cause"]), _TEXT, 12))
        fix = p.get("fix") or {}
        if kind == "lesson":
            lay.addWidget(_label(t("review.fix_lesson", x=fix.get("text", "")), _INK, 13))
        elif kind == "skill":
            lay.addWidget(_label(t("review.fix_skill", x=fix.get("title", "")), _INK, 13))
            body = _label(fix.get("content", ""), _TEXT, 12)
            body.setVisible(False)
            more = _button(t("review.show_skill"), ink=_MUTED)
            more.clicked.connect(lambda _=False, b=body: b.setVisible(not b.isVisible()))
            lay.addWidget(more, 0, Qt.AlignmentFlag.AlignLeft)
            lay.addWidget(body)
        elif fix.get("report"):
            lay.addWidget(_label(fix["report"], _INK, 13))
        line, color = _check_line(p.get("check"))
        if line:
            lay.addWidget(_label(line, color, 12))
        detail_html = _attempts_html(p.get("check"))
        if detail_html:
            det = _label(detail_html, _TEXT, 11, rich=True)
            det.setVisible(False)
            show = _button(t("review.show_attempts"), ink=_MUTED)
            show.clicked.connect(lambda _=False, d=det: d.setVisible(not d.isVisible()))
            lay.addWidget(show, 0, Qt.AlignmentFlag.AlignLeft)
            lay.addWidget(det)
        acts = QHBoxLayout()
        acts.addStretch()
        dismiss = _button(t("review.dismiss"), "#ef4444", _MUTED)
        dismiss.clicked.connect(lambda _=False, x=p: self._decide(x, "dismiss"))
        acts.addWidget(dismiss)
        apply_ = _button(t("review.apply") if kind in ("lesson", "skill")
                         else t("review.seen"), _KIND_COLOR.get(kind, "#eecb88"))
        apply_.setObjectName("revapply")
        apply_.clicked.connect(lambda _=False, x=p: self._decide(x, "apply"))
        acts.addWidget(apply_)
        lay.addLayout(acts)
        return card

    def _item_row(self, it):
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(2, 0, 2, 0)
        st = it.get("state", "")
        fs = it.get("findings") or []
        name = it.get('title') or t('sess.untitled')
        if any(f.get("saved_route") for f in fs):
            name = t("review.kept_row", title=name)
        elif it.get("detour"):
            name = t("review.detour_row", title=name)
        elif it.get("kind") == "turn":
            name = t("review.rated_reply", title=name)
        text = f"{name} — {t(_STATE_KEY.get(st, 'review.state_queued'))}"
        if st == "done":
            kept = sum(1 for f in fs if f.get("state") != "dropped")
            dropped = sum(1 for f in fs if f.get("state") == "dropped")
            text += " · " + t("review.done_counts", kept=kept, dropped=dropped)
        if st == "failed" and it.get("error"):
            text += f" · {it['error']}"
        lay.addWidget(_label(text, _TEXT if st != "failed" else "#f87171", 12), 1)
        if st == "asks":
            ok = _button(t("review.approve"), "#eecb88")
            ok.setObjectName("revapprove")
            ok.setToolTip(t("review.approve_tip"))
            ok.clicked.connect(lambda _=False, i=it.get("uuid"): self._approve(i))
            lay.addWidget(ok)
        if st in ("asks", "queued", "failed", "done"):
            rm = _button("✕", "#ef4444", _MUTED)
            rm.setToolTip(t("review.remove"))
            rm.setFixedWidth(34)
            rm.clicked.connect(lambda _=False, i=it.get("uuid"): self._remove(i))
            lay.addWidget(rm)
        return row

    def _decide(self, p, action):
        def work():
            return _mcp(self.w, "/review/decide",
                        {"item": p["item"], "finding": p["id"], "action": action})

        def fin(res):
            if isinstance(res, dict) and not res.get("ok"):
                self.w.add_message(t("review.decide_fail", err=res.get("error", "?")),
                                   "system")
            self.refresh()
            _att = getattr(self.w, "_attention_poll", None)
            if _att:
                _att()
        self.w._bg(work, fin)

    def _approve(self, item_id):
        def fin(_r):
            self.refresh()
            _att = getattr(self.w, "_attention_poll", None)
            if _att:
                _att()
        self.w._bg(lambda: _mcp(self.w, "/review/approve", {"item": item_id}), fin)

    def _remove(self, item_id):
        self.w._bg(lambda: _mcp(self.w, "/review/remove", {"item": item_id}),
                   lambda _r: self.refresh())

    def _now(self):
        def fin(res):
            if isinstance(res, dict) and not res.get("started"):
                self.w.add_message(t("review.now_fail", err=res.get("error", "?")), "system")
            self.refresh()
        self.w._bg(lambda: _mcp(self.w, "/review/now", {}), fin)


def open_tray(w):
    w.show_memory_proposals()
