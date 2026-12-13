"""Shared window lifecycle and atomic composite rendering helpers for CustomTkinter."""

from contextlib import contextmanager
import ctypes
import sys
import tkinter as tk
from typing import Iterator
import customtkinter as ctk

_WM_SETREDRAW = 0x000B
_RDW_INVALIDATE = 0x0001
_RDW_ERASE = 0x0004
_RDW_ALLCHILDREN = 0x0080
_RDW_UPDATENOW = 0x0100
_RDW_FRAME = 0x0400


@contextmanager
def atomic_redraw_scope(widget: tk.Misc) -> Iterator[None]:
    """
    Suppress Win32 HWND repaints on mapped CustomTkinter containers while complex
    widget trees or multi-row tables are built/swapped, then flush one composite repaint.
    Safely degrades to a normal layout pass when unmapped, headless, or non-Windows.
    """
    locked_hwnd = None
    if sys.platform.startswith("win") and widget is not None:
        try:
            if widget.winfo_exists() and widget.winfo_ismapped():
                hwnd = int(widget.winfo_id())
                if hwnd > 0:
                    ctypes.windll.user32.SendMessageW(hwnd, _WM_SETREDRAW, 0, 0)
                    locked_hwnd = hwnd
        except Exception:
            locked_hwnd = None

    try:
        yield
    finally:
        if locked_hwnd is not None:
            try:
                if widget.winfo_exists():
                    widget.update_idletasks()
            except Exception:
                pass
            try:
                user32 = ctypes.windll.user32
                user32.SendMessageW(locked_hwnd, _WM_SETREDRAW, 1, 0)
                flags = _RDW_ERASE | _RDW_FRAME | _RDW_INVALIDATE | _RDW_ALLCHILDREN | _RDW_UPDATENOW
                user32.RedrawWindow(locked_hwnd, None, None, flags)
            except Exception:
                pass


def prepare_atomic_tabs(tabview: ctk.CTkTabview) -> None:
    """Wrap CTkTabview tab switches so all tab widgets map and paint atomically together."""
    if tabview is None or getattr(tabview, "_ems_atomic_tabs_bound", False):
        return
    tabview._ems_atomic_tabs_bound = True

    orig_set = tabview.set

    def _atomic_set(name: str) -> None:
        with atomic_redraw_scope(tabview):
            orig_set(name)
            try:
                tabview.update_idletasks()
            except Exception:
                pass

    tabview.set = _atomic_set

    seg = getattr(tabview, "_segmented_button", None)
    if seg is not None:
        orig_seg_cb = seg.cget("command") if callable(getattr(seg, "cget", None)) else None

        def _atomic_seg_cmd(value: str) -> None:
            with atomic_redraw_scope(tabview):
                if orig_seg_cb:
                    orig_seg_cb(value)
                try:
                    tabview.update_idletasks()
                except Exception:
                    pass

        if orig_seg_cb is not None:
            seg.configure(command=_atomic_seg_cmd)


def finish_atomic_dialog(dialog: ctk.CTkToplevel) -> None:
    """Reveal a withdrawn CTkToplevel only after all widgets and geometry are finalized."""
    if dialog is None:
        return
    try:
        if not dialog.winfo_exists():
            return
        dialog.update_idletasks()
        dialog.deiconify()
        dialog.lift()
    except Exception:
        pass


def apply_maximized_state(window: ctk.CTk) -> None:
    """Apply maximized window state safely across desktop platforms while keeping titlebar controls."""
    if getattr(window, "_is_destroyed", False):
        return
    try:
        if not window.winfo_exists():
            return
        if window.state() == "withdrawn":
            return
    except Exception:
        return

    try:
        if sys.platform.startswith("win"):
            if window.state() != "zoomed":
                window.state("zoomed")
        elif sys.platform.startswith("linux"):
            window.attributes("-zoomed", True)
    except Exception:
        pass


def configure_maximized_startup(window: ctk.CTk) -> None:
    """Configure initial and post-map maximized state so CTk mainloop deiconify does not un-maximize."""
    try:
        if sys.platform.startswith("win"):
            if hasattr(window, "_state_before_windows_set_titlebar_color"):
                window._state_before_windows_set_titlebar_color = "zoomed"
            window.state("zoomed")
        elif sys.platform.startswith("linux"):
            window.attributes("-zoomed", True)
    except Exception:
        pass

    window.after(0, lambda: apply_maximized_state(window))
    window.after(50, lambda: apply_maximized_state(window))
