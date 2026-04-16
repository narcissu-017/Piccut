from __future__ import annotations

import ctypes
import sys

import tkinter as tk
from piccut.ui.main_window import MainWindow

try:
    from tkinterdnd2 import TkinterDnD
except Exception:
    TkinterDnD = None


def enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Piccut.App")
    except Exception:
        pass

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            return


def main() -> None:
    enable_dpi_awareness()
    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    MainWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
