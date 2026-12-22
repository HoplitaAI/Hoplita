import json
import os
import subprocess
import sys
import time

from hoplita_i18n import t


class _Cancelled(Exception):
    pass


def ask(kind, note=""):
    try:
        return _ask_here(kind, note)
    except _Cancelled:
        return None


def ask_apart(kind, note=""):
    import hoplita_i18n
    p = subprocess.run([sys.executable, os.path.abspath(__file__)],
                       input=json.dumps({"kind": kind, "note": note, "lang": hoplita_i18n._lang}),
                       stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])["password"]
    except (IndexError, KeyError, ValueError):
        raise RuntimeError(f"the password window ended with no answer (code {p.returncode})")


def _ask_here(kind, note):
    from PyQt6.QtWidgets import QApplication, QInputDialog, QLineEdit
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(
        "QInputDialog, QDialog { background:#0b1214; }"
        "QLabel { color:#e6edf7; font-size:13px; }"
        "QLineEdit { background:#0e171a; color:#e9efee; border:1px solid "
        "#1d2f36; border-radius:8px; padding:8px 10px; font-size:13px; }"
        "QLineEdit:focus { border-color:#eecb88; }"
        "QPushButton { background:transparent; color:#e6edf7; border:1px solid #2a4049; "
        "border-radius:8px; padding:6px 18px; font-weight:600; }"
        "QPushButton:hover { background:#131f23; }")
    from PyQt6.QtCore import Qt as _Qt, QTimer as _QT
    dlg = QInputDialog()
    dlg.setWindowTitle("HOPLITA")
    dlg.setTextEchoMode(QLineEdit.EchoMode.Password)
    dlg.setWindowFlag(_Qt.WindowType.WindowStaysOnTopHint, True)

    def _front():
        dlg.raise_()
        dlg.activateWindow()
        if sys.platform == "darwin":
            import mac_dialogs
            mac_dialogs.activate_app()
    _QT.singleShot(0, _front)
    _keep = _QT(dlg)
    _keep.timeout.connect(lambda: dlg.isActiveWindow() or _front())
    _keep.start(1500)
    _QT.singleShot(15000, _keep.stop)

    def _dispose():
        _keep.stop()
        dlg.close()
        dlg.deleteLater()
        for _ in range(6):
            app.processEvents()
            app.sendPostedEvents()
            time.sleep(0.05)

    def _ask(label):
        dlg.setTextValue("")
        dlg.setLabelText(label)
        from PyQt6.QtWidgets import QLabel as _QL
        dlg.sizeHint()
        for _lb in dlg.findChildren(_QL):
            _lb.setWordWrap(True)
        dlg.setFixedWidth(460)
        try:
            import sheet
            sheet.dress(dlg)
        except Exception as e:
            print(f"[VAULT] plain dialog: {e}", file=sys.stderr)
        ok_pressed = dlg.exec() == 1
        if not ok_pressed:
            raise _Cancelled
        return dlg.textValue()

    if kind == "known":
        _r = _ask((note + "\n\n" if note else "") + t("mcp.vault_prompt_known"))
        _dispose()
        return _r
    if kind == "join":
        import html as _html_mod
        dlg.setWindowTitle(t("mcp.vault_join_title"))
        _r = _ask('<p style="color:#e9efee;font-weight:bold;font-size:15px;">'
                    + _html_mod.escape(t("mcp.vault_join_head")) + "</p><p>"
                    + _html_mod.escape(t("mcp.vault_join")) + "</p>"
                    + ('<p style="color:#f87171;">' + _html_mod.escape(note) + "</p>" if note else "")
                    + "<p>" + _html_mod.escape(t("mcp.vault_join_prompt")) + "</p>")
        _dispose()
        return _r
    import html as _html_mod
    dlg.setWindowTitle(t("mcp.vault_new_title"))
    _warn = ('<p style="color:#fbbf24;font-weight:bold;font-size:15px;">'
             + _html_mod.escape(t("mcp.vault_new_head")) + "</p><p>"
             + _html_mod.escape(t("mcp.vault_new")) + "</p>")
    _note = note
    while True:
        p1 = _ask(_warn + ('<p style="color:#f87171;">' + _html_mod.escape(_note) + "</p>" if _note else "")
                  + "<p>" + _html_mod.escape(t("mcp.vault_new_prompt")) + "</p>")
        if p1 and p1 == _ask(_warn + "<p>" + _html_mod.escape(t("mcp.vault_again")) + "</p>"):
            _dispose()
            return p1
        _note = t("mcp.vault_mismatch")


if __name__ == "__main__":
    from hoplita_i18n import load_language
    q = json.loads(sys.stdin.read())
    load_language(q["lang"])
    print(json.dumps({"password": ask(q["kind"], q["note"])}), flush=True)
