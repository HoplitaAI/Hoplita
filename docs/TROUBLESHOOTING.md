# Troubleshooting

For the federation's messages, see [FEDERATION.md, 8](FEDERATION.md#8-troubleshooting).

## The window, the canvas and the tray

### System libraries for the canvas (QtWebEngine)

The canvas/dashboards use QtWebEngine (embedded Chromium). The `PyQt6-WebEngine` pip package
ships the Python binding, but Chromium also needs SYSTEM libraries that pip does not provide.
`install.py --system-libs` installs them for your distro; by hand:

```bash
# Debian/Ubuntu
sudo apt install libnss3 libnspr4 libxcomposite1 libxdamage1 \
  libxrandr2 libxtst6 libxkbcommon0 libgbm1 libasound2 libxshmfence1 \
  libegl1 libgl1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
  libxcb-keysyms1 libxcb-render-util0 libxcb-shape0 fonts-liberation

# RHEL/Rocky/Alma/Fedora
sudo dnf install nss nspr libXcomposite libXdamage libXrandr libXtst \
  libxkbcommon mesa-libgbm alsa-lib libxshmfence libglvnd-egl \
  libglvnd-opengl xcb-util-cursor xcb-util-image xcb-util-keysyms \
  xcb-util-renderutil xcb-util-wm
```

Quick check (with the venv active):

```bash
python -c "from PyQt6.QtWebEngineWidgets import QWebEngineView; print('OK')"
```
- `No module named ...` → the pip package is missing: `pip install PyQt6-WebEngine`
- `libXXX.so: cannot open ...` → the system libraries above are missing

### System tray icon does not appear

Missing StatusNotifierItem support. `install.py --system-libs` installs libappindicator, but
some desktops need more:

- **KDE Plasma**: usually works out of the box. If not, install `libappindicator-gtk3` (RHEL)
  or `libayatana-appindicator3-1` (Debian).
- **GNOME**: it has no tray of its own and needs the AppIndicator extension
  (Ubuntu ships it enabled) — `sudo apt install gnome-shell-extension-appindicator`
  or `sudo dnf install gnome-shell-extension-appindicator`, then enable it in
  *Extensions* and log in again.

Without a tray HOPLITA still runs: there is simply no icon, alerts come as a
dialog with their sound, and the window's ✕ quits instead of hiding to the tray.
Quitting stops the scheduled jobs too, since the scheduler lives in the window.

```bash
python -c "from PyQt6.QtWidgets import QApplication,QSystemTrayIcon; \
  a=QApplication([]); print('tray:', QSystemTrayIcon.isSystemTrayAvailable())"
```
`False` means the desktop has no tray support.

### Blank canvas / "Failed to create GBM buffer"

Chromium uses the GPU by default. On a VM with a virtual GPU (vmwgfx, virtio…) it logs
"Failed to create GBM buffer" and falls back to EGL and then to software on its own — a
recoverable fallback, not a failure. HOPLITA does not guess which mode will work: it lets
Chromium adapt and only lowers its log level (`--log-level=3`) so those warnings do not flood
the console. If the canvas still shows blank, force a mode yourself:

| Variable | Effect |
|---|---|
| `HOPLITA_FORCE_SOFTWARE=1` | force software rendering (`--disable-gpu`, `--disable-gpu-compositing`, `LIBGL_ALWAYS_SOFTWARE=1`) |
| `QTWEBENGINE_CHROMIUM_FLAGS="..."` | full control, passed through as-is |

Running as root adds `--no-sandbox` automatically (Chromium cannot create its sandbox as root).

```bash
HOPLITA_FORCE_SOFTWARE=1 python hoplita-gui.py
```

For a real GPU under VMware, enable "Accelerate 3D graphics" in the VM settings.
