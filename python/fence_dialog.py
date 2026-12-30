import os

from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QWidget, QHBoxLayout, QLabel, QCheckBox,
                             QListWidget, QFileDialog)
from PyQt6.QtCore import Qt

import kit
from tools_firewall import _FS_NAME, _FS_DESC

try:
    from hoplita_i18n import t
except Exception:
    def t(k, **kw):
        return k


class FenceDialog(QDialog):
    def __init__(self, parent, tab_title, fence, state, project="", default=None):
        super().__init__(parent)
        was, fence = bool(fence), dict(fence or default or {})
        self._state = dict(state or {})
        self.setWindowTitle(t("fence.title", tab=tab_title or ""))
        self.setModal(True)
        self.resize(760, 700)
        self.setStyleSheet("QDialog { background:#0b1214; } "
                           "QCheckBox { color:#e6edf7; } "
                           "QListWidget { background:#0f1a1e; color:#e6edf7; "
                           "border:1px solid #1d2f36; border-radius:8px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        head = QLabel(t("fence.title", tab=tab_title or ""))
        head.setStyleSheet(f"color:#e6edf7; font-size:{_FS_NAME + 2}px; font-weight:600;")
        lay.addWidget(head)
        hint = QLabel(t("fence.hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:#a9b6b5; font-size:{_FS_DESC}px;")
        lay.addWidget(hint)
        if not self._state.get("ok"):
            warn = QLabel("⚠ " + t("fence.unavailable", why=self._state.get("why") or "?"))
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color:#f2c14e; font-size:{_FS_DESC}px;")
            lay.addWidget(warn)
        self.on = QCheckBox(t("fence.on"))
        self.on.setChecked(was)
        lay.addWidget(self.on)
        lbl = QLabel(t("fence.folders"))
        lbl.setStyleSheet(f"color:#d3dcdb; font-size:{_FS_DESC}px;")
        lay.addWidget(lbl)
        self.folders = QListWidget()
        for p in fence.get("write") or []:
            self.folders.addItem(p)
        lay.addWidget(self.folders, 1)
        from hoplita_fence import git_dir_outside
        git = git_dir_outside(project) if project else ""
        always = QLabel(t("fence.always", project=(project or t("fence.no_project"))
                          + (t("fence.its_git", path=git) if git else "")))
        always.setWordWrap(True)
        always.setStyleSheet(f"color:#a9b6b5; font-size:{_FS_DESC}px;")
        lay.addWidget(always)
        lay.addLayout(self._buttons(self.folders))
        self.hide_box = QWidget()
        hl = QVBoxLayout(self.hide_box)
        hl.setContentsMargins(0, 6, 0, 0)
        hl.setSpacing(10)
        lbl = QLabel(t("fence.hide_folders"))
        lbl.setStyleSheet(f"color:#d3dcdb; font-size:{_FS_DESC}px;")
        hl.addWidget(lbl)
        self.hidden = QListWidget()
        for p in fence.get("hide") or []:
            self.hidden.addItem(p)
        hl.addWidget(self.hidden, 1)
        needed = QLabel(t("fence.hide_note"))
        needed.setWordWrap(True)
        needed.setStyleSheet(f"color:#a9b6b5; font-size:{_FS_DESC}px;")
        hl.addWidget(needed)
        row = self._buttons(self.hidden)
        self.b_home = kit.button(t("fence.hide_home"))
        self.b_home.clicked.connect(lambda: self._put(self.hidden, os.path.expanduser("~")))
        row.insertWidget(1, self.b_home)
        hl.addLayout(row)
        self.hide_box.setVisible(bool(self._state.get("hide")) or not self._state.get("ok"))
        lay.addWidget(self.hide_box, 1)
        self.net = QCheckBox(t("fence.net"))
        self.net.setChecked(bool(fence.get("net", True)))
        if self._state.get("ok") and not self._state.get("net"):
            self.net.setChecked(True)
            self.net.setEnabled(False)
            self.net.setToolTip(self._state.get("why") or "")
        lay.addWidget(self.net)
        note = QLabel(t("fence.restart_note"))
        note.setWordWrap(True)
        note.setStyleSheet(f"color:#a9b6b5; font-size:{_FS_DESC}px;")
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addStretch()
        b_cancel = kit.button(t("fwtab.cancel"))
        b_cancel.clicked.connect(self.reject)
        b_save = kit.button(t("fwtab.save"), "accent")
        b_save.setDefault(True)
        b_save.clicked.connect(self.accept)
        row.addWidget(b_cancel)
        row.addWidget(b_save)
        lay.addLayout(row)
        self._toggle()
        self.on.toggled.connect(self._toggle)

    def _buttons(self, folders):
        row = QHBoxLayout()
        add = kit.button(t("fence.add"))
        add.clicked.connect(lambda: self._put(folders, QFileDialog.getExistingDirectory(
            self, t("fence.add"), os.path.expanduser("~"))))
        rm = kit.button(t("fence.remove"))
        rm.clicked.connect(lambda: [folders.takeItem(folders.row(i)) for i in folders.selectedItems()])
        lit = lambda: rm.setEnabled(bool(folders.selectedItems()))
        folders.itemSelectionChanged.connect(lit)
        lit()
        row.addWidget(add)
        row.addWidget(rm)
        row.addStretch()
        return row

    def _toggle(self):
        on = self.on.isChecked()
        self.folders.setEnabled(on)
        self.hide_box.setEnabled(on)
        if self.net.toolTip() == "":
            self.net.setEnabled(on)

    @staticmethod
    def _put(folders, d):
        if d and not folders.findItems(d, Qt.MatchFlag.MatchExactly):
            folders.addItem(d)

    def fence(self):
        if not self.on.isChecked():
            return None
        hide = [self.hidden.item(i).text() for i in range(self.hidden.count())]
        return dict({"write": [self.folders.item(i).text() for i in range(self.folders.count())],
                     "net": self.net.isChecked()}, **({"hide": hide} if hide else {}))
