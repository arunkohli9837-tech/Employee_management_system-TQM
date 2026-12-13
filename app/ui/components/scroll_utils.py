"""
Unified Mouse-Wheel & Windows Touchpad Scroll Manager for Employee Management System.

Resolves application-wide scrolling issues across:
- CustomTkinter CTkScrollableFrame widgets (Sidebar, tables, modal forms)
- Custom dual-scrollable tk.Canvas table containers (Backup, Audit Logs, Payroll)
- Nested scrollable frames with predictable boundary handoff
- High-resolution Windows touchpad delta accumulation (small deltas != multiple of 120)
- Hover-target detection via pointer screen coordinates (winfo_containing) even when keyboard
  focus rests in another widget, plus modal grab isolation and clean <Destroy> unbinding.
"""

import sys
import tkinter as tk
from typing import Any, Dict, List, Optional, Tuple
import customtkinter as ctk


# Pixels scrolled per standard 120-unit wheel notch (calibrated for compact ~34px table rows)
PIXELS_PER_120_DELTA: float = 45.0


class _ScrollManager:
    """Singleton scroll coordinator routing wheel/touchpad events to the active hovered container."""

    def __init__(self) -> None:
        self._canvas_registry: Dict[int, Dict[str, Any]] = {}
        self._widget_to_canvas: Dict[int, tk.Canvas] = {}
        self._accumulators: Dict[Tuple[int, str], float] = {}
        self._installed_roots: set = set()
        self._ctk_patched: bool = False
        self._last_serials: Dict[str, int] = {}

    def ensure_ctk_patched(self) -> None:
        """
        Replace CustomTkinter's leaky global CTkScrollableFrame._mouse_wheel_all
        with unified routing through ScrollManager and remove CTkScrollbar.set's
        redundant global update_idletasks() bursts (runs once cleanly).
        """
        if self._ctk_patched:
            return
        self._ctk_patched = True

        manager = self

        def _unified_ctk_wheel(frame_self, event) -> Optional[str]:
            return manager.handle_wheel_event(event, source_root=frame_self)

        ctk.CTkScrollableFrame._mouse_wheel_all = _unified_ctk_wheel

        def _fast_scrollbar_set(sb_self, start_value: float, end_value: float) -> None:
            try:
                s = float(start_value)
                e = float(end_value)
            except Exception:
                return
            rounded = (round(s, 4), round(e, 4))
            if (
                getattr(sb_self, "_last_drawn_range", None) == rounded
                and getattr(sb_self, "_start_value", None) == s
                and getattr(sb_self, "_end_value", None) == e
            ):
                return
            sb_self._start_value = s
            sb_self._end_value = e
            sb_self._last_drawn_range = rounded
            canvas_obj = getattr(sb_self, "_canvas", None)
            if canvas_obj is None:
                sb_self._draw()
                return
            orig_idle = canvas_obj.update_idletasks
            canvas_obj.update_idletasks = lambda: None
            try:
                sb_self._draw()
            finally:
                canvas_obj.update_idletasks = orig_idle

        ctk.CTkScrollbar.set = _fast_scrollbar_set

    def install(self, widget_or_root: tk.Misc) -> None:
        """Install safe root-level wheel bindings once per Tk root/toplevel."""
        self.ensure_ctk_patched()
        try:
            root = widget_or_root.winfo_toplevel()
        except Exception:
            root = widget_or_root

        root_id = id(root)
        if root_id in self._installed_roots:
            return
        self._installed_roots.add(root_id)

        def _on_destroy(_ev=None) -> None:
            self._installed_roots.discard(root_id)
            self._purge_destroyed()

        root.bind("<Destroy>", _on_destroy, add=True)

        if sys.platform.startswith("linux"):
            root.bind("<Button-4>", lambda e, r=root: self.handle_wheel_event(e, source_root=r, force_delta=120), add=True)
            root.bind("<Button-5>", lambda e, r=root: self.handle_wheel_event(e, source_root=r, force_delta=-120), add=True)
            root.bind("<Shift-Button-4>", lambda e, r=root: self.handle_wheel_event(e, source_root=r, force_delta=120, force_axis="x"), add=True)
            root.bind("<Shift-Button-5>", lambda e, r=root: self.handle_wheel_event(e, source_root=r, force_delta=-120, force_axis="x"), add=True)
        else:
            root.bind("<MouseWheel>", lambda e, r=root: self.handle_wheel_event(e, source_root=r), add=True)
            root.bind("<Shift-MouseWheel>", lambda e, r=root: self.handle_wheel_event(e, source_root=r, force_axis="x"), add=True)

    def register_canvas(
        self,
        canvas: tk.Canvas,
        *associated_widgets: tk.Misc,
        supports_vertical: bool = True,
        supports_horizontal: bool = False,
    ) -> None:
        """
        Register a scrollable tk.Canvas and its inner/container widgets with smooth 1px increments
        and automatic <Destroy> cleanup.
        """
        self.install(canvas)
        try:
            canvas.configure(yscrollincrement=1, xscrollincrement=1)
        except Exception:
            pass

        c_id = id(canvas)
        self._canvas_registry[c_id] = {
            "canvas": canvas,
            "supports_vertical": supports_vertical,
            "supports_horizontal": supports_horizontal,
        }
        self._widget_to_canvas[c_id] = canvas
        for w in associated_widgets:
            if w is not None:
                self._widget_to_canvas[id(w)] = canvas

        def _cleanup_canvas(_ev=None) -> None:
            self.unregister_canvas(canvas, *associated_widgets)

        canvas.bind("<Destroy>", _cleanup_canvas, add=True)

    def unregister_canvas(self, canvas: tk.Canvas, *associated_widgets: tk.Misc) -> None:
        c_id = id(canvas)
        self._canvas_registry.pop(c_id, None)
        self._widget_to_canvas.pop(c_id, None)
        self._accumulators.pop((c_id, "x"), None)
        self._accumulators.pop((c_id, "y"), None)
        for w in associated_widgets:
            if w is not None:
                self._widget_to_canvas.pop(id(w), None)

    def _purge_destroyed(self) -> None:
        dead_cids = []
        for c_id, meta in list(self._canvas_registry.items()):
            c = meta["canvas"]
            try:
                if not c.winfo_exists():
                    dead_cids.append(c_id)
            except Exception:
                dead_cids.append(c_id)
        for c_id in dead_cids:
            self._canvas_registry.pop(c_id, None)
            self._accumulators.pop((c_id, "x"), None)
            self._accumulators.pop((c_id, "y"), None)
        for w_id, c in list(self._widget_to_canvas.items()):
            if id(c) in dead_cids:
                self._widget_to_canvas.pop(w_id, None)

    def _resolve_hovered_widget(self, event, source_root: Optional[tk.Misc]) -> Optional[tk.Misc]:
        """
        Prefer actual mouse-pointer widget via winfo_containing(x_root, y_root) so scrolling
        follows the cursor on Windows rather than getting stuck on the focused entry/button.
        """
        base = source_root or getattr(event, "widget", None)
        if base is not None and not isinstance(base, str):
            try:
                x_root = getattr(event, "x_root", None)
                y_root = getattr(event, "y_root", None)
                if isinstance(x_root, int) and isinstance(y_root, int) and (x_root != 0 or y_root != 0):
                    hit = base.winfo_containing(x_root, y_root)
                    if hit is not None and hit.winfo_exists():
                        return hit
            except Exception:
                pass

        ev_w = getattr(event, "widget", None)
        if isinstance(ev_w, str) and base is not None:
            try:
                ev_w = base.nametowidget(ev_w)
            except Exception:
                ev_w = None
        if ev_w is not None and not isinstance(ev_w, str):
            try:
                if ev_w.winfo_exists():
                    return ev_w
            except Exception:
                return None
        return None

    def _collect_scroll_chain(self, hovered: tk.Misc) -> List[Dict[str, Any]]:
        """
        Walk up from hovered widget to its containing toplevel and collect
        ordered scroll targets [innermost ... outermost].
        """
        chain: List[Dict[str, Any]] = []
        seen_cids: set = set()
        curr: Optional[tk.Misc] = hovered

        while curr is not None:
            w_id = id(curr)
            reg_canvas = self._widget_to_canvas.get(w_id)
            if reg_canvas is not None:
                c_id = id(reg_canvas)
                if c_id not in seen_cids:
                    meta = self._canvas_registry.get(c_id)
                    if meta and self._is_widget_alive(reg_canvas):
                        chain.append(meta)
                        seen_cids.add(c_id)

            if isinstance(curr, ctk.CTkScrollableFrame):
                p_canvas = getattr(curr, "_parent_canvas", None)
                if p_canvas is not None and self._is_widget_alive(p_canvas):
                    c_id = id(p_canvas)
                    if c_id not in seen_cids:
                        try:
                            p_canvas.configure(yscrollincrement=1, xscrollincrement=1)
                        except Exception:
                            pass
                        orient = getattr(curr, "_orientation", "vertical")
                        chain.append(
                            {
                                "canvas": p_canvas,
                                "supports_vertical": orient == "vertical",
                                "supports_horizontal": orient == "horizontal",
                            }
                        )
                        seen_cids.add(c_id)

            if isinstance(curr, (tk.Tk, tk.Toplevel)):
                break
            curr = getattr(curr, "master", None)

        return chain

    @staticmethod
    def _is_widget_alive(widget: Optional[tk.Misc]) -> bool:
        if widget is None:
            return False
        try:
            return bool(widget.winfo_exists())
        except Exception:
            return False

    @staticmethod
    def _can_scroll_canvas(canvas: tk.Canvas, axis: str, raw_steps: float) -> bool:
        """Verify canvas actually overflows viewport AND has room in requested direction."""
        try:
            lo, hi = canvas.xview() if axis == "x" else canvas.yview()
        except Exception:
            return False

        if lo <= 0.0 and hi >= 1.0:
            return False
        # raw_steps < 0 means scrolling toward 0.0 (up/left); raw_steps > 0 means toward 1.0 (down/right)
        if raw_steps < 0 and lo <= 0.0001:
            return False
        if raw_steps > 0 and hi >= 0.9999:
            return False
        return True

    def compute_scroll_units(self, target_id: int, axis: str, delta: int) -> int:
        """
        Convert raw Windows/macOS/X11 delta into integer scroll pixels while accumulating
        fractional deltas from high-resolution precision touchpads.
        """
        if sys.platform == "darwin":
            # macOS delivers small line/pixel units directly
            step_float = -float(delta) * 4.0
        else:
            step_float = -float(delta) * (PIXELS_PER_120_DELTA / 120.0)

        key = (target_id, axis)
        prev = self._accumulators.get(key, 0.0)
        # Clear tiny opposite-sign leftover when scroll direction flips cleanly
        if (prev > 0 and step_float < 0) or (prev < 0 and step_float > 0):
            prev = 0.0
        total = prev + step_float
        units = int(total)
        self._accumulators[key] = total - units
        return units

    def handle_wheel_event(
        self,
        event,
        *,
        source_root: Optional[tk.Misc] = None,
        force_delta: Optional[int] = None,
        force_axis: Optional[str] = None,
    ) -> Optional[str]:
        """Centralized scroll event handler. Returns 'break' only when EMS handled or modal-blocked."""
        # Deduplicate when multiple root bindings or CTk callbacks observe the exact same Tk event serial
        serial = getattr(event, "serial", None)
        state = int(getattr(event, "state", 0) or 0)
        is_shift = bool(state & 0x0001) or force_axis == "x"
        axis = force_axis or ("x" if is_shift else "y")
        if serial is not None and serial != 0:
            dedup_key = f"{axis}"
            if self._last_serials.get(dedup_key) == serial:
                return None
            self._last_serials[dedup_key] = serial

        delta = force_delta if force_delta is not None else int(getattr(event, "delta", 0) or 0)
        if delta == 0:
            return None

        hovered = self._resolve_hovered_widget(event, source_root)
        if hovered is None:
            return None

        # Respect modal grab: never let wheel events behind a modal CTkToplevel scroll background tables
        try:
            grab_win = hovered.grab_current()
            if grab_win is not None and grab_win.winfo_exists():
                if hovered.winfo_toplevel() != grab_win.winfo_toplevel():
                    return "break"
        except Exception:
            pass

        # Leave dropdown menus and natively scrollable multi-line Text/CTkTextbox controls intact
        try:
            w_cls = hovered.winfo_class()
            if w_cls in ("Menu", "Listbox"):
                return None
            if w_cls == "Text" and axis == "y":
                lo, hi = hovered.yview()
                if not (lo <= 0.0 and hi >= 1.0):
                    return None
        except Exception:
            pass

        chain = self._collect_scroll_chain(hovered)
        if not chain:
            return None

        raw_direction = -float(delta)
        for meta in chain:
            canvas: tk.Canvas = meta["canvas"]
            if axis == "x" and not meta.get("supports_horizontal"):
                continue
            if axis == "y" and not meta.get("supports_vertical"):
                continue

            if not self._can_scroll_canvas(canvas, axis, raw_direction):
                # Reached boundary or no overflow on inner container -> hand off cleanly to next outer target
                continue

            units = self.compute_scroll_units(id(canvas), axis, delta)
            if units != 0:
                try:
                    top = canvas.winfo_toplevel()
                    ov = getattr(top, "_ems_active_action_overlay", None)
                    if ov is not None:
                        try:
                            if ov.winfo_exists():
                                ov.destroy()
                        except Exception:
                            pass
                        top._ems_active_action_overlay = None
                except Exception:
                    pass
                try:
                    if axis == "x":
                        canvas.xview_scroll(units, "units")
                    else:
                        canvas.yview_scroll(units, "units")
                except Exception:
                    return None
            return "break"

        return None


ScrollManager = _ScrollManager()


def install_app_scrolling(root: tk.Misc) -> None:
    """Install application-wide precision touchpad & wheel scrolling on a root window/dialog."""
    ScrollManager.install(root)


def register_scrollable_container(
    container: tk.Misc,
    canvas: tk.Canvas,
    *associated_widgets: tk.Misc,
    supports_vertical: bool = True,
    supports_horizontal: bool = False,
) -> None:
    """Register a scrollable canvas host and its children cleanly with ScrollManager."""
    ScrollManager.register_canvas(
        canvas,
        container,
        *associated_widgets,
        supports_vertical=supports_vertical,
        supports_horizontal=supports_horizontal,
    )


def create_dual_scroll_table_host(parent: ctk.CTkFrame, padx_left: int = 6, pady_top: int = 6) -> Dict[str, Any]:
    """
    Create a shared, responsive vertical + horizontal scrollable table host backed
    by tk.Canvas + CTkScrollbar widgets and registered with ScrollManager for Windows touchpad support.
    """
    container = ctk.CTkFrame(parent, fg_color=("gray95", "gray14"), corner_radius=6)
    container.grid_rowconfigure(0, weight=1)
    container.grid_columnconfigure(0, weight=1)

    is_dark = ctk.get_appearance_mode().lower() == "dark"
    canvas_bg = "#242424" if is_dark else "#f2f2f2"

    canvas = tk.Canvas(container, bg=canvas_bg, highlightthickness=0, bd=0)
    v_scroll = ctk.CTkScrollbar(container, orientation="vertical", command=canvas.yview)
    h_scroll = ctk.CTkScrollbar(container, orientation="horizontal", command=canvas.xview)
    canvas.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

    canvas.grid(row=0, column=0, sticky="nsew", padx=(padx_left, 0), pady=(pady_top, 0))
    v_scroll.grid(row=0, column=1, sticky="ns", pady=(pady_top, 0))
    h_scroll.grid(row=1, column=0, sticky="ew", padx=(padx_left, 0), pady=(0, 4))

    inner = ctk.CTkFrame(canvas, fg_color="transparent")
    win_id = canvas.create_window((0, 0), window=inner, anchor="nw")

    sync_state = {"after_id": None, "last_w": -1, "last_bbox": None}

    def _run_sync() -> None:
        sync_state["after_id"] = None
        try:
            if not container.winfo_exists() or not canvas.winfo_exists():
                return
            bbox = canvas.bbox("all")
            if bbox is not None and bbox != sync_state["last_bbox"]:
                sync_state["last_bbox"] = bbox
                canvas.configure(scrollregion=bbox)
            req_w = max(inner.winfo_reqwidth(), 1)
            canvas_w = canvas.winfo_width()
            target_w = max(canvas_w, req_w)
            if target_w != sync_state["last_w"]:
                sync_state["last_w"] = target_w
                canvas.itemconfigure(win_id, width=target_w)
        except Exception:
            pass

    def _sync(event=None) -> None:
        try:
            if not container.winfo_exists() or not canvas.winfo_exists():
                return
            if event is None:
                if sync_state["after_id"] is not None:
                    try:
                        canvas.after_cancel(sync_state["after_id"])
                    except Exception:
                        pass
                    sync_state["after_id"] = None
                _run_sync()
                return
            if sync_state["after_id"] is None:
                sync_state["after_id"] = canvas.after_idle(_run_sync)
        except Exception:
            pass

    inner.bind("<Configure>", _sync)
    canvas.bind("<Configure>", _sync)

    ScrollManager.register_canvas(
        canvas,
        container,
        inner,
        supports_vertical=True,
        supports_horizontal=True,
    )

    return {
        "container": container,
        "canvas": canvas,
        "inner": inner,
        "v_scroll": v_scroll,
        "h_scroll": h_scroll,
        "window_id": win_id,
        "sync": _sync,
    }
