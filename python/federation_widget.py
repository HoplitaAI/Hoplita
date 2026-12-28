
import json
import time
import os

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
    QListWidgetItem, QLineEdit, QComboBox, QDialog, QGroupBox,
    QMessageBox, QMenu, QDialogButtonBox, QStyledItemDelegate, QStyle,
    QTabWidget, QTextEdit, QPlainTextEdit, QCheckBox, QScrollArea,
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QSize, QRect, QPointF, QTimer
from PyQt6.QtGui import (
    QColor, QAction, QPainter, QBrush, QFont, QPainterPath, QPen,
)

from hoplita_i18n import t


class _McpWorker(QThread):
    done = pyqtSignal(object)

    def __init__(self, mcp_call, tool, args):
        super().__init__()
        self._mcp_call = mcp_call
        self.tool = tool
        self.args = args

    def run(self):
        try:
            raw = self._mcp_call(self.tool, self.args)
            if isinstance(raw, str) and raw.startswith("❌"):
                self.done.emit({"error": raw})
            else:
                self.done.emit(json.loads(raw) if isinstance(raw, str) else raw)
        except Exception as e:
            self.done.emit({"error": str(e)})


def _fmt_k(n):
    try:
        n = int(n or 0)
    except Exception:
        return str(n)
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def _size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".0 ", " ")
        n /= 1000


def plan_summary(data):
    lim = (data or {}).get("limits") or {}
    use = (data or {}).get("usage") or {}
    if (data or {}).get("error") or not (lim or use):
        return None
    rows = [("fed.plan_sync", use.get("sync_bytes"), lim.get("max_sync_bytes"), True),
            ("fed.plan_contacts", use.get("contacts"), lim.get("max_contacts"), False),
            ("fed.plan_children", use.get("children"), lim.get("max_children"), False),
            ("fed.plan_outbox", use.get("outbox_bytes"), lim.get("max_inbox_bytes"), True),
            ("fed.plan_inbox", use.get("inbox_envelopes"), lim.get("max_inbox_envelopes"), False)]
    parts, line, level = [], [], 0
    for key, u, l, size in rows:
        u = int(u or 0)
        l = int(l or 0)
        frac = (u / float(l)) if l else 0.0
        lv = 2 if frac >= 1 else 1 if frac >= 0.8 else 0
        level = max(level, lv)
        cap = (_size(l) if size else str(l)) if l else "∞"
        val = f"{_size(u) if size else u} / {cap}"
        part = f"{t(key)} <b>{val}</b>" if lv else f"{t(key)} {val}"
        parts.append(part)
        if lv or key not in ("fed.plan_outbox", "fed.plan_inbox"):
            line.append(part)
    tier = data.get("tier") or "?"
    head = t("fed.plan_tier", tier=tier)
    return (f"{head}  ·  " + "  ·  ".join(line), level, tier,
            f"{head}<br>" + "<br>".join(parts))


class _PostWorker(QThread):
    done = pyqtSignal(object)

    def __init__(self, url, body, timeout):
        super().__init__()
        self.url, self.body, self.timeout = url, body, timeout

    def run(self):
        try:
            import requests as _rq
            r = (_rq.get(self.url, timeout=self.timeout) if self.body is None
                 else _rq.post(self.url, json=self.body, timeout=self.timeout))
            self.done.emit(r.json())
        except Exception as e:
            self.done.emit({"error": str(e)})


class _PermissionsDialog(QDialog):
    RESOURCES = ("notas", "proyectos", "citas", "sesiones", "modelos")
    LEVELS = ("auto", "review", "no")

    def __init__(self, parent, contact):
        super().__init__(parent)
        self.contact = contact
        self.setWindowTitle(t("fed.perms_title"))
        self.setMinimumWidth(460)
        self.setStyleSheet("QDialog { background:#0e171a; }")
        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        who = QLabel(t("fed.perms_of", handle=contact["handle"],
                       trust=contact.get("trust_level", "")))
        who.setStyleSheet("QLabel { color:#e9efee; font-size:14px; }")
        lay.addWidget(who)

        box = QGroupBox(t("fed.perms_tree"))
        box.setStyleSheet(
            "QGroupBox { color:#a9b6b5; border:1px solid #1d2f36; border-radius:8px; "
            "margin-top:8px; padding:12px; font-weight:bold; }"
            "QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 4px; }")
        gl = QVBoxLayout(box)

        perms = contact.get("permissions") or {}
        level_labels = [t("fed.perm_auto"), t("fed.perm_review"), t("fed.perm_no")]
        self._combos = {}
        for rt in self.RESOURCES:
            row = QHBoxLayout()
            lbl = QLabel(t("fed.perm_" + rt))
            lbl.setStyleSheet("QLabel { color:#e9efee; font-weight:normal; }")
            lbl.setMinimumWidth(150)
            cmb = QComboBox()
            cmb.addItems(level_labels)
            cur = ((perms.get(rt) or {}).get("level")) or "no"
            cmb.setCurrentIndex(self.LEVELS.index(cur) if cur in self.LEVELS
                                else self.LEVELS.index("no"))
            cmb.setStyleSheet(
                "QComboBox { background:#070c0d; color:#e9efee; border:1px solid #1d2f36; "
                "border-radius:8px; padding:5px; }")
            self._combos[rt] = cmb
            row.addWidget(lbl)
            row.addWidget(cmb, 1)
            gl.addLayout(row)

        hint = QLabel(t("fed.perms_tree_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet("QLabel { color:#e6edf7; font-weight:normal; font-size:12px; }")
        gl.addWidget(hint)
        lay.addWidget(box)

        tbox = QGroupBox(t("fed.session_tools"))
        tbox.setStyleSheet(box.styleSheet())
        tl = QVBoxLayout(tbox)
        _listed = (perms.get("sesiones") or {}).get("tools")
        self._tools_listed = [x for x in _listed if x] if isinstance(_listed, list) else None
        self.only_tools = QCheckBox(t("fed.session_tools_only"))
        self.only_tools.setStyleSheet("QCheckBox { color:#e6edf7; font-weight:normal; }")
        self.only_tools.setChecked(self._tools_listed is not None)
        tl.addWidget(self.only_tools)
        th = QLabel(t("fed.session_tools_hint"))
        th.setWordWrap(True)
        th.setStyleSheet("QLabel { color:#e6edf7; font-weight:normal; font-size:12px; }")
        tl.addWidget(th)
        from tools_firewall import ToolPicker
        self.tools = ToolPicker(compact=True)
        tl.addWidget(self.tools)
        lay.addWidget(tbox, 1)
        self._load_tools()
        self.tools.setVisible(self.only_tools.isChecked())
        self.only_tools.toggled.connect(self.tools.setVisible)
        if self.only_tools.isChecked():
            self.resize(max(self.width(), 640), 720)
        self.only_tools.toggled.connect(
            lambda on: on and self.resize(max(self.width(), 640), max(self.height(), 720)))

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _load_tools(self):
        import requests as _rq
        try:
            url = self.parent()._mcp_url
        except Exception:
            url = "http://127.0.0.1:9077"
        try:
            r = _rq.get(f"{url}/firewall", timeout=5)
            fw = r.json() if r.status_code == 200 else {}
        except Exception:
            fw = {}
        allt = fw.get("all_tools") or {}
        if isinstance(allt, list):
            allt = {n: "" for n in allt}
        allt = {k: v for k, v in allt.items() if k not in set(fw.get("blocked") or ())}
        if not allt:
            self.tools.set_tools({}, set())
            self.tools.count.setText(t("tools.mcp_unavailable"))
            return
        self.tools.set_tools(allt, set(self._tools_listed or ()) & set(allt))

    def get_perms(self):
        out = {rt: {"level": self.LEVELS[c.currentIndex()]}
               for rt, c in self._combos.items()}
        if not self.only_tools.isChecked():
            out["sesiones"]["tools"] = None
        elif self.tools.has_catalog():
            out["sesiones"]["tools"] = sorted(self.tools.enabled())
        else:
            out["sesiones"]["tools"] = list(self._tools_listed or [])
        return out


def _fit_screen(dlg, width, height, min_width, min_height):
    try:
        scr = (dlg.parent().screen() if dlg.parent() is not None else None) or dlg.screen()
        g = scr.availableGeometry()
        room_w, room_h = g.width() - 24, g.height() - 64
    except Exception:
        room_w, room_h = width, height
    dlg.setMinimumSize(min(min_width, room_w), min(min_height, room_h))
    dlg.resize(min(width, room_w), min(height, room_h))


class _ChildPackDialog(QDialog):

    CAPABILITIES = (
        ("web", "child.cap_web", "child.cap_web_tip"),
        ("research", "child.cap_research", "child.cap_research_tip"),
        ("files", "child.cap_files", "child.cap_files_tip"),
        ("code", "child.cap_code", "child.cap_code_tip"),
        ("terminal", "child.cap_terminal", "child.cap_terminal_tip"),
        ("write", "child.cap_write", "child.cap_write_tip"),
    )

    def _mcp_url(self):
        try:
            return self.parent()._mcp_url
        except Exception:
            return "http://127.0.0.1:9077"

    def _load_tools(self, pack):
        import requests as _rq
        try:
            r = _rq.get(f"{self._mcp_url()}/firewall", timeout=5)
            fw = r.json() if r.status_code == 200 else {}
        except Exception:
            fw = {}
        allt = fw.get("all_tools") or {}
        if isinstance(allt, list):
            allt = {n: "" for n in allt}
        if not allt:
            self.tools.set_tools({}, set())
            self.tools.count.setText(t("tools.mcp_unavailable"))
            return
        allt = {k: v for k, v in allt.items()
                if k not in set(fw.get("blocked") or ())}
        chosen = set(pack.get("tools") or [])
        if not chosen:
            try:
                r2 = _rq.post(f"{self._mcp_url()}/child/tools_for",
                              json={"capabilities": list(
                                  pack.get("capabilities") or [])}, timeout=5)
                chosen = set((r2.json() or {}).get("tools") or [])
            except Exception:
                chosen = set()
        self.tools.set_tools(allt, chosen & set(allt))

    def _preset_changed(self, _on=False):
        if getattr(self, "_loading_preset", False) or not hasattr(self, "tools"):
            return
        self._loading_preset = True
        try:
            self._load_tools({"capabilities": [c for c, cb in self.caps.items()
                                               if cb.isChecked()]})
        finally:
            self._loading_preset = False

    def __init__(self, parent, pack, folders, models, projects=(), nodes=()):
        super().__init__(parent)
        self.setWindowTitle(t("child.edit_title", name=pack.get("handle")
                              or pack.get("name", "")))
        self.setStyleSheet("QDialog { background:#0e171a; }")
        _LBL = "QLabel { color:#e9efee; font-weight:normal; }"
        _IN = ("background:#070c0d; color:#e9efee; border:1px solid #1d2f36; "
               "border-radius:8px; padding:6px;")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        _scroll = QScrollArea()
        _scroll.setWidgetResizable(True)
        _scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        _scroll.setStyleSheet("QScrollArea { border:0; background:transparent; }")
        _body = QWidget()
        _body.setObjectName("childBody")
        _body.setStyleSheet("QWidget#childBody { background:transparent; }")
        _scroll.setWidget(_body)
        outer.addWidget(_scroll, 1)
        lay = QVBoxLayout(_body)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(10)

        head = QLabel(t("child.edit_hint"))
        head.setWordWrap(True)
        head.setStyleSheet("QLabel { color:#e6edf7; font-size:12px; }")
        lay.addWidget(head)

        row = QHBoxLayout()
        av = QLabel(t("child.avatar"))
        av.setStyleSheet(_LBL)
        self.avatar = QLineEdit((pack.get("avatar") or "").strip())
        self.avatar.setMaxLength(4)
        self.avatar.setFixedWidth(70)
        self.avatar.setStyleSheet(f"QLineEdit {{ {_IN} }}")
        ml = QLabel(t("child.model"))
        ml.setStyleSheet(_LBL)
        self.model = QComboBox()
        self.model.setStyleSheet(f"QComboBox {{ {_IN} }}")
        self.model.addItem(t("child.model_inherit"), "")
        for m in models:
            self.model.addItem(m, m)
        cur = (pack.get("model") or "").strip()
        if cur and self.model.findData(cur) < 0:
            self.model.addItem(t("child.model_missing", name=cur), cur)
        self.model.setCurrentIndex(max(0, self.model.findData(cur)))
        row.addWidget(av); row.addWidget(self.avatar)
        row.addSpacing(12)
        row.addWidget(ml); row.addWidget(self.model, 1)
        lay.addLayout(row)

        nrow = QHBoxLayout()
        nl = QLabel(t("child.node"))
        nl.setStyleSheet(_LBL)
        self.node = QComboBox()
        self.node.setStyleSheet(f"QComboBox {{ {_IN} }}")
        self.node.addItem(t("child.node_here"), "")
        _cur_node = (pack.get("node") or "").strip()
        for h in nodes:
            self.node.addItem(f"🖥 {h}", h)
        if _cur_node and self.node.findData(_cur_node) < 0:
            self.node.addItem(t("child.model_missing", name=_cur_node), _cur_node)
        self.node.setCurrentIndex(max(0, self.node.findData(_cur_node)))
        nrow.addWidget(nl)
        nrow.addWidget(self.node, 1)
        lay.addLayout(nrow)

        rl = QLabel(t("child.role"))
        rl.setStyleSheet(_LBL)
        lay.addWidget(rl)
        self.role = QTextEdit(pack.get("role") or "")
        self.role.setStyleSheet(f"QTextEdit {{ {_IN} }}")
        self.role.setMinimumHeight(150)
        lay.addWidget(self.role)

        cap_box = QGroupBox(t("child.capabilities"))
        cap_box.setStyleSheet(
            "QGroupBox { color:#a9b6b5; border:1px solid #1d2f36; "
            "border-radius:8px; margin-top:8px; padding:10px; font-weight:bold; }"
            "QGroupBox::title { subcontrol-origin:margin; left:10px; padding:0 4px; }")
        cg = QHBoxLayout(cap_box)
        cg.setSpacing(16)
        have = set(pack.get("capabilities") or [])
        self.caps = {}
        for c, _label, _tip in self.CAPABILITIES:
            cb = QCheckBox(t(_label))
            cb.setChecked(c in have)
            cb.setStyleSheet("QCheckBox { color:#e9efee; }")
            cb.setToolTip(t(_tip))
            cb.toggled.connect(self._preset_changed)
            self.caps[c] = cb
            cg.addWidget(cb)
        _pre = QLabel(t("child.caps_are_a_preset"))
        _pre.setWordWrap(True)
        _pre.setStyleSheet("color:#e6edf7; font-size:12px;")
        cg.addWidget(_pre, 1)
        lay.addWidget(cap_box)

        fw_box = QGroupBox(t("child.tools_title"))
        fw_box.setStyleSheet(cap_box.styleSheet())
        fl = QVBoxLayout(fw_box)
        _fh = QLabel(t("child.tools_hint"))
        _fh.setWordWrap(True)
        _fh.setStyleSheet("color:#e6edf7; font-size:12px;")
        fl.addWidget(_fh)
        from tools_firewall import ToolPicker
        self._orig_tools = [x for x in (pack.get("tools") or []) if x]
        self.tools = ToolPicker(compact=True)
        fl.addWidget(self.tools)
        lay.addWidget(fw_box, 1)
        self._load_tools(pack)

        sc_box = QGroupBox(t("child.scope"))
        sc_box.setStyleSheet(cap_box.styleSheet())
        sg = QVBoxLayout(sc_box)
        hint = QLabel(t("child.scope_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet("QLabel { color:#e6edf7; font-weight:normal; font-size:12px; }")
        sg.addWidget(hint)
        inner = QWidget()
        iv = QVBoxLayout(inner)
        iv.setContentsMargins(0, 0, 0, 0)
        chosen = set(pack.get("notes_folders") or [])
        self.folders = {}
        for f in sorted(set(folders) | chosen, key=str.lower):
            cb = QCheckBox(f if f in folders else t("child.folder_gone", name=f))
            cb.setChecked(f in chosen)
            cb.setStyleSheet("QCheckBox { color:#e9efee; }")
            self.folders[f] = cb
            iv.addWidget(cb)
        if not self.folders:
            none = QLabel(t("child.scope_no_folders"))
            none.setStyleSheet("QLabel { color:#8a9898; font-weight:normal; }")
            iv.addWidget(none)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        area.setMaximumHeight(130)
        area.setStyleSheet("QScrollArea { border:0; }")
        sg.addWidget(area)

        pchosen = set(pack.get("projects") or [])
        self.projects = {}
        if projects or pchosen:
            pl = QLabel(t("child.projects"))
            pl.setStyleSheet("QLabel { color:#a9b6b5; font-weight:normal; "
                             "font-size:12px; }")
            pl.setWordWrap(True)
            sg.addWidget(pl)
            pin = QWidget()
            pv = QVBoxLayout(pin)
            pv.setContentsMargins(0, 0, 0, 0)
            for pr in sorted(set(projects) | pchosen, key=str.lower):
                cb = QCheckBox(pr if pr in projects
                               else t("child.folder_gone", name=pr))
                cb.setChecked(pr in pchosen)
                cb.setStyleSheet("QCheckBox { color:#e9efee; }")
                self.projects[pr] = cb
                pv.addWidget(cb)
            parea = QScrollArea()
            parea.setWidgetResizable(True)
            parea.setWidget(pin)
            parea.setMaximumHeight(110)
            parea.setStyleSheet("QScrollArea { border:0; }")
            sg.addWidget(parea)

        srow = QHBoxLayout()
        skl = QLabel(t("child.skills_folder"))
        skl.setStyleSheet(_LBL)
        self.skills = QComboBox()
        self.skills.setStyleSheet(f"QComboBox {{ {_IN} }}")
        self.skills.addItem(t("child.skills_default"), "")
        for f in sorted(folders, key=str.lower):
            self.skills.addItem(f, f)
        _sk = (pack.get("skills_folder") or "").strip()
        if _sk and self.skills.findData(_sk) < 0:
            self.skills.addItem(t("child.folder_gone", name=_sk), _sk)
        self.skills.setCurrentIndex(max(0, self.skills.findData(_sk)))
        srow.addWidget(skl)
        srow.addWidget(self.skills, 1)
        sg.addLayout(srow)
        lay.addWidget(sc_box)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        _fit_screen(self, 940, 820, 560, 620)

    def _tools_value(self):
        if not self.tools.has_catalog():
            return sorted(self._orig_tools)
        return sorted(self.tools.enabled())

    def _caps_value(self):
        caps = [c for c, cb in self.caps.items() if cb.isChecked()]
        if self.tools.has_catalog() and not self.tools.enabled():
            return []
        return caps


    def values(self):
        return {"role": self.role.toPlainText().strip(),
                "model": self.model.currentData() or "",
                "avatar": self.avatar.text().strip(),
                "capabilities": self._caps_value(),
                "tools": self._tools_value(),
                "notes_folders": [f for f, cb in self.folders.items()
                                  if cb.isChecked()],
                "projects": [p for p, cb in self.projects.items()
                             if cb.isChecked()],
                "skills_folder": self.skills.currentData() or "",
                "node": self.node.currentData() or ""}


class _AddContactDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("fed.msg_add_title"))
        self.setMinimumWidth(380)
        self.setStyleSheet("QDialog { background:#0e171a; }")
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        self.handle = QLineEdit()
        self.handle.setPlaceholderText(t("fed.add_placeholder"))
        self.handle.setStyleSheet(
            "QLineEdit { background:#070c0d; color:#e9efee; border:1px solid #1d2f36; "
            "border-radius:8px; padding:8px; }")
        lay.addWidget(self.handle)

        trow = QHBoxLayout()
        tl = QLabel(t("fed.trust_level"))
        tl.setStyleSheet("QLabel { color:#e9efee; }")
        self.trust = QComboBox()
        self.trust.addItems(["accept", "open", "analyze"])
        self.trust.setStyleSheet(
            "QComboBox { background:#070c0d; color:#e9efee; border:1px solid #1d2f36; "
            "border-radius:8px; padding:6px; }")
        trow.addWidget(tl)
        trow.addWidget(self.trust, 1)
        lay.addLayout(trow)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        return self.handle.text().strip(), self.trust.currentText()


class _LocalChildDialog(QDialog):

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("child.add_title"))
        self.setMinimumWidth(520)
        self.setStyleSheet("QDialog { background:#0e171a; } QLabel { color:#e9efee; } "
                           "QLineEdit, QPlainTextEdit { background:#070c0d; "
                           "color:#e9efee; border:1px solid #1d2f36; "
                           "border-radius:8px; padding:7px; }")
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        intro = QLabel(t("child.add_intro"))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        lay.addWidget(QLabel(t("child.add_desc")))
        self.desc = QPlainTextEdit()
        self.desc.setPlaceholderText(t("child.add_desc_hint"))
        self.desc.setMinimumHeight(140)
        lay.addWidget(self.desc)
        lay.addWidget(QLabel(t("child.add_name_opt")))
        self.name = QLineEdit()
        lay.addWidget(self.name)
        bb = QDialogButtonBox()
        ok = bb.addButton(t("child.add_create"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        ok.clicked.connect(self._done)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _done(self):
        if not self.desc.toPlainText().strip():
            self.desc.setFocus()
            return
        self.accept()

    def values(self):
        return {"description": self.desc.toPlainText().strip(),
                "name": self.name.text().strip()}


class _BoxChildDialog(QDialog):

    _FIELD = ("QLineEdit, QComboBox { background:#070c0d; color:#e9efee; "
              "border:1px solid #1d2f36; border-radius:8px; padding:7px; }")

    def __init__(self, parent, models, gpu=None):
        super().__init__(parent)
        self.setWindowTitle(t("child.box_title"))
        self.setMinimumWidth(560)
        self.setStyleSheet("QDialog { background:#0e171a; } "
                           "QLabel, QCheckBox { color:#e9efee; } "
                           "QCheckBox:disabled { color:#8a9898; } " + self._FIELD)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        intro = QLabel(t("child.box_intro"))
        intro.setWordWrap(True)
        lay.addWidget(intro)

        lay.addWidget(QLabel(t("child.box_name")))
        self.name = QLineEdit()
        lay.addWidget(self.name)

        lay.addWidget(QLabel(t("child.box_model")))
        self.model = QComboBox()
        self.model.addItem(t("child.box_model_base"), "")
        for m in models:
            self.model.addItem(m, m)
        self.model.addItem(t("child.box_model_own"), "__own__")
        lay.addWidget(self.model)

        self.own = QWidget()
        ol = QVBoxLayout(self.own)
        ol.setContentsMargins(0, 0, 0, 0)
        self.url = QLineEdit()
        self.url.setPlaceholderText(t("child.box_url"))
        self.model_id = QLineEdit()
        self.model_id.setPlaceholderText(t("child.box_model_id"))
        self.key = QLineEdit()
        self.key.setPlaceholderText(t("child.box_key"))
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        for w in (self.url, self.model_id, self.key):
            ol.addWidget(w)
        self.own.setVisible(False)
        lay.addWidget(self.own)
        self.model.currentIndexChanged.connect(
            lambda _i: self.own.setVisible(self.model.currentData() == "__own__"))

        note = QLabel(t("child.box_key_note"))
        note.setWordWrap(True)
        note.setStyleSheet("QLabel { color:#fbbf24; }")
        lay.addWidget(note)

        self.search = QCheckBox(t("child.box_search"))
        lay.addWidget(self.search)
        self.hands = QCheckBox(t("child.box_hands"))
        self.hands.setToolTip(t("child.box_hands_tip"))
        lay.addWidget(self.hands)

        gpu = gpu or {}
        self.gpu = QCheckBox(t("child.box_gpu", gpu=", ".join(
            g.split(": ", 1)[-1] for g in gpu.get("gpus") or [])))
        self.gpu.setToolTip(t("child.box_gpu_tip"))
        self.gpu.setVisible(bool(gpu.get("has")))
        self.gpu.setEnabled(bool(gpu.get("ready")))
        lay.addWidget(self.gpu)
        rt = os.path.basename(gpu.get("runtime") or "")
        self.gpu_need = QLabel(t("child.box_gpu_need_podman") if rt == "podman"
                               else t("child.box_gpu_need_docker") if rt == "docker"
                               else t("child.box_gpu_need_runtime"))
        self.gpu_need.setWordWrap(True)
        self.gpu_need.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.gpu_need.setStyleSheet("QLabel { color:#a9b6b5; }")
        self.gpu_need.setVisible(bool(gpu.get("has")) and not gpu.get("ready"))
        lay.addWidget(self.gpu_need)

        bb = QDialogButtonBox()
        self.btn_launch = bb.addButton(t("child.box_launch"),
                                       QDialogButtonBox.ButtonRole.AcceptRole)
        self.btn_token = bb.addButton(t("child.box_token_only"),
                                      QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.launch = True
        self.hands.toggled.connect(lambda on: self.btn_launch.setEnabled(not on))
        self.btn_launch.clicked.connect(lambda: self._done(True))
        self.btn_token.clicked.connect(lambda: self._done(False))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _done(self, launch):
        if not self.name.text().strip():
            self.name.setFocus()
            return
        self.launch = launch
        self.accept()

    def values(self):
        v = {"label": self.name.text().strip(), "search": self.search.isChecked(),
             "launch": self.launch, "hands": self.hands.isChecked(),
             "gpu": self.gpu.isEnabled() and self.gpu.isChecked()}
        if self.model.currentData() == "__own__":
            v.update(base_url=self.url.text().strip(),
                     model_id=self.model_id.text().strip(),
                     api_key=self.key.text().strip())
        else:
            v["model"] = self.model.currentData() or ""
        return v


class _Http(QThread):
    done = pyqtSignal(object)

    def __init__(self, method, url, json_body=None, params=None, timeout=120):
        super().__init__()
        self.method, self.url = method, url
        self.json_body, self.params, self.timeout = json_body, params, timeout

    def run(self):
        try:
            import requests as _rq
            r = _rq.request(self.method, self.url, json=self.json_body,
                            params=self.params, timeout=self.timeout)
            try:
                data = r.json()
            except ValueError:
                data = {"error": f"[{r.status_code}]"}
            if not isinstance(data, dict):
                data = {"result": data}
            data.setdefault("_status", r.status_code)
            self.done.emit(data)
        except Exception as e:
            self.done.emit({"error": str(e), "_status": 0})


_CRON_KINDS = ("interval", "daily", "weekly", "fixed", "startup")
_DAY_KEYS = ("cron.mon", "cron.tue", "cron.wed", "cron.thu", "cron.fri",
             "cron.sat", "cron.sun")


def _cron_when(job):
    k = job.get("schedule_type")
    if k == "interval":
        m = int(job.get("interval_minutes") or 0)
        return t("cron.every_hm", h=m // 60, m=m % 60) if m >= 60 else t("cron.every_min", m=m)
    if k == "daily":
        return ", ".join(job.get("daily_times") or [])
    if k == "weekly":
        days = ", ".join(t(_DAY_KEYS[int(d)]) for d in job.get("weekdays") or []
                         if 0 <= int(d) <= 6)
        return f"{days} {(job.get('daily_times') or [''])[0]}"
    if k == "fixed":
        return job.get("fixed_datetime") or ""
    return t("cron.type_startup")


class _ChildCronJobForm(QDialog):

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(t("child.cron_new").rstrip("…"))
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        self.name = QLineEdit()
        self.instruction = QPlainTextEdit()
        self.instruction.setMinimumHeight(110)
        self.kind = QComboBox()
        for k in _CRON_KINDS:
            self.kind.addItem(t(f"cron.type_{k}"), k)
        self.minutes = QLineEdit("60")
        self.times = QLineEdit("09:00")
        self.days = []
        days_row = QHBoxLayout()
        for i, key in enumerate(_DAY_KEYS):
            cb = QCheckBox(t(key))
            cb.setChecked(i < 5)
            self.days.append(cb)
            days_row.addWidget(cb)
        self.at = QLineEdit()
        self.model = QLineEdit()
        self._rows = {}
        for key, w in (("child.cron_name", self.name),
                       ("child.cron_instruction", self.instruction),
                       ("child.cron_when", self.kind),
                       ("child.cron_minutes", self.minutes),
                       ("child.cron_times", self.times),
                       ("child.cron_days", days_row),
                       ("child.cron_at", self.at),
                       ("child.cron_model", self.model)):
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(2)
            v.addWidget(QLabel(t(key)))
            if isinstance(w, QHBoxLayout):
                v.addLayout(w)
            else:
                v.addWidget(w)
            self._rows[key] = box
            lay.addWidget(box)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText(t("child.cron_create"))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText(t("btn.cancel"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.kind.currentIndexChanged.connect(self._shape)
        self._shape()

    def _shape(self):
        k = self.kind.currentData()
        self._rows["child.cron_minutes"].setVisible(k == "interval")
        self._rows["child.cron_times"].setVisible(k in ("daily", "weekly"))
        self._rows["child.cron_days"].setVisible(k == "weekly")
        self._rows["child.cron_at"].setVisible(k == "fixed")

    def values(self):
        k = self.kind.currentData()
        v = {"name": self.name.text().strip(),
             "instruction": self.instruction.toPlainText().strip(),
             "schedule_type": k, "model": self.model.text().strip()}
        if k == "interval":
            try:
                v["interval_minutes"] = int(self.minutes.text().strip())
            except ValueError:
                v["interval_minutes"] = 0
        if k in ("daily", "weekly"):
            v["daily_times"] = [x.strip() for x in self.times.text().split(",") if x.strip()]
        if k == "weekly":
            v["weekdays"] = [i for i, cb in enumerate(self.days) if cb.isChecked()]
        if k == "fixed":
            v["fixed_datetime"] = self.at.text().strip()
        return v


class _ChildCronDialog(QDialog):

    def __init__(self, parent, handle, mcp_url):
        super().__init__(parent)
        self.handle = handle
        self.base = f"{mcp_url.rstrip('/')}/child/{handle}/cron"
        self._workers = []
        self._jobs = []
        self.setWindowTitle(t("child.cron_title", name=handle))
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        hint = QLabel(t("child.cron_hint", name=handle))
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._selected)
        lay.addWidget(self.list, 2)
        row = QHBoxLayout()
        self.b_new = QPushButton(t("child.cron_new"))
        self.b_run = QPushButton(t("child.cron_run"))
        self.b_stop = QPushButton(t("child.cron_stop"))
        self.b_pause = QPushButton(t("child.cron_pause"))
        self.b_del = QPushButton(t("child.cron_delete"))
        self.b_ref = QPushButton(t("child.cron_refresh"))
        for b in (self.b_new, self.b_run, self.b_stop, self.b_pause, self.b_del):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.b_ref)
        lay.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        lay.addWidget(self.log, 3)
        self.b_new.clicked.connect(self._new)
        self.b_run.clicked.connect(lambda: self._act("run"))
        self.b_stop.clicked.connect(lambda: self._act("stop"))
        self.b_pause.clicked.connect(self._pause)
        self.b_del.clicked.connect(self._delete)
        self.b_ref.clicked.connect(self.refresh)
        self._buttons()
        self.refresh()

    def _req(self, method, path, cb, json_body=None, params=None):
        w = _Http(method, f"{self.base}/{path}", json_body, params)
        w.done.connect(cb)
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _problem(self, data):
        if not isinstance(data, dict):
            return t("child.cron_unreachable", name=self.handle, error="?")
        if data.get("_status") == 403:
            return t("child.cron_old", name=self.handle)
        if data.get("error"):
            return t("child.cron_unreachable", name=self.handle, error=data["error"])
        return ""

    def _current(self):
        i = self.list.currentRow()
        return self._jobs[i] if 0 <= i < len(self._jobs) else None

    def _buttons(self):
        j = self._current()
        for b in (self.b_run, self.b_pause, self.b_del):
            b.setEnabled(j is not None)
        self.b_stop.setEnabled(bool(j and j.get("running")))
        self.b_run.setEnabled(bool(j and not j.get("running")))
        self.b_pause.setText(t("child.cron_pause") if not j or j.get("enabled")
                             else t("child.cron_resume"))

    def refresh(self):
        self.status.setText(t("child.cron_loading", name=self.handle))
        self._req("GET", "jobs", self._got_jobs)

    def _got_jobs(self, data):
        bad = self._problem(data)
        if bad:
            self.status.setText(bad)
            return
        keep = (self._current() or {}).get("id")
        self._jobs = list(data.get("jobs") or [])
        self.status.setText("" if self._jobs else t("child.cron_none", name=self.handle))
        self.list.blockSignals(True)
        self.list.clear()
        for j in self._jobs:
            last = j.get("last") or {}
            if j.get("running"):
                state = "▶ " + t("child.cron_running")
            elif last:
                state = ("✅ " if last.get("status") == "ok" else "❌ ") + \
                    str(last.get("timestamp", ""))[:16].replace("T", " ")
            else:
                state = t("child.cron_never")
            mark = "" if j.get("enabled") else "⏸ "
            self.list.addItem(f"{mark}{j.get('name')}  ·  {_cron_when(j)}  ·  {state}")
        row = next((i for i, j in enumerate(self._jobs) if j.get("id") == keep), -1)
        self.list.blockSignals(False)
        self.list.setCurrentRow(row)
        if row < 0:
            self.log.clear()
        self._buttons()

    def _selected(self, _row):
        self._buttons()
        j = self._current()
        self.log.clear()
        if j:
            self.log.setPlainText(t("child.cron_loading", name=self.handle))
            self._req("GET", "log", lambda d, jid=j["id"]: self._got_log(jid, d),
                      params={"job_id": j["id"]})

    def _got_log(self, jid, data):
        if (self._current() or {}).get("id") != jid:
            return
        bad = self._problem(data)
        if bad:
            self.log.setPlainText(bad)
            return
        lines = []
        for e in reversed(data.get("log") or []):
            mark = "✅" if e.get("status") == "ok" else "❌"
            lines.append(f"[{str(e.get('timestamp', ''))[:19].replace('T', ' ')}] {mark}\n"
                         f"{e.get('result', '')}\n")
        self.log.setPlainText("\n".join(lines) if lines else t("child.cron_log_none"))

    def _after(self, data):
        bad = self._problem(data)
        if bad:
            QMessageBox.warning(self, t("child.cron_title", name=self.handle), bad)
        self.refresh()

    def _act(self, what):
        j = self._current()
        if j:
            self._req("POST", what, self._after, json_body={"job_id": j["id"]})

    def _pause(self):
        j = self._current()
        if j:
            self._req("POST", "update", self._after,
                      json_body={"job_id": j["id"], "enabled": not j.get("enabled")})

    def _delete(self):
        j = self._current()
        if not j:
            return
        if QMessageBox.question(
                self, t("child.cron_delete"),
                t("child.cron_delete_confirm", job=j.get("name"), name=self.handle),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._req("POST", "delete", self._after, json_body={"job_id": j["id"]})

    def _new(self):
        form = _ChildCronJobForm(self)
        if form.exec() != QDialog.DialogCode.Accepted:
            return
        self._req("POST", "add", self._after, json_body=form.values())


_CRED_KINDS = ("web", "apikey", "card", "mail")


class _ChildCredDialog(QDialog):

    def __init__(self, parent, handle, mcp_url):
        super().__init__(parent)
        self.handle = handle
        self.base = f"{mcp_url.rstrip('/')}/child/{handle}/cred"
        self._workers = []
        self._creds = []
        self.setWindowTitle(t("child.cred_title", name=handle))
        self.resize(640, 620)
        lay = QVBoxLayout(self)
        hint = QLabel(t("child.cred_hint", name=handle))
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._selected)
        lay.addWidget(self.list, 1)
        self.kind = QComboBox()
        for k in _CRED_KINDS:
            self.kind.addItem(t(f"cred.kind_{k}"), k)
        self.site = QLineEdit()
        self.site.setPlaceholderText(t("cred.site_ph"))
        self.url = QLineEdit()
        self.user = QLineEdit()
        self.user.setPlaceholderText(t("ph.user_email"))
        self.mail_user = QLineEdit()
        self.mail_user.setPlaceholderText("name@example.com")
        self.smtp = QLineEdit()
        self.smtp.setPlaceholderText(t("cred.mail_smtp_ph"))
        self.number = QLineEdit()
        self.expiry = QLineEdit()
        self.expiry.setPlaceholderText("MM/AA")
        self.holder = QLineEdit()
        self.holder.setPlaceholderText(t("cred.holder_ph"))
        self.notes = QLineEdit()
        self.notes.setPlaceholderText(t("gui.notes_placeholder"))
        self.password = QLineEdit()
        self.mail_password = QLineEdit()
        self.otp = QLineEdit()
        self.key = QLineEdit()
        self.cvv = QLineEdit()
        for w in (self.password, self.mail_password, self.otp, self.key, self.cvv,
                  self.number):
            w.setEchoMode(QLineEdit.EchoMode.Password)
        hint_mail = QLabel(t("cred.mail_hint"))
        hint_mail.setWordWrap(True)
        self._fields = []

        def row(label, w, kinds):
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(2)
            if label:
                v.addWidget(QLabel(label))
            v.addWidget(w)
            self._fields.append((box, kinds))
            lay.addWidget(box)
        row(t("cred.kind"), self.kind, _CRED_KINDS)
        row(t("cred.site"), self.site, _CRED_KINDS)
        self.url_label = QLabel(t("cred.url"))
        ubox = QWidget()
        uv = QVBoxLayout(ubox)
        uv.setContentsMargins(0, 0, 0, 0)
        uv.setSpacing(2)
        uv.addWidget(self.url_label)
        uv.addWidget(self.url)
        self._fields.append((ubox, _CRED_KINDS))
        lay.addWidget(ubox)
        row(t("ph.user_email"), self.user, ("web",))
        row(t("ui.password"), self.password, ("web",))
        row(t("gui.totp_placeholder"), self.otp, ("web",))
        row(t("cred.key"), self.key, ("apikey",))
        row(t("cred.number"), self.number, ("card",))
        row(t("cred.expiry"), self.expiry, ("card",))
        row(t("cred.cvv"), self.cvv, ("card",))
        row(t("cred.holder"), self.holder, ("card",))
        row(t("cred.mail_address"), self.mail_user, ("mail",))
        row(t("cred.mail_password"), self.mail_password, ("mail",))
        row(t("cred.mail_smtp"), self.smtp, ("mail",))
        row("", hint_mail, ("mail",))
        row(t("gui.notes_placeholder"), self.notes, _CRED_KINDS)
        btns = QHBoxLayout()
        self.b_new = QPushButton(t("child.cred_new"))
        self.b_save = QPushButton(t("child.cred_save", name=handle))
        self.b_del = QPushButton(t("child.cred_delete"))
        btns.addWidget(self.b_new)
        btns.addStretch(1)
        btns.addWidget(self.b_del)
        btns.addWidget(self.b_save)
        lay.addLayout(btns)
        self.kind.currentIndexChanged.connect(lambda _i: self._shape())
        self.b_new.clicked.connect(self._clear)
        self.b_save.clicked.connect(self._save)
        self.b_del.clicked.connect(self._delete)
        self._clear()
        self.refresh()

    def _secret_fields(self):
        return (self.password, self.mail_password, self.otp, self.key, self.cvv,
                self.number)

    def _shape(self):
        k = self.kind.currentData()
        for box, kinds in self._fields:
            box.setVisible(k in kinds)
        self.url_label.setText(t("cred.mail_server") if k == "mail" else t("cred.url"))
        self.url.setPlaceholderText(t("cred.mail_server_ph") if k == "mail" else t("cred.url_ph"))

    def _req(self, method, path, cb, json_body=None):
        w = _Http(method, f"{self.base}/{path}", json_body)
        w.done.connect(cb)
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _problem(self, data):
        if not isinstance(data, dict):
            return t("child.cron_unreachable", name=self.handle, error="?")
        if data.get("_status") == 403:
            return t("child.cred_old", name=self.handle)
        if data.get("error"):
            return t("child.cron_unreachable", name=self.handle, error=data["error"])
        return ""

    def refresh(self):
        self.status.setText(t("child.cron_loading", name=self.handle))
        self._req("GET", "list", self._got)

    def _got(self, data):
        bad = self._problem(data)
        if bad:
            self.status.setText(bad)
            return
        self._creds = list(data.get("credentials") or [])
        self.status.setText("" if self._creds else t("child.cred_none", name=self.handle))
        self.list.blockSignals(True)
        self.list.clear()
        for c in self._creds:
            who = c.get("username") or (f"•••• {c['last4']}" if c.get("last4") else "")
            bits = [c.get("site", ""), t(f"cred.kind_{c.get('kind', 'web')}")]
            if who:
                bits.append(who)
            if c.get("has_otp"):
                bits.append(t("child.cred_otp"))
            self.list.addItem(("🔒 " if c.get("has_secret") else "") + "  ·  ".join(bits))
        self.list.blockSignals(False)
        self._clear()

    def _clear(self):
        self.list.blockSignals(True)
        self.list.setCurrentRow(-1)
        self.list.blockSignals(False)
        for w in (self.site, self.url, self.user, self.mail_user, self.smtp, self.expiry,
                  self.holder, self.notes) + self._secret_fields():
            w.clear()
        for w in self._secret_fields():
            w.setPlaceholderText("")
        self.site.setReadOnly(False)
        self.kind.setEnabled(True)
        self.b_del.setEnabled(False)
        self._shape()

    def _selected(self, row):
        if not (0 <= row < len(self._creds)):
            return
        c = self._creds[row]
        i = self.kind.findData(c.get("kind") or "web")
        self.kind.setCurrentIndex(max(0, i))
        self.site.setText(c.get("site", ""))
        self.url.setText(c.get("url", ""))
        self.notes.setText(c.get("notes", ""))
        self.user.setText(c.get("username", "") if c.get("kind") == "web" else "")
        self.mail_user.setText(c.get("username", "") if c.get("kind") == "mail" else "")
        self.smtp.setText(c.get("smtp", ""))
        self.expiry.setText(c.get("expiry", ""))
        for w in self._secret_fields():
            w.clear()
            w.setPlaceholderText(t("child.cred_keep"))
        self.site.setReadOnly(True)
        self.kind.setEnabled(False)
        self.b_del.setEnabled(True)
        self._shape()

    def _save(self):
        k = self.kind.currentData()
        mail = k == "mail"
        body = {"site": self.site.text().strip(), "kind": k,
                "url": self.url.text().strip(), "notes": self.notes.text().strip(),
                "username": (self.mail_user if mail else self.user).text().strip(),
                "password": (self.mail_password if mail else self.password).text(),
                "smtp": self.smtp.text().strip() if mail else "",
                "totp_secret": self.otp.text().strip(), "secret": self.key.text().strip(),
                "number": self.number.text().strip(), "expiry": self.expiry.text().strip(),
                "cvv": self.cvv.text().strip(), "holder": self.holder.text().strip()}
        site = body["site"]
        self._req("POST", "set", lambda d, s=site: self._after_save(s, d), json_body=body)
        for w in self._secret_fields():
            w.clear()

    def _after_save(self, site, data):
        bad = self._problem(data)
        if bad:
            QMessageBox.warning(self, t("child.cred_title", name=self.handle), bad)
            return
        self.status.setText(t("child.cred_saved", site=site, name=self.handle))
        self._req("GET", "list", self._got_keep_status)

    def _got_keep_status(self, data):
        said = self.status.text()
        self._got(data)
        if not self._problem(data):
            self.status.setText(said)

    def _delete(self):
        row = self.list.currentRow()
        if not (0 <= row < len(self._creds)):
            return
        site = self._creds[row].get("site", "")
        if QMessageBox.question(
                self, t("child.cred_delete"),
                t("child.cred_delete_confirm", site=site, name=self.handle),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._req("POST", "delete", lambda d: (self._problem(d) and QMessageBox.warning(
            self, t("child.cred_title", name=self.handle), self._problem(d))) or self.refresh(),
            json_body={"site": site})


class _ChildModelDialog(QDialog):

    def __init__(self, parent, handle, models):
        super().__init__(parent)
        self.setWindowTitle(t("child.model_title", name=handle))
        self.setMinimumWidth(520)
        self.setStyleSheet("QDialog { background:#0e171a; } QLabel { color:#e9efee; } "
                           + _BoxChildDialog._FIELD)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        intro = QLabel(t("child.model_intro"))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        lay.addWidget(QLabel(t("child.box_model")))
        self.model = QComboBox()
        self.model.addItem(t("child.box_model_base"), "")
        for m in models:
            self.model.addItem(m, m)
        self.model.addItem(t("child.box_model_own"), "__own__")
        lay.addWidget(self.model)
        self.own = QWidget()
        ol = QVBoxLayout(self.own)
        ol.setContentsMargins(0, 0, 0, 0)
        self.url = QLineEdit()
        self.url.setPlaceholderText(t("child.box_url"))
        self.model_id = QLineEdit()
        self.model_id.setPlaceholderText(t("child.box_model_id"))
        self.key = QLineEdit()
        self.key.setPlaceholderText(t("child.box_key"))
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        for w in (self.url, self.model_id, self.key):
            ol.addWidget(w)
        self.own.setVisible(False)
        lay.addWidget(self.own)
        self.model.currentIndexChanged.connect(
            lambda _i: self.own.setVisible(self.model.currentData() == "__own__"))
        note = QLabel(t("child.box_key_note"))
        note.setWordWrap(True)
        note.setStyleSheet("QLabel { color:#fbbf24; }")
        lay.addWidget(note)
        bb = QDialogButtonBox()
        bb.addButton(t("child.model_send"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        if self.model.currentData() == "__own__":
            return {"base_url": self.url.text().strip(),
                    "model_id": self.model_id.text().strip(),
                    "api_key": self.key.text().strip()}
        return {"model": self.model.currentData() or ""}


class _ChildCardDialog(QDialog):

    _load_tools = _PermissionsDialog._load_tools

    def __init__(self, parent, contact):
        super().__init__(parent)
        fam = contact.get("family") or {}
        name = contact.get("handle", "")
        self.setWindowTitle(t("child.card_title", name=name))
        self.setMinimumWidth(560)
        self.setStyleSheet("QDialog { background:#0e171a; } QLabel { color:#e6edf7; font-size:13px; } "
                           "QCheckBox { color:#e6edf7; font-size:13px; } "
                           "QPlainTextEdit { background:#0b1214; color:#e6edf7; border:1px solid #1d2f36; "
                           "border-radius:8px; padding:8px; font-size:14px; }")
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        intro = QLabel(t("child.card_intro"))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.card = QPlainTextEdit(fam.get("card") or "")
        self.card.setPlaceholderText(t("child.card_ph"))
        self.card.setTabChangesFocus(True)
        self.card.setFixedHeight(104)
        lay.addWidget(self.card)
        listed = fam.get("tools")
        self._tools_listed = listed if isinstance(listed, list) else None
        self.only_tools = QCheckBox(t("child.card_tools"))
        self.only_tools.setChecked(self._tools_listed is not None)
        lay.addWidget(self.only_tools)
        from tools_firewall import ToolPicker
        self.tools = ToolPicker(compact=True)
        lay.addWidget(self.tools, 1)
        self._load_tools()
        self.only_tools.toggled.connect(self._show_tools)
        if fam.get("card"):
            state = QLabel(t("child.card_known" if fam.get("known") else "child.card_unknown", name=name))
            state.setWordWrap(True)
            lay.addWidget(state)
        bb = QDialogButtonBox()
        bb.addButton(t("child.card_save"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._show_tools(self.only_tools.isChecked())

    def _show_tools(self, on):
        self.tools.setVisible(on)
        wide = max(self.width(), 640 if on else 560)
        self.resize(wide, 700 if on else self.layout().totalHeightForWidth(wide))

    def values(self):
        tools = None
        if self.only_tools.isChecked():
            tools = sorted(self.tools.enabled()) if self.tools.has_catalog() else list(self._tools_listed or [])
        return {"card": self.card.toPlainText().strip(), "tools": tools}


class _CopyableResult(QDialog):

    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(620)
        self.setStyleSheet("QDialog { background:#0e171a; }")
        lay = QVBoxLayout(self)
        box = QTextEdit()
        box.setReadOnly(True)
        box.setPlainText(text)
        box.setStyleSheet("QTextEdit { background:#070c0d; color:#e9efee; "
                          "border:1px solid #1d2f36; border-radius:8px; "
                          "padding:8px; font-family:monospace; }")
        lay.addWidget(box)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        cp = bb.addButton(t("child.box_copy"), QDialogButtonBox.ButtonRole.ActionRole)
        from PyQt6.QtWidgets import QApplication
        cp.clicked.connect(lambda: QApplication.clipboard().setText(text))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


def child_version(c):
    v = c.get("version") or {}
    if not v.get("build"):
        return t("child.ver_unknown")
    return f"Gen {v.get('gen')} · {v['build']}" + (" " + t("child.ver_older") if v.get("older") else "")


_UPDATE_COLOURS = {"done": "#6ee7b7", "same": "#6ee7b7", "failed": "#f87171", "silent": "#fcd34d"}


def child_update(c):
    up = (c.get("version") or {}).get("update") or {}
    state = up.get("state")
    if not state:
        return "", ""
    at = time.localtime(up.get("at") or 0)
    today = time.strftime("%Y%m%d", at) == time.strftime("%Y%m%d")
    return (t("child.up_" + state, at=time.strftime("%H:%M" if today else "%d/%m %H:%M", at)),
            _UPDATE_COLOURS.get(state, "#7dd3fc"))


def child_tip(c):
    v = c.get("version") or {}
    up = v.get("update") or {}
    lines = [child_version(c)]
    state, _colour = child_update(c)
    if state:
        moved = up.get("state") == "done" and up.get("from")
        lines.append(state + (f": {up['from']} → {v.get('build')}" if moved else ""))
    if up.get("why"):
        lines.append(t("child.why_" + up["why"]))
    if up.get("tail"):
        lines += ["", up["tail"]]
    if (c.get("family") or {}).get("card"):
        lines += ["", c["family"]["card"]]
    return "\n".join(lines)


class _ContactDelegate(QStyledItemDelegate):

    _PALETTE = ["#6366f1", "#8b5cf6", "#ec4899", "#f59e0b", "#10b981",
                "#06b6d4", "#ef4444", "#3b82f6", "#14b8a6", "#f97316"]

    def _avatar_color(self, handle):
        return QColor(self._PALETTE[sum(ord(c) for c in handle) % len(self._PALETTE)])

    def sizeHint(self, option, index):
        return QSize(0, 64)

    def paint(self, painter, option, index):
        c = index.data(Qt.ItemDataRole.UserRole)
        if not c:
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        card = QRect(r.left() + 6, r.top() + 4, r.width() - 12, r.height() - 8)
        path = QPainterPath()
        path.addRoundedRect(QPointF(card.topLeft()).x(), QPointF(card.topLeft()).y(),
                            card.width(), card.height(), 12, 12)
        if selected:
            painter.fillPath(path, QColor("#1d2f36"))
        elif hover:
            painter.fillPath(path, QColor("#1d2f36"))
        else:
            painter.fillPath(path, QColor("#0e171a"))

        handle = c.get("handle", "?")
        online = c.get("online")
        status = c.get("status", "")
        kind = c.get("kind")
        local = bool(c.get("local"))

        av_d = 40
        av = QRect(card.left() + 12, card.top() + (card.height() - av_d) // 2, av_d, av_d)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#070c0d")))
        painter.drawEllipse(av)
        _ring = QPen(self._avatar_color(handle))
        _ring.setWidth(2)
        painter.setPen(_ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(av.adjusted(1, 1, -1, -1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QColor("#e9efee"))
        f = QFont(); f.setPointSize(15); f.setBold(True); painter.setFont(f)
        painter.drawText(av, Qt.AlignmentFlag.AlignCenter,
                         (c.get("avatar") or "").strip()[:2] or handle[:1].upper())

        if not local:
            dot_d = 13
            dot = QRect(av.right() - dot_d + 2, av.bottom() - dot_d + 2, dot_d, dot_d)
            painter.setBrush(QBrush(QColor("#0e171a")))
            painter.drawEllipse(dot.adjusted(-2, -2, 2, 2))
            painter.setBrush(QBrush(QColor("#22c55e" if online else "#8a9898")))
            painter.drawEllipse(dot)

        tx = av.right() + 14
        painter.setPen(QColor("#f1f5f9"))
        f2 = QFont(); f2.setPointSize(11); f2.setBold(True); painter.setFont(f2)
        name = handle + ("   🧒" if local else ("   👶" if kind == "child" else ""))
        painter.drawText(tx, card.top() + 24, name)

        about = ""
        f3 = QFont(); f3.setPointSize(9); f3.setBold(False); painter.setFont(f3)
        if local:
            painter.setPen(QColor("#a5b4fc"))
            folders = c.get("notes_folders") or []
            sub = (t("fed.local_child") + " · "
                   + (t("fed.child_scope", folders=", ".join(folders[:3]))
                      if folders else t("fed.child_scope_all")))
        elif status == "pending":
            painter.setPen(QColor("#fbbf24"))
            sub = t("fed.pending")
        elif status == "pending_incoming":
            painter.setPen(QColor("#22c55e"))
            sub = t("fed.pending_incoming")
        else:
            painter.setPen(QColor("#a9b6b5"))
            sub = t("fed.online") if online else t("fed.offline")
            if kind != "child":
                sub += " · " + (t("fed.verified") if c.get("verified")
                                else t("fed.not_verified"))
            elif (c.get("family") or {}).get("card"):
                about = c["family"]["card"]
            room = max(60, card.right() - 130 - tx)
            if kind == "child":
                sub += " · " + child_version(c)
                state, colour = child_update(c)
                fm = painter.fontMetrics()
                if state and fm.horizontalAdvance(sub + " · " + state) > room:
                    sub = t("fed.online") if online else t("fed.offline")
                if state:
                    x = tx + fm.horizontalAdvance(sub + " · ")
                    painter.save()
                    painter.setPen(QColor(colour))
                    painter.drawText(x, card.top() + 42, fm.elidedText(
                        state, Qt.TextElideMode.ElideRight, max(60, tx + room - x)))
                    painter.restore()
                    sub += " · "
                else:
                    sub = fm.elidedText(sub + (" · " + about if about else ""),
                                        Qt.TextElideMode.ElideRight, room)
        painter.drawText(tx, card.top() + 42, sub)

        perms = c.get("permissions") or {}
        _ICON = {"notas": "N", "proyectos": "P", "citas": "C", "sesiones": "S"}
        _LVL = {"auto": ("#132e21", "#6ee7b7"), "review": ("#2b2113", "#fcd34d")}
        pills = []
        for rt, icon in _ICON.items():
            lv = ((perms.get(rt) or {}).get("level")) or "no"
            if lv in _LVL:
                bg, fg = _LVL[lv]
                pills.append((icon, bg, fg))
        px = card.right() - 14
        f4 = QFont(); f4.setPointSize(9); f4.setBold(True); painter.setFont(f4)
        for icon, bg, fg in reversed(pills):
            pw = 24
            pill = QRect(px - pw, card.top() + (card.height() - 22) // 2, pw, 22)
            pp = QPainterPath()
            pp.addRoundedRect(pill.x(), pill.y(), pill.width(), pill.height(), 11, 11)
            painter.fillPath(pp, QColor(bg))
            painter.setPen(QColor(fg))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, icon)
            px -= pw + 6

        painter.restore()


class FederationWidget(QWidget):
    open_session_requested = pyqtSignal(str)
    config_changed = pyqtSignal()
    contacts_changed = pyqtSignal()

    @property
    def _mcp_url(self):
        win = self.window()
        url = getattr(win, "_mcp_url", None) if win is not self else None
        return url or "http://127.0.0.1:9077"

    def __init__(self, mcp_call, models_fn=None):
        super().__init__()
        self._mcp_call = mcp_call
        self._models_fn = models_fn or (lambda: [])
        self._contacts = []
        self._workers = []
        self._build_ui()
        self.refresh()
        self._auto = QTimer(self)
        self._auto.setInterval(5000)
        self._auto.timeout.connect(self._auto_refresh)
        self._auto.start()

    def _auto_refresh(self):
        if not self.isVisible():
            return
        if self._workers:
            return
        self.refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.header = QLabel(t("fed.loading_identity"))
        self.header.setWordWrap(True)
        self.header.setStyleSheet(
            "QLabel { background:#070c0d; color:#e9efee; padding:12px 14px; "
            "border-radius:8px; font-size:13px; }")
        root.addWidget(self.header)
        from pilot_light import PilotLine
        self.pilot = PilotLine(hide_idle=True)
        root.addWidget(self.pilot)

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            "QTabWidget::pane { border:none; background:transparent; top:0px; }"
            "QTabBar::tab { background:transparent; color:#a9b6b5; "
            "padding:10px 16px; font-weight:600; font-size:12px; "
            "border:none; border-bottom:2px solid transparent; }"
            "QTabBar::tab:selected { background:transparent; color:#e9efee; "
            "border-bottom:2px solid #eecb88; }"
            "QTabBar::tab:hover { color:#f1f5f9; "
            "background:rgba(51,65,85,0.5); }")
        root.addWidget(self.tabs, 1)

        page_contacts = QWidget()
        contacts_lay = QVBoxLayout(page_contacts)
        contacts_lay.setContentsMargins(10, 10, 10, 10)
        contacts_lay.setSpacing(10)
        self.tabs.addTab(page_contacts, t("fed.tab_contacts"))

        bar = QHBoxLayout()
        title = QLabel(t("fed.contacts"))
        title.setStyleSheet("QLabel { color:#e9efee; font-weight:bold; font-size:16px; }")
        bar.addWidget(title)
        bar.addStretch(1)
        add_btn = QPushButton("+ " + t("fed.add"))
        add_btn.setStyleSheet(self._btn_css())
        add_btn.clicked.connect(self._on_add)
        bar.addWidget(add_btn)
        add_child_btn = QPushButton("+ " + t("child.add"))
        add_child_btn.setStyleSheet(self._btn_css())
        add_child_btn.clicked.connect(self._on_add_child)
        bar.addWidget(add_child_btn)
        box_child_btn = QPushButton("+ " + t("child.box_add"))
        box_child_btn.setStyleSheet(self._btn_css())
        box_child_btn.clicked.connect(self._on_add_box_child)
        bar.addWidget(box_child_btn)
        refresh_btn = QPushButton(t("fed.refresh"))
        refresh_btn.setStyleSheet(self._btn_css())
        refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(refresh_btn)
        leave_btn = QPushButton(t("fed.leave_fed"))
        leave_btn.setStyleSheet(self._btn_css("danger"))
        leave_btn.clicked.connect(self._on_leave)
        bar.addWidget(leave_btn)
        contacts_lay.addLayout(bar)
        self._inside_only = (add_btn, box_child_btn, leave_btn)

        _SCROLL = ("QScrollBar:vertical { background:transparent; width:8px; "
                   "margin:0; }"
                   "QScrollBar::handle:vertical { background:#1d2f36; "
                   "border-radius:4px; min-height:28px; }"
                   "QScrollBar::handle:vertical:hover { background:#2a4049; }"
                   "QScrollBar::add-line:vertical, "
                   "QScrollBar::sub-line:vertical { height:0; border:none; }"
                   "QScrollBar::add-page:vertical, "
                   "QScrollBar::sub-page:vertical { background:transparent; }")
        self._scroll_css = _SCROLL
        self.list = QListWidget()
        self.list.setStyleSheet(
            "QListWidget { background:transparent; border:none; outline:none; }"
            + _SCROLL)
        self.list.setItemDelegate(_ContactDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setSpacing(0)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._on_context_menu)
        self.list.itemDoubleClicked.connect(lambda it: self._edit_permissions(
            it.data(Qt.ItemDataRole.UserRole)))
        contacts_lay.addWidget(self.list, 1)
        from side_nav import EmptyState
        self._nobody = EmptyState(self.list, t("fed.nobody"), t("fed.nobody_hint"))
        self._registered = None

        hint = QLabel(t("fed.list_hint"))
        hint.setStyleSheet("QLabel { color:#e6edf7; font-size:12px; }")
        contacts_lay.addWidget(hint)
        self._inside_only += (hint,)

        page_act = QWidget()
        act_lay = QVBoxLayout(page_act)
        act_lay.setContentsMargins(10, 10, 10, 10)
        act_lay.setSpacing(10)
        self.tabs.addTab(page_act, t("fed.tab_activity"))

        act_bar = QHBoxLayout()
        act_title = QLabel(t("fed.activity_title"))
        act_title.setStyleSheet(
            "QLabel { color:#e9efee; font-weight:bold; font-size:16px; }")
        act_bar.addWidget(act_title)
        act_bar.addStretch(1)
        self.act_clear_btn = QPushButton(t("fed.activity_clear"))
        self.act_clear_btn.setStyleSheet(self._btn_css("danger"))
        self.act_clear_btn.clicked.connect(self._on_activity_clear)
        act_bar.addWidget(self.act_clear_btn)
        act_lay.addLayout(act_bar)

        self.activity = QListWidget()
        self.activity.setStyleSheet(
            "QListWidget { background:transparent; border:none; outline:none; "
            "color:#e9efee; font-size:13px; }"
            "QListWidget::item { padding:7px 4px; "
            "border-bottom:1px solid #0e171a; }" + self._scroll_css)
        act_lay.addWidget(self.activity, 1)

        act_hint = QLabel(t("fed.activity_hint"))
        act_hint.setWordWrap(True)
        act_hint.setStyleSheet("QLabel { color:#e6edf7; font-size:12px; }")
        act_lay.addWidget(act_hint)

    _CHIP = ("QPushButton { background:#0e171a; color:#d3dcdb; "
             "border:1px solid #1d2f36; border-radius:8px; padding:6px 14px; "
             "font-size:12px; font-weight:600; }"
             "QPushButton:hover { background:#1d2f36; color:#e9efee; }"
             "QPushButton:disabled { background:#070c0d; color:#2a4049; }")
    _CHIP_DANGER = ("QPushButton { background:#3f1d1d; color:#fecaca; "
                    "border:1px solid #7f1d1d; border-radius:8px; "
                    "padding:6px 14px; font-size:12px; font-weight:600; }"
                    "QPushButton:hover { background:#7f1d1d; color:#fee2e2; }"
                    "QPushButton:disabled { background:#070c0d; color:#2a4049; }")

    def _btn_css(self, kind="plain"):
        return self._CHIP_DANGER if kind == "danger" else self._CHIP

    def _run(self, tool, args, cb):
        w = _McpWorker(self._mcp_call, tool, args)
        w.done.connect(cb)
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _on_leave(self):
        if QMessageBox.question(
                self, t("fed.leave_fed_title"), t("fed.leave_fed_msg"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._run("fed_leave", {}, self._on_leave_done)

    def _on_leave_done(self, data):
        if isinstance(data, dict) and data.get("needs_force_local"):
            if QMessageBox.question(
                    self, t("fed.leave_fed_title"), t("fed.leave_fed_force"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
                self._run("fed_leave", {"force_local": True}, self._on_leave_done)
            return
        if isinstance(data, dict) and data.get("error"):
            QMessageBox.warning(self, t("fed.leave_fed_title"), data["error"])
            return
        QMessageBox.information(self, t("fed.leave_fed_title"), t("fed.leave_fed_done"))
        self._contacts = []
        self.refresh()

    def refresh(self):
        if not self.header.text() or getattr(self, "_never_loaded", True):
            self.header.setText(t("fed.loading_identity"))
        self._run("fed_status", {}, self._on_status)
        self._run("fed_list_contacts", {}, self._on_contacts)
        self._run("fed_list_appointment_bounces", {}, self._on_bounces)
        self._run("fed_activity", {"limit": 200}, self._on_activity)

    _ACT_ICON = {"commits": "⎇", "note_add": "📝", "note_edit": "✎",
                 "note_del": "🗑", "task_add": "☑", "task_edit": "✎",
                 "task_del": "🗑", "board_add": "🧭", "board_edit": "✎",
                 "board_del": "🗑", "child_task": "🧒",
                 "errand_asked": "→", "errand_answered": "✓", "errand_failed": "✕"}

    def _on_activity(self, data):
        if not hasattr(self, "activity"):
            return
        groups = data.get("groups") or []
        snap = json.dumps([data.get("error"), groups],
                          sort_keys=True, default=str)
        if snap == getattr(self, "_activity_snapshot", None):
            return
        self._activity_snapshot = snap
        self.activity.clear()
        if data.get("error"):
            it = QListWidgetItem(f"⚠ {data['error']}")
            it.setForeground(QColor("#f87171"))
            self.activity.addItem(it)
            return
        if not groups:
            it = QListWidgetItem(t("fed.activity_empty"))
            it.setForeground(QColor("#8a9898"))
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.activity.addItem(it)
            return
        for g in groups:
            n = int(g.get("n") or 1)
            kind = str(g.get("kind") or "")
            what = t(f"fed.act_{kind}" + ("_1" if n == 1 else ""), n=n)
            _res = g.get("resource", "")
            line = t("fed.activity_row" if _res else "fed.activity_row_nores",
                     who=g.get("peer", "?"), resource=_res, what=what,
                     when=str(g.get("ts", ""))[:16].replace("T", " "))
            titles = [x for x in (g.get("titles") or []) if x]
            if titles:
                line += "\n    " + " · ".join(f"«{x}»" for x in titles[:3])
            it = QListWidgetItem(f"{self._ACT_ICON.get(kind, '•')}  {line}")
            self.activity.addItem(it)

    def _on_activity_clear(self):
        if QMessageBox.question(
                self, t("fed.activity_clear"), t("fed.activity_clear_confirm"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._run("fed_activity_clear", {}, self._on_activity_cleared)

    def _on_activity_cleared(self, data):
        if data.get("error"):
            QMessageBox.warning(self, t("fed.activity_clear"), data["error"])
            return
        QMessageBox.information(
            self, t("fed.activity_clear"),
            t("fed.activity_cleared", n=data.get("deleted", 0)))
        self._run("fed_activity", {"limit": 200}, self._on_activity)

    def _on_bounces(self, data):
        if data.get("error"):
            return
        bounces = data.get("bounces") or []
        if not bounces:
            return
        who = ", ".join(b.get("from", "?") for b in bounces)
        QMessageBox.information(self, t("fed.appt_bounce_title"),
                                t("fed.appt_bounce_msg", who=who))

    def _on_status(self, data):
        self._never_loaded = False
        def _set(html):
            if self.header.text() != html:
                self.header.setText(html)
        if data.get("error"):
            self.header.show()
            _set(f"⚠ {data['error']}")
            return
        inside = bool(data.get("registered"))
        if inside != self._registered:
            self._registered = inside
            self._nobody.title.setText(t("fed.nobody" if inside else "fed.outside"))
            self._nobody.hint.setText(t("fed.nobody_hint" if inside else "fed.outside_hint"))
            self.header.setVisible(inside)
            for b in self._inside_only:
                b.setVisible(inside)
            self._contacts_snapshot = None
            if not inside:
                self.list.clear()
        if not inside:
            return
        sess = data.get("session")
        sess_txt = (t("fed.session_active") if sess == "ok"
                    else t("fed.session_expired") if sess == "token_invalido"
                    else t("fed.session_none"))
        self.header.setText(
            f"<b>{data.get('handle')}</b>  ·  {sess_txt}<br>"
            f"<span style='color:#8a9898'>{t('fed.fingerprint')} "
            f"{data.get('fingerprint')} · {data.get('server_url')}</span>")

    def _on_contacts(self, data):
        self._contacts = data.get("contacts", [])
        _ws = data.get("ws") or {}
        _ws_down = (not _ws.get("up")) and _ws.get("phase") not in (None, "idle")
        snap = json.dumps([data.get("error"), _ws_down, _ws.get("phase"),
                           self._contacts], sort_keys=True, default=str)
        if snap == getattr(self, "_contacts_snapshot", None):
            return
        self._contacts_snapshot = snap
        who = [(c.get("handle"), c.get("status")) for c in self._contacts]
        if not data.get("error") and who != getattr(self, "_contacts_who", who):
            self.contacts_changed.emit()
        if not data.get("error"):
            self._contacts_who = who
        self.list.clear()
        if data.get("error"):
            if self._registered:
                self.list.addItem(QListWidgetItem(f"⚠ {data['error']}"))
            return
        if _ws_down:
            warn = QListWidgetItem("⚠ " + t("fed.ws_down",
                                            phase=str(_ws.get("phase")),
                                            err=str(_ws.get("error") or "")))
            warn.setForeground(QColor("#f5b800"))
            warn.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(warn)
        if not self._contacts:
            empty = QListWidgetItem("🤖   " + t("fed.no_contacts"))
            empty.setForeground(QColor("#8a9898"))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(empty)
            return
        for c in self._contacts:
            self.list.addItem(self._make_item(c))

    def _make_item(self, c):
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, c)
        item.setSizeHint(QSize(0, 64))
        if c.get("kind") == "child" and not c.get("local"):
            item.setToolTip(child_tip(c))
        return item

    def _on_context_menu(self, pos):
        item = self.list.itemAt(pos)
        if not item:
            return
        c = item.data(Qt.ItemDataRole.UserRole)
        if not c:
            return
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background:#0e171a; color:#e9efee; border:1px solid #1d2f36; "
            "border-radius:8px; padding:4px; }"
            "QMenu::item { padding:8px 24px; border-radius:4px; }"
            "QMenu::item:selected { background:#1d2f36; }")

        if c.get("local"):
            act_session = QAction("💬 " + t("fed.open_session"), self)
            act_session.triggered.connect(
                lambda: self.open_session_requested.emit(c.get("handle", "")))
            menu.addAction(act_session)
            act_edit = QAction("✎ " + t("child.edit_menu"), self)
            act_edit.triggered.connect(lambda: self.edit_local_child(c))
            menu.addAction(act_edit)
            menu.addSeparator()
            act_del = QAction(t("fed.delete_child_local"), self)
            act_del.triggered.connect(lambda: self._delete_local_child(c))
            menu.addAction(act_del)
            menu.exec(self.list.mapToGlobal(pos))
            return

        if c.get("status") == "pending_incoming":
            act_accept = QAction("✓ " + t("fed.accept"), self)
            act_accept.triggered.connect(lambda: self._accept(c))
            menu.addAction(act_accept)
        elif c.get("status") == "pending":
            act_wait = QAction("⏳ " + t("fed.pending"), self)
            act_wait.setEnabled(False)
            menu.addAction(act_wait)
        else:
            act_session = QAction("💬 " + t("fed.open_session"), self)
            act_session.triggered.connect(
                lambda: self.open_session_requested.emit(c.get("handle", "")))
            menu.addAction(act_session)
            if c.get("kind") != "child":
                act_verify = QAction("🔐 " + t("fed.verify_menu"), self)
                act_verify.triggered.connect(lambda: self._verify(c))
                menu.addAction(act_verify)
            act_pub = QAction("🌍 " + t("fed.browse_public"), self)
            act_pub.triggered.connect(lambda: self._browse_public(c))
            menu.addAction(act_pub)
            act_lent = QAction("🧠 " + t("fed.browse_lent"), self)
            act_lent.triggered.connect(lambda: self._browse_lent(c))
            menu.addAction(act_lent)
            if c.get("kind") == "child":
                act_card = QAction("🪪 " + t("child.card_menu"), self)
                act_card.triggered.connect(lambda: self._child_card(c))
                menu.addAction(act_card)
                act_model = QAction("🧩 " + t("child.model_menu"), self)
                act_model.triggered.connect(lambda: self._child_model(c))
                menu.addAction(act_model)
                act_cred = QAction("🔑 " + t("child.cred_menu"), self)
                act_cred.triggered.connect(lambda: self._child_cred(c))
                menu.addAction(act_cred)
                act_cron = QAction("⏰ " + t("child.cron_menu"), self)
                act_cron.triggered.connect(lambda: self._child_cron(c))
                menu.addAction(act_cron)
                act_upd = QAction("⬆ " + t("child.update_menu"), self)
                act_upd.triggered.connect(lambda: self._update_child(c))
                menu.addAction(act_upd)
                if ((c.get("version") or {}).get("update") or {}).get("tail"):
                    act_said = QAction("📄 " + t("child.up_log"), self)
                    act_said.triggered.connect(lambda: _CopyableResult(
                        self, t("child.up_log_title", name=c.get("handle", "")), child_tip(c)).exec())
                    menu.addAction(act_said)
            act_key = QAction("🔑 " + t("fed.new_key_menu"), self)
            act_key.triggered.connect(lambda: self._new_key(c))
            menu.addAction(act_key)
            menu.addSeparator()

        act_perms = QAction("⚙ " + t("fed.edit_perms"), self)
        act_perms.triggered.connect(lambda: self._edit_permissions(c))
        menu.addAction(act_perms)
        if c.get("status") == "accepted":
            act_lend = QAction("📊 " + t("fed.lend_menu"), self)
            act_lend.triggered.connect(lambda: self._lend_dialog(c))
            menu.addAction(act_lend)

        menu.addSeparator()
        is_child = c.get("kind") == "child"
        rm_label = (t("fed.revoke_child")) if is_child else (t("fed.remove"))
        act_remove = QAction(rm_label, self)
        act_remove.triggered.connect(lambda: self._remove(c))
        menu.addAction(act_remove)

        menu.exec(self.list.mapToGlobal(pos))

    def _child_card(self, c):
        dlg = _ChildCardDialog(self, c)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._run("fed_child_card", {"handle": c.get("handle", ""), **dlg.values()}, self._on_child_card)

    def _on_child_card(self, data):
        if isinstance(data, dict) and data.get("error"):
            QMessageBox.warning(self, t("child.card_menu"), data["error"])
        self._run("fed_list_contacts", {}, self._on_contacts)

    def _child_model(self, c):
        handle = c.get("handle", "")
        dlg = _ChildModelDialog(self, handle, self._pool_models())
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._run("fed_child_model", {"handle": handle, **dlg.values()},
                  self._on_child_model)

    def _child_cred(self, c):
        _ChildCredDialog(self, c.get("handle", ""), self._mcp_url).exec()

    def _child_cron(self, c):
        _ChildCronDialog(self, c.get("handle", ""), self._mcp_url).exec()

    def _update_child(self, c):
        handle = c.get("handle", "")
        self._run("fed_update_child", {"handle": handle}, self._on_update_child)

    def _on_update_child(self, data):
        data = data if isinstance(data, dict) else {}
        if data.get("error"):
            QMessageBox.warning(self, t("child.update_menu"), data["error"])
        self._run("fed_list_contacts", {}, self._on_contacts)

    def _on_child_model(self, data):
        data = data if isinstance(data, dict) else {}
        if data.get("error"):
            QMessageBox.warning(self, t("child.model_menu"), data["error"])
        else:
            QMessageBox.information(self, t("child.model_menu"),
                                    t("child.model_sent", name=data.get("child", ""),
                                      model=data.get("model", "")))

    def _browse_lent(self, c):
        handle = c.get("handle", "")

        def done(data):
            data = data or {}
            dlg = QDialog(self)
            dlg.setWindowTitle(t("fed.lent_dlg_title", handle=handle))
            dlg.setMinimumSize(560, 340)
            dlg.setStyleSheet("QDialog { background:#0e171a; }")
            lay = QVBoxLayout(dlg)
            head = QLabel()
            head.setWordWrap(True)
            head.setStyleSheet("QLabel { color:#e6edf7; font-size:13px; }")
            lay.addWidget(head)
            lst = QListWidget()
            lst.setStyleSheet("QListWidget { background:#070c0d; color:#e6edf7; "
                              "border:1px solid #1d2f36; border-radius:8px; }"
                              "QListWidget::item { padding:6px; }")
            lay.addWidget(lst, 1)
            models = data.get("models") or []
            if data.get("error"):
                head.setText(t("fed.lent_offline", handle=handle)
                             if data.get("code") == "offline"
                             else t("fed.lent_err", err=str(data.get("error"))[:200]))
                lst.setEnabled(False)
            elif not models:
                head.setText(t("fed.lent_none", handle=handle))
                lst.setEnabled(False)
            else:
                head.setText(t("fed.lent_level", level=t("fed.perm_" + data.get("level", "no"))
                               if data.get("level") in ("auto", "review", "no")
                               else str(data.get("level") or "?")))
            for m in models:
                bits = [f"{m.get('alias', '?')}  ·  {m.get('model') or '?'}"]
                if m.get("profile"):
                    bits.append(str(m["profile"])[:80])
                if m.get("context_length"):
                    bits.append(t("fed.lent_ctx", n=int(m["context_length"]) // 1000))
                if m.get("vision"):
                    bits.append(t("fed.lent_sees"))
                if m.get("in_pool"):
                    bits.append("✓ " + t("fed.lent_in_pool", alias=m["in_pool"]))
                it = QListWidgetItem("   ·   ".join(bits))
                it.setData(Qt.ItemDataRole.UserRole, m)
                lst.addItem(it)
            btns = QDialogButtonBox()
            add = btns.addButton(t("fed.lent_add"), QDialogButtonBox.ButtonRole.AcceptRole)
            rem = btns.addButton(t("fed.lent_remove"), QDialogButtonBox.ButtonRole.ActionRole)
            btns.addButton(QDialogButtonBox.StandardButton.Close)
            add.setEnabled(False)
            rem.setEnabled(False)
            lay.addWidget(btns)

            def _pick(*_a):
                it = lst.currentItem()
                m = it.data(Qt.ItemDataRole.UserRole) if it else None
                add.setEnabled(bool(m) and not m.get("in_pool"))
                rem.setEnabled(bool(m) and bool(m.get("in_pool")))
            lst.currentItemChanged.connect(_pick)

            def _after(r, ok_key, **kw):
                if (r or {}).get("error"):
                    QMessageBox.warning(self, t("fed.lent_dlg_title", handle=handle),
                                        str(r.get("error"))[:300])
                    return
                QMessageBox.information(self, t("fed.lent_dlg_title", handle=handle),
                                        t(ok_key, **kw))
                self.config_changed.emit()

            def do_add():
                it = lst.currentItem()
                m = it.data(Qt.ItemDataRole.UserRole) if it else None
                if not m:
                    return
                dlg.accept()
                self._run("fed_add_lent_model", {"handle": handle, "alias": m.get("alias")},
                          lambda r, _m=m: _after(r, "fed.lent_added", model=_m.get("alias"),
                                                 handle=handle, alias=(r or {}).get("alias", "?")))

            def do_rem():
                it = lst.currentItem()
                m = it.data(Qt.ItemDataRole.UserRole) if it else None
                if not m or not m.get("in_pool"):
                    return
                dlg.accept()
                self._run("fed_remove_lent_model", {"alias": m.get("in_pool")},
                          lambda r, _m=m: _after(r, "fed.lent_removed", alias=_m.get("in_pool")))
            add.clicked.connect(do_add)
            rem.clicked.connect(do_rem)
            btns.rejected.connect(dlg.reject)
            dlg.exec()

        self._run("fed_lent_models", {"handle": handle}, done)

    def _lend_dialog(self, c):
        handle = c.get("handle", "")

        def done(data):
            data = data or {}
            dlg = QDialog(self)
            dlg.setWindowTitle(t("fed.lend_dlg_title", handle=handle))
            dlg.setMinimumSize(560, 360)
            dlg.setStyleSheet("QDialog { background:#0e171a; }")
            lay = QVBoxLayout(dlg)
            grants = (data.get("grants") or {}).get(handle) or {}
            perms = c.get("permissions") or {}
            level = ((perms.get("modelos") or {}).get("level")) or grants.get("level") or "no"
            lendable = data.get("lendable") or {}
            head = QLabel(t("fed.lend_level_line",
                            level=t("fed.perm_" + level) if level in ("auto", "review", "no") else level,
                            granted=", ".join(grants.get("granted") or []) or "—"))
            head.setWordWrap(True)
            head.setStyleSheet("QLabel { color:#e6edf7; font-size:13px; }")
            lay.addWidget(head)
            what = QLabel(t("fed.lend_lendable", names=", ".join(sorted(lendable)))
                          if lendable else t("fed.lend_lendable_none"))
            what.setWordWrap(True)
            what.setStyleSheet("QLabel { color:#e6edf7; font-size:12px; }")
            lay.addWidget(what)
            lst = QListWidget()
            lst.setStyleSheet("QListWidget { background:#070c0d; color:#e6edf7; "
                              "border:1px solid #1d2f36; border-radius:8px; }"
                              "QListWidget::item { padding:5px; }")
            lay.addWidget(lst, 1)
            for r in data.get("live") or []:
                if r.get("peer") == handle:
                    lst.addItem("⇅ " + t("fed.lend_live_row", alias=r.get("alias", "?"),
                                         age=r.get("age_s", 0)))
            rows = [r for r in (data.get("usage") or []) if r.get("peer") == handle]
            if rows:
                lst.addItem(t("fed.lend_usage_head", handle=handle))
                for r in rows:
                    lst.addItem("    " + t("fed.lend_usage_row", day=r.get("day", "?"),
                                           alias=r.get("alias", "?"), calls=r.get("calls", 0),
                                           prompt=_fmt_k(r.get("prompt", 0)),
                                           completion=_fmt_k(r.get("completion", 0))))
            elif not (data.get("live") or []):
                lst.addItem(t("fed.lend_usage_none"))
            btns = QDialogButtonBox()
            rev = btns.addButton(t("fed.lend_revoke"), QDialogButtonBox.ButtonRole.ActionRole)
            rev.setEnabled(bool(grants.get("granted")))
            btns.addButton(QDialogButtonBox.StandardButton.Close)
            lay.addWidget(btns)

            def do_revoke():
                dlg.accept()
                self._run("fed_revoke_lent_model", {"handle": handle},
                          lambda r: QMessageBox.information(
                              self, t("fed.lend_dlg_title", handle=handle),
                              t("fed.lend_revoked", handle=handle)
                              if not (r or {}).get("error") else str(r.get("error"))[:200]))
            rev.clicked.connect(do_revoke)
            btns.rejected.connect(dlg.reject)
            dlg.exec()

        self._run("fed_lend_usage", {}, done)

    def _browse_public(self, c):
        handle = c.get("handle", "")

        def done(data):
            pubs = (data or {}).get("public_folders") or []
            dlg = QDialog(self)
            dlg.setWindowTitle("🌍 " + t("fed.public_dlg_title", handle=handle))
            dlg.setMinimumSize(420, 300)
            lay = QVBoxLayout(dlg)
            lst = QListWidget()
            if not pubs:
                lst.addItem(t("fed.public_none"))
                lst.setEnabled(False)
            for p in pubs:
                it = QListWidgetItem(f"📂 {p.get('folder_name', '?')}")
                it.setData(Qt.ItemDataRole.UserRole, p)
                lst.addItem(it)
            lay.addWidget(lst, 1)
            btns = QDialogButtonBox()
            sub = btns.addButton(t("fed.subscribe"),
                                 QDialogButtonBox.ButtonRole.AcceptRole)
            btns.addButton(QDialogButtonBox.StandardButton.Close)
            sub.setEnabled(bool(pubs))
            lay.addWidget(btns)

            def do_sub():
                it = lst.currentItem()
                p = it.data(Qt.ItemDataRole.UserRole) if it else None
                if not p:
                    return
                self._run("fed_subscribe_folder",
                          {"handle": handle, "folder_id": p.get("folder_id")},
                          lambda r: QMessageBox.information(
                              self, "🌍",
                              t("fed.subscribed_ok",
                                folder=p.get("folder_name", "?"),
                                handle=handle)
                              if not (r or {}).get("error")
                              else str(r.get("error"))[:200]))
                dlg.accept()
            sub.clicked.connect(do_sub)
            btns.rejected.connect(dlg.reject)
            dlg.exec()

        self._run("fed_public_folders", {"handle": handle}, done)

    def _on_add_child(self):
        dlg = _LocalChildDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.pilot.running(t("child.add_designing"))
        w = _PostWorker(f"{self._mcp_url}/child/design", dlg.values(), 300)
        w.done.connect(self._on_child_designed)
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _on_child_designed(self, data):
        self.pilot.done()
        data = data if isinstance(data, dict) else {}
        if data.get("error") or not data.get("child"):
            QMessageBox.warning(self, t("child.add_title"),
                                data.get("error") or json.dumps(data)[:400])
            return
        self.refresh()
        self.edit_local_child({"handle": data["child"]["name"], "local": True})

    def _on_add_box_child(self):
        w = _PostWorker(f"{self._mcp_url}/child/gpu", None, 30)
        w.done.connect(self._open_box_child)
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _open_box_child(self, gpu):
        gpu = gpu if isinstance(gpu, dict) and not gpu.get("error") else {}
        dlg = _BoxChildDialog(self, self._pool_models(), gpu)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        self.pilot.running(t("child.box_starting") if v["launch"] else t("child.box_making"))
        self._run("fed_spawn_child", v, self._on_box_child)

    def _on_box_child(self, data):
        self.pilot.done()
        data = data if isinstance(data, dict) else {}
        if data.get("error"):
            QMessageBox.warning(self, t("child.box_title"), data["error"])
            return
        _CopyableResult(self, t("child.box_title"),
                        data.get("message") or json.dumps(data, indent=1)).exec()
        self.refresh()

    def _on_add(self):
        dlg = _AddContactDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        handle, trust = dlg.values()
        if not handle:
            return
        self._run("fed_add_contact", {"handle": handle, "trust_level": trust},
                  self._on_added)

    def _on_added(self, data):
        if data.get("error"):
            QMessageBox.warning(self, t("fed.msg_add_title"), data["error"])
            return
        QMessageBox.information(self, t("fed.msg_add_title"),
                               data.get("message", t("fed.request_sent")))
        self.refresh()

    def _verify(self, c):
        handle = c.get("handle", "")
        self._run("fed_safety_code", {"handle": handle},
                  lambda data, h=handle: self._on_safety_code(h, data))

    def _on_safety_code(self, handle, data):
        data = data if isinstance(data, dict) else {}
        if data.get("error"):
            QMessageBox.warning(self, t("fed.verify_title", handle=handle), data["error"])
            return
        box = QMessageBox(self)
        box.setWindowTitle(t("fed.verify_title", handle=handle))
        box.setText(t("fed.verify_body", handle=handle) + "\n\n"
                    + str(data.get("safety_code", "")) + "\n\n"
                    + (t("fed.verify_is_verified") if data.get("verified")
                       else t("fed.verify_not_yet")))
        box.setIcon(QMessageBox.Icon.Information)
        if data.get("verified"):
            act = box.addButton(t("fed.verify_unmark"), QMessageBox.ButtonRole.DestructiveRole)
        else:
            act = box.addButton(t("fed.verify_mark"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is not act:
            return
        verified = not data.get("verified")

        def work():
            try:
                import requests as _rq
                r = _rq.post(f"{self._mcp_url}/fed/contact-verified",
                             json={"handle": handle, "verified": verified}, timeout=30)
                return r.json() if r.status_code == 200 else {"error": f"[{r.status_code}]"}
            except Exception as e:
                return {"error": str(e)}
        w = _McpWorker(lambda _tool, _args: work(), "", {})
        w.done.connect(lambda res: (QMessageBox.warning(self, t("fed.verify_title", handle=handle),
                                                        res.get("error"))
                                    if isinstance(res, dict) and res.get("error")
                                    else self.refresh()))
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _mcp_json(self, method, path, **kw):
        try:
            import requests as _rq
            r = getattr(_rq, method)(f"{self._mcp_url}{path}", timeout=30, **kw)
            return r.json() if r.status_code == 200 else {"error": f"[{r.status_code}]"}
        except Exception as e:
            return {"error": str(e)}

    def _new_key(self, c):
        handle = c.get("handle", "")
        w = _McpWorker(lambda _t, _a: self._mcp_json(
            "get", "/fed/contact-key-change", params={"handle": handle}), "", {})
        w.done.connect(lambda res, h=handle: self._on_key_change(h, res))
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _on_key_change(self, handle, data):
        data = data if isinstance(data, dict) else {}
        title = t("fed.new_key_title", handle=handle)
        if data.get("error"):
            QMessageBox.warning(self, title, data["error"])
            return
        if not data.get("changed"):
            QMessageBox.information(self, title, t("fed.new_key_same", handle=handle))
            return
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(t("fed.new_key_body", handle=handle) + "\n\n"
                    + t("fed.new_key_old") + "  " + str(data.get("old_fp", "")) + "\n"
                    + t("fed.new_key_new") + "  " + str(data.get("new_fp", "")))
        act = box.addButton(t("fed.new_key_accept"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is not act:
            return
        fp = data.get("new_fp", "")
        w = _McpWorker(lambda _t, _a: self._mcp_json(
            "post", "/fed/contact-accept-key", json={"handle": handle, "new_fp": fp}), "", {})
        w.done.connect(lambda res: (QMessageBox.warning(self, title, res.get("error"))
                                    if isinstance(res, dict) and res.get("error")
                                    else self.refresh()))
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    def _accept(self, c):
        self._run("fed_accept_contact", {"handle": c["handle"]}, self._on_generic)

    def _remove(self, c):
        handle = c["handle"]
        is_child = c.get("kind") == "child"
        title = t("fed.revoke_child") if is_child else t("fed.remove")
        msg = (t("fed.revoke_child_confirm", handle=handle) if is_child
               else t("fed.remove_confirm", handle=handle))
        r = QMessageBox.question(self, title, msg)
        if r != QMessageBox.StandardButton.Yes:
            return
        tool = "fed_revoke_child" if is_child else "fed_remove_contact"
        self._run(tool, {"handle": handle}, self._on_removed)

    def _on_removed(self, data):
        if data.get("error"):
            QMessageBox.warning(self, t("fed.remove"), data["error"])
        self.refresh()

    def edit_local_child(self, c):
        name = c.get("handle", "")
        kids = (self._sync("child_list", {}) or {}).get("children") or []
        pack = next((k for k in kids if k.get("name") == name), None)
        if pack is None:
            QMessageBox.warning(self, t("child.edit_menu"),
                                t("child.edit_gone", name=name))
            self.refresh()
            return
        folders = (self._sync("list_categories", {}) or {}).get("categories") or []
        projects = (self._sync("list_todo_projects", {}) or {}).get("projects") or []
        nodes = [c.get("handle") for c in
                 ((self._sync("fed_list_children", {}) or {}).get("children") or [])
                 if isinstance(c, dict) and c.get("handle")]
        dlg = _ChildPackDialog(self, pack, folders, self._pool_models(),
                               projects, nodes)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        res = self._sync("child_teach", {"name": name, **v}) or {}
        if res.get("error"):
            QMessageBox.warning(self, t("child.edit_menu"), res["error"])
        elif res.get("warning"):
            QMessageBox.information(self, t("child.edit_menu"), res["warning"])
        self.refresh()

    def _pool_models(self):
        try:
            return [m for m in (self._models_fn() or []) if m]
        except Exception:
            return []

    def _sync(self, tool, args):
        try:
            raw = self._mcp_call(tool, args)
            if isinstance(raw, str) and raw.lstrip().startswith("❌"):
                return {"error": raw.lstrip()[1:].strip()}
            if isinstance(raw, str):
                raw = json.loads(raw)
            return raw if isinstance(raw, dict) else {}
        except Exception as e:
            return {"error": str(e)}

    def _delete_local_child(self, c):
        name = c.get("handle", "")
        if QMessageBox.question(
                self, t("fed.delete_child_local"),
                t("fed.delete_child_confirm", name=name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._run("child_delete", {"name": name}, self._on_removed)

    def _edit_permissions(self, c):
        if not c:
            return
        dlg = _PermissionsDialog(self, c)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        perms = dlg.get_perms()
        self._perm_pending = len(perms)
        self._perm_error = None
        for rt, p in perms.items():
            self._run("fed_set_permissions",
                      {"handle": c["handle"], "resource_type": rt, "perms": p},
                      self._on_perm_saved)

    def _on_perm_saved(self, data):
        if data.get("error"):
            self._perm_error = data["error"]
        self._perm_pending = getattr(self, "_perm_pending", 1) - 1
        if self._perm_pending <= 0:
            if self._perm_error:
                QMessageBox.warning(self, t("fed.msg_perms_title"), self._perm_error)
            else:
                QMessageBox.information(self, t("fed.msg_perms_title"), t("fed.perms_updated"))
            self.refresh()

    def _on_generic(self, data):
        if data.get("error"):
            QMessageBox.warning(self, t("fed.msg_perms_title"), data["error"])
            return
        QMessageBox.information(self, t("fed.msg_perms_title"),
                               data.get("message", t("fed.perms_updated")))
        self.refresh()
