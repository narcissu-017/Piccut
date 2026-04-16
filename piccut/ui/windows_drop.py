from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
from typing import Callable


WM_DROPFILES = 0x0233
GWL_WNDPROC = -4

shell32 = ctypes.windll.shell32
user32 = ctypes.windll.user32

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.PYFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CallWindowProcW.restype = LRESULT
shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
shell32.DragQueryFileW.restype = wintypes.UINT
shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
shell32.DragAcceptFiles.restype = None
shell32.DragFinish.argtypes = [wintypes.HANDLE]
shell32.DragFinish.restype = None


class WindowsFileDrop:
    def __init__(self, hwnd: int, on_files: Callable[[list[Path]], None]) -> None:
        self.hwnd = hwnd
        self.on_files = on_files
        self._wndproc_ref = self._build_wndproc()
        self._old_wndproc = user32.SetWindowLongPtrW(hwnd, GWL_WNDPROC, ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value)
        shell32.DragAcceptFiles(hwnd, True)

    def _extract_files(self, hdrop: int) -> list[Path]:
        count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
        files: list[Path] = []
        for index in range(count):
            length = shell32.DragQueryFileW(hdrop, index, None, 0)
            buffer = ctypes.create_unicode_buffer(length + 1)
            shell32.DragQueryFileW(hdrop, index, buffer, length + 1)
            files.append(Path(buffer.value))
        return files

    def _build_wndproc(self):
        def _proc(hwnd, msg, wparam, lparam):
            if msg == WM_DROPFILES:
                try:
                    files = self._extract_files(wparam)
                finally:
                    shell32.DragFinish(wparam)
                self.on_files(files)
                return 0
            return user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)

        return WNDPROC(_proc)

    def close(self) -> None:
        if self.hwnd and self._old_wndproc:
            user32.SetWindowLongPtrW(self.hwnd, GWL_WNDPROC, self._old_wndproc)
            shell32.DragAcceptFiles(self.hwnd, False)
            self._old_wndproc = None
