import ctypes
import os
import sys


def front_app():
    try:
        from ctypes import wintypes as W
        user, kernel, ver = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.version
        user.GetForegroundWindow.restype = W.HWND
        kernel.OpenProcess.restype = W.HANDLE
        kernel.CloseHandle.argtypes = [W.HANDLE]
        kernel.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
        user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        pid = W.DWORD()
        user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(pid))
        if not pid.value or pid.value == os.getpid():
            return ""
        handle = kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        path, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
        got = kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(n))
        kernel.CloseHandle(handle)
        if not got:
            return ""
        return _described(ver, path.value) or os.path.splitext(os.path.basename(path.value))[0]
    except Exception as e:
        print(f"[WINDOWS] the program in front: {e}", file=sys.stderr)
        return ""


def _described(ver, path):
    size = ver.GetFileVersionInfoSizeW(path, None)
    data = ctypes.create_string_buffer(size or 1)
    if not size or not ver.GetFileVersionInfoW(path, 0, size, data):
        return ""
    at, n = ctypes.c_void_p(), ctypes.c_uint()
    if not ver.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(at), ctypes.byref(n)) or n.value < 4:
        return ""
    lang, page = ctypes.cast(at, ctypes.POINTER(ctypes.c_ushort))[0:2]
    if not ver.VerQueryValueW(data, f"\\StringFileInfo\\{lang:04x}{page:04x}\\FileDescription",
                              ctypes.byref(at), ctypes.byref(n)) or not n.value:
        return ""
    return ctypes.wstring_at(at).strip()
