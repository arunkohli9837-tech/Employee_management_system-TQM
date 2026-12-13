"""
Shared multi-column data table renderer for CustomTkinter pages.

Performance-optimized architecture:
- Caches shared CTkFont objects instead of allocating per-cell fonts
- Uses direct CTkLabel / native tk.Frame grid cells (zero per-cell CTkFrame overhead,
  zero per-row divider frames via 1px table grid spacing)
- Suspends parent canvas scrollcommand redraws during bulk row creation
- Uses lightweight CTkButton + popup tk.Menu for inline row dropdown actions
"""

from typing import Any, Callable, Dict, List, Optional, Tuple
import tkinter as tk
import customtkinter as ctk

from app.ui.components.scroll_utils import ScrollManager, install_app_scrolling
from app.ui.components.window_utils import atomic_redraw_scope

_FONT_CACHE: Dict[Tuple[int, str], ctk.CTkFont] = {}


def _get_font(size: int, bold: bool = False) -> ctk.CTkFont:
    weight = "bold" if bold else "normal"
    key = (size, weight)
    font_obj = _FONT_CACHE.get(key)
    if font_obj is None:
        font_obj = ctk.CTkFont(size=size, weight=weight)
        _FONT_CACHE[key] = font_obj
    return font_obj


def _resolve_color(color_pair: Any) -> str:
    if isinstance(color_pair, (tuple, list)):
        mode = ctk.get_appearance_mode().lower()
        raw = color_pair[1] if mode == "dark" else color_pair[0]
    else:
        raw = str(color_pair)
    if str(raw).startswith("#"):
        return str(raw)
    if str(raw).lower().startswith("gray") and str(raw)[4:].isdigit():
        pct = max(0, min(100, int(str(raw)[4:])))
        val = round(pct * 255 / 100)
        return f"#{val:02x}{val:02x}{val:02x}"
    return "#2b2b2b"


def close_all_action_overlays(root: tk.Misc) -> None:
    """Safely close any open floating row Actions overlay attached to root."""
    try:
        top = root.winfo_toplevel()
    except Exception:
        top = root
    ov = getattr(top, "_ems_active_action_overlay", None)
    if ov is not None:
        try:
            if ov.winfo_exists():
                ov.destroy()
        except Exception:
            pass
    try:
        top._ems_active_action_overlay = None
    except Exception:
        pass


def _ensure_overlay_click_closer(top: tk.Misc) -> None:
    """Install root click & Escape handlers per toplevel to close any open row action overlay cleanly."""
    if getattr(top, "_ems_overlay_closer_installed", False):
        return
    top._ems_overlay_closer_installed = True

    def _on_root_click(event) -> None:
        ov = getattr(top, "_ems_active_action_overlay", None)
        if ov is None:
            return
        try:
            if not ov.winfo_exists():
                top._ems_active_action_overlay = None
                return
        except Exception:
            top._ems_active_action_overlay = None
            return
        w = getattr(event, "widget", None)
        if w is not None and not isinstance(w, tk.Misc):
            return
        anchor = getattr(ov, "_anchor_btn", None)
        cur = w
        while cur is not None:
            if cur is ov or cur is anchor:
                return
            cur = getattr(cur, "master", None)
        close_all_action_overlays(top)

    def _on_root_escape(_event=None) -> None:
        if getattr(top, "_ems_active_action_overlay", None) is not None:
            close_all_action_overlays(top)

    top.bind("<Button-1>", _on_root_click, add="+")
    top.bind("<Escape>", _on_root_escape, add="+")


def _popup_action_overlay(anchor_btn: ctk.CTkButton, items: List[Dict[str, Any]], title: str = "Actions") -> Any:
    """Render a floating CustomTkinter overlay dropdown anchored near anchor_btn containing all row actions."""
    try:
        if not anchor_btn.winfo_exists():
            return None
    except Exception:
        return None

    top = anchor_btn.winfo_toplevel()
    _ensure_overlay_click_closer(top)

    prev = getattr(top, "_ems_active_action_overlay", None)
    if prev is not None:
        same_anchor = getattr(prev, "_anchor_btn", None) is anchor_btn
        close_all_action_overlays(top)
        if same_anchor:
            return None

    ov = ctk.CTkToplevel(top)
    ov.withdraw()
    ov.overrideredirect(True)
    try:
        ov.transient(top)
        ov.attributes("-topmost", True)
    except Exception:
        pass
    ov._anchor_btn = anchor_btn
    ov._action_buttons = []

    if not getattr(anchor_btn, "_ems_destroy_bound", False):
        anchor_btn._ems_destroy_bound = True
        anchor_btn.bind(
            "<Destroy>",
            lambda _e, r=top, b=anchor_btn: close_all_action_overlays(r)
            if getattr(getattr(r, "_ems_active_action_overlay", None), "_anchor_btn", None) is b
            else None,
            add="+",
        )

    box = ctk.CTkFrame(
        ov,
        fg_color=("gray96", "#1f242b"),
        border_width=1,
        border_color=("gray70", "#3a4556"),
        corner_radius=8,
    )
    box.pack(fill="both", expand=True)

    ctk.CTkLabel(
        box,
        text=title or "Actions",
        font=_get_font(10, bold=True),
        text_color=("gray45", "gray60"),
        anchor="w",
    ).pack(fill="x", padx=10, pady=(7, 3))

    def _close() -> None:
        close_all_action_overlays(top)

    ov._close = _close

    max_txt_len = max([len(str(it.get("text") or "")) for it in items if not it.get("separator")], default=12)
    menu_btn_w = max(168, min(260, max_txt_len * 7 + 34))

    for idx, item in enumerate(items):
        if item.get("separator"):
            ctk.CTkFrame(box, height=1, fg_color=("gray80", "gray28")).pack(fill="x", padx=6, pady=2)
            continue
        is_disabled = item.get("state") == "disabled" or item.get("enabled") is False
        btn_kw: Dict[str, Any] = {
            "text": item["text"],
            "width": menu_btn_w,
            "height": 26,
            "anchor": "w",
            "font": _get_font(11, bold=bool(item.get("bold", False))),
            "fg_color": ("gray84", "gray20") if is_disabled else item.get("fg_color", ("gray88", "gray22")),
            "hover_color": ("gray84", "gray20") if is_disabled else item.get("hover_color", ("gray78", "gray30")),
            "text_color": ("gray55", "gray50") if is_disabled else item.get("text_color", ("gray15", "gray92")),
            "state": "disabled" if is_disabled else "normal",
            "command": (lambda: None) if is_disabled else (lambda cb=item["command"]: (_close(), cb())),
        }
        b = ctk.CTkButton(box, **btn_kw)
        pad_b = 6 if idx == len(items) - 1 else 2
        b.pack(fill="x", padx=6, pady=(0, pad_b))
        ov._action_buttons.append(b)

    ov.bind("<Escape>", lambda _e: _close())
    ov.update_idletasks()
    # Measure and position in true physical screen pixels (avoids CTkToplevel double-scaling on Windows HiDPI)
    w = max(menu_btn_w + 14, ov.winfo_reqwidth())
    h = max(40, ov.winfo_reqheight())
    try:
        try:
            win_scale = float(ov._get_window_scaling() or 1.0)
        except Exception:
            win_scale = 1.0
        ax = anchor_btn.winfo_rootx()
        aw = max(anchor_btn.winfo_width(), 92)
        ay = anchor_btn.winfo_rooty()
        ah = max(anchor_btn.winfo_height(), 26)
        top_x = top.winfo_rootx()
        top_y = top.winfo_rooty()
        top_w = top.winfo_width()
        top_h = top.winfo_height()
        sw = max(int(round(ov.winfo_screenwidth() * win_scale)), top_x + top_w, 800)
        sh = max(int(round(ov.winfo_screenheight() * win_scale)), top_y + top_h, 600)
        max_x = min(sw - w - 8, (top_x + top_w - w - 8) if top_w > 120 else (sw - w - 8))
        x = max(8, top_x + 8 if top_w > 120 else 8, min(ax + aw - w, max_x))
        y = ay + ah + 2
        win_limit_y = (top_y + top_h - 10) if top_h > 120 else (sh - 40)
        if y + h > min(sh - 40, win_limit_y):
            y_up = ay - h - 2
            y = max(top_y + 8 if top_h > 120 else 8, y_up)
        tk.Toplevel.geometry(ov, f"{w}x{h}+{x}+{y}")
    except Exception:
        tk.Toplevel.geometry(ov, f"{w}x{h}")
    ov.deiconify()
    ov.lift()
    top._ems_active_action_overlay = ov
    return ov


def _popup_status_menu(anchor_btn: ctk.CTkButton, values: List[str], command) -> None:
    is_dark = ctk.get_appearance_mode().lower() == "dark"
    menu = tk.Menu(
        anchor_btn,
        tearoff=0,
        bg="#2b2b2b" if is_dark else "#f5f5f5",
        fg="#f0f0f0" if is_dark else "#1a1a1a",
        activebackground="#1f538d",
        activeforeground="#ffffff",
        relief="flat",
        bd=1,
    )
    for item in values:
        menu.add_command(label=item, command=lambda v=item: command(v))
    try:
        x = anchor_btn.winfo_rootx()
        y = anchor_btn.winfo_rooty() + anchor_btn.winfo_height()
        menu.tk_popup(x, y)
    finally:
        try:
            menu.grab_release()
        except Exception:
            pass


def render_data_table(
    parent_scroll: ctk.CTkScrollableFrame,
    columns: List[Dict[str, Any]],
    rows: List[Dict[str, Any]],
    empty_message: str,
    cell_padx: int = 8,
    cell_pady: int = 8,
) -> None:
    """
    Render an aligned multi-column table inside a CTkScrollableFrame or dual-scroll canvas host.
    Constructs all headers, cells, and unified '⋯ Actions' triggers completely before packing
    so rows appear atomically without progressive grey-placeholder drawing.
    """
    close_all_action_overlays(parent_scroll)
    ScrollManager.install(parent_scroll)
    p_canvas = getattr(parent_scroll, "_parent_canvas", None)
    saved_ycmd = None
    saved_xcmd = None
    if p_canvas is not None:
        try:
            p_canvas.configure(yscrollincrement=1, xscrollincrement=1)
            saved_ycmd = p_canvas.cget("yscrollcommand")
            saved_xcmd = p_canvas.cget("xscrollcommand")
            if saved_ycmd or saved_xcmd:
                p_canvas.configure(yscrollcommand="", xscrollcommand="")
        except Exception:
            saved_ycmd = None
            saved_xcmd = None

    table_frame: Optional[tk.Frame] = None
    try:
        with atomic_redraw_scope(parent_scroll):
            for w in parent_scroll.winfo_children():
                w.destroy()

            if not rows:
                ctk.CTkLabel(
                    parent_scroll,
                    text=empty_message,
                    font=_get_font(12),
                    text_color=("gray40", "gray60"),
                ).pack(padx=20, pady=30)
                return

            divider_bg = _resolve_color(("gray76", "#363636"))
            hdr_bg = ("gray82", "gray24")
            even_bg = ("gray96", "gray18")
            odd_bg = ("gray91", "gray15")
            even_hex = _resolve_color(even_bg)
            odd_hex = _resolve_color(odd_bg)
            hdr_font = _get_font(12, bold=True)
            badge_font = _get_font(10, bold=True)

            # Build complete table_frame offscreen-in-parent BEFORE packing so all rows appear together
            table_frame = tk.Frame(parent_scroll, bg=divider_bg, bd=0, highlightthickness=0)

            for col_idx, col_spec in enumerate(columns):
                table_frame.grid_columnconfigure(
                    col_idx,
                    weight=col_spec.get("weight", 0),
                    minsize=col_spec.get("minsize", 80),
                )

            for col_idx, col_spec in enumerate(columns):
                ctk.CTkLabel(
                    table_frame,
                    text=col_spec["label"],
                    font=hdr_font,
                    fg_color=hdr_bg,
                    corner_radius=0,
                    padx=cell_padx,
                    pady=9,
                    anchor=col_spec.get("anchor", "w"),
                ).grid(row=0, column=col_idx, sticky="nsew", pady=(0, 2))

            num_cols = len(columns)
            for row_idx, row_item in enumerate(rows):
                grid_row = row_idx + 1
                is_even = row_idx % 2 == 0
                row_bg = even_bg if is_even else odd_bg
                row_hex = even_hex if is_even else odd_hex
                actions = row_item.get("actions")

                for col_idx, cell_spec in enumerate(row_item["cells"]):
                    if actions and col_idx == num_cols - 1:
                        continue

                    col_anchor = columns[col_idx].get("anchor", "w")
                    is_bold = cell_spec.get("bold", False)
                    text_color = cell_spec.get("text_color")
                    badge_bg = cell_spec.get("badge_bg")
                    badge_fg = cell_spec.get("badge_fg", "white")
                    wrap = cell_spec.get("wraplength", 0)

                    if badge_bg:
                        badge_holder = tk.Frame(table_frame, bg=row_hex, bd=0, highlightthickness=0)
                        badge_holder.grid(row=grid_row, column=col_idx, sticky="nsew", pady=(0, 1))
                        ctk.CTkLabel(
                            badge_holder,
                            text=f" {cell_spec['text']} ",
                            font=badge_font,
                            text_color=badge_fg,
                            fg_color=badge_bg,
                            corner_radius=4,
                        ).pack(expand=True, padx=cell_padx, pady=max(4, cell_pady - 1))
                        continue

                    lbl_kwargs: Dict[str, Any] = {
                        "text": cell_spec["text"],
                        "font": _get_font(cell_spec.get("font_size", 11), bold=is_bold),
                        "fg_color": row_bg,
                        "corner_radius": 0,
                        "padx": cell_padx,
                        "pady": cell_pady,
                        "anchor": col_anchor,
                        "justify": "right" if col_anchor == "e" else ("center" if col_anchor == "center" else "left"),
                    }
                    if text_color is not None:
                        lbl_kwargs["text_color"] = text_color
                    if wrap > 0:
                        lbl_kwargs["wraplength"] = wrap

                    ctk.CTkLabel(table_frame, **lbl_kwargs).grid(
                        row=grid_row, column=col_idx, sticky="nsew", pady=(0, 1)
                    )

                if actions:
                    act_frame = tk.Frame(table_frame, bg=row_hex, bd=0, highlightthickness=0)
                    act_frame.grid(row=grid_row, column=num_cols - 1, sticky="nsew", pady=(0, 1))

                    btn_holder = tk.Frame(act_frame, bg=row_hex, bd=0, highlightthickness=0)
                    btn_holder.pack(expand=True, padx=6, pady=max(4, cell_pady - 2))

                    first_act = actions[0]
                    if len(actions) == 1 and first_act.get("type") == "action_overlay":
                        items = list(first_act.get("items") or [])
                        ov_title = first_act.get("overlay_title") or "Actions"
                        btn_w = first_act.get("width", 96)
                    else:
                        items = list(actions)
                        ov_title = row_item.get("actions_title") or "Actions"
                        btn_w = 96

                    ov_btn = ctk.CTkButton(
                        btn_holder,
                        text="⋯ Actions",
                        width=btn_w,
                        height=26,
                        font=_get_font(11, bold=True),
                        fg_color=("gray76", "#2b3a4a"),
                        hover_color=("gray66", "#364b60"),
                        text_color=("black", "white"),
                    )
                    ov_btn.overlay_items = items
                    ov_btn.configure(
                        command=lambda b=ov_btn, it=items, t=ov_title: _popup_action_overlay(b, it, title=t)
                    )
                    ov_btn.pack(side="left")

            table_frame.pack(fill="x", padx=6, pady=6)
            table_frame.update_idletasks()
    finally:
        if p_canvas is not None:
            try:
                restore_cfg: Dict[str, Any] = {}
                if saved_ycmd is not None:
                    restore_cfg["yscrollcommand"] = saved_ycmd
                if saved_xcmd is not None:
                    restore_cfg["xscrollcommand"] = saved_xcmd
                if restore_cfg:
                    p_canvas.configure(**restore_cfg)
                bbox = p_canvas.bbox("all")
                if bbox is not None:
                    p_canvas.configure(scrollregion=bbox)
                p_canvas.yview_moveto(0.0)
            except Exception:
                pass


def _ensure_popover_outside_closer(top: tk.Misc) -> None:
    """Install root click & Escape handlers per toplevel to close open FilterOverlayPopovers cleanly."""
    if getattr(top, "_ems_filter_popover_closer_installed", False):
        return
    top._ems_filter_popover_closer_installed = True

    def _on_root_click(event) -> None:
        pop = getattr(top, "_ems_active_filter_popover", None)
        if pop is None or not pop.is_open:
            return
        w = getattr(event, "widget", None)
        if w is not None and not isinstance(w, tk.Misc):
            return
        cur = w
        while cur is not None:
            if cur is pop.panel or cur is pop.button:
                return
            cur = getattr(cur, "master", None)
        pop.close(cancelled=True)

    def _on_root_escape(_event=None) -> None:
        pop = getattr(top, "_ems_active_filter_popover", None)
        if pop is not None and pop.is_open:
            pop.close(cancelled=True)

    top.bind("<Button-1>", _on_root_click, add="+")
    top.bind("<Escape>", _on_root_escape, add="+")


def close_all_filter_popovers(root: tk.Misc, cancelled: bool = True) -> None:
    """Close any open FilterOverlayPopover attached to root."""
    pop = getattr(root, "_ems_active_filter_popover", None)
    if pop is not None:
        try:
            pop.close(cancelled=cancelled)
        except Exception:
            pass


class ActiveFilterSummaryBar(ctk.CTkFrame):
    """Compact removable chip strip displaying currently applied filter criteria."""

    def __init__(self, master: tk.Misc, **kwargs: Any) -> None:
        kwargs.setdefault("fg_color", "transparent")
        super().__init__(master, **kwargs)
        self._chips: List[ctk.CTkWidget] = []

    def set_chips(self, chips: List[Tuple[str, str, Callable[[], None]]]) -> None:
        """Render `(key, label, on_remove)` removable filter pills cleanly."""
        for child in self.winfo_children():
            child.destroy()
        self._chips.clear()

        if not chips:
            try:
                if self.winfo_manager() == "pack":
                    self.pack_forget()
                elif self.winfo_manager() == "grid":
                    self.grid_remove()
            except Exception:
                pass
            return

        ctk.CTkLabel(
            self,
            text="Active:",
            font=_get_font(10, bold=True),
            text_color=("gray35", "gray68"),
        ).pack(side="left", padx=(0, 6), pady=2)

        for _key, label_text, on_remove in chips:
            chip_btn = ctk.CTkButton(
                self,
                text=f"{label_text}  ✕",
                width=max(70, len(label_text) * 7 + 30),
                height=22,
                corner_radius=11,
                fg_color=("gray82", "#243447"),
                hover_color=("gray72", "#324963"),
                text_color=("black", "#dbeafe"),
                font=_get_font(10),
                command=on_remove,
            )
            chip_btn.pack(side="left", padx=(0, 6), pady=2)
            self._chips.append(chip_btn)


class FilterOverlayPopover:
    """
    Reusable single 'Filter' button + floating overlay panel anchored right-aligned
    to its trigger button cleanly without shifting underlying tables or cards.
    Supports optional scrolling, Escape/outside dismissal, draft state preservation
    across unapplied closes, and consistent 'Clear All' / 'Apply Filters' actions.
    """

    def __init__(
        self,
        button_parent: tk.Misc,
        overlay_parent: tk.Misc,
        title: str,
        on_apply: Callable[[], Any],
        on_clear: Callable[[], None],
        count_active: Optional[Callable[[], int]] = None,
        panel_width: int = 330,
        button_width: int = 96,
        anchor_right: bool = True,
        scrollable: bool = False,
        body_max_height: int = 270,
        show_caret: bool = False,
        on_open: Optional[Callable[[], None]] = None,
        on_cancel: Optional[Callable[[], None]] = None,
        clear_text: str = "Clear All",
        apply_text: str = "Apply Filters",
    ) -> None:
        self.overlay_parent = overlay_parent
        self.on_apply = on_apply
        self.on_clear = on_clear
        self.count_active = count_active
        self.on_open = on_open
        self.on_cancel = on_cancel
        self.panel_width = panel_width
        self.anchor_right = anchor_right
        self.scrollable = scrollable
        self.show_caret = show_caret
        self.is_open = False
        self._closing_committed = False

        self.button = ctk.CTkButton(
            button_parent,
            text="Filter ▾" if show_caret else "Filter",
            width=button_width,
            height=28,
            fg_color=("gray75", "#2b3a4a"),
            hover_color=("gray65", "#364b60"),
            text_color=("black", "white"),
            font=_get_font(11, bold=True),
            command=self.toggle,
        )

        self.panel = ctk.CTkFrame(
            overlay_parent,
            width=panel_width,
            fg_color=("gray96", "#1e2228"),
            border_width=1,
            border_color=("gray70", "#3a4556"),
            corner_radius=10,
        )
        self.panel.grid_columnconfigure(0, weight=1)

        hdr = ctk.CTkFrame(self.panel, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        ctk.CTkLabel(hdr, text=title or "Filter Options", font=_get_font(12, bold=True), anchor="w").pack(side="left")
        ctk.CTkButton(
            hdr,
            text="✕",
            width=26,
            height=22,
            fg_color="transparent",
            hover_color=("gray82", "gray30"),
            text_color=("gray20", "gray80"),
            command=lambda: self.close(cancelled=True),
        ).pack(side="right")

        if scrollable:
            scroll_wrap = ctk.CTkScrollableFrame(
                self.panel,
                fg_color="transparent",
                height=body_max_height,
                width=max(200, panel_width - 36),
            )
            scroll_wrap.grid(row=1, column=0, sticky="ew", padx=8, pady=(2, 6))
            self.body: tk.Misc = ctk.CTkFrame(scroll_wrap, fg_color="transparent")
            self.body.pack(fill="x", expand=True)
            install_app_scrolling(self.panel.winfo_toplevel())
        else:
            self.body = ctk.CTkFrame(self.panel, fg_color="transparent")
            self.body.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 6))

        btn_row = ctk.CTkFrame(self.panel, fg_color="transparent")
        btn_row.grid(row=2, column=0, sticky="ew", padx=12, pady=(4, 12))
        self.clear_btn = ctk.CTkButton(
            btn_row,
            text=clear_text,
            width=88,
            height=28,
            fg_color="gray45",
            hover_color="gray35",
            font=_get_font(11),
            command=self._handle_clear,
        )
        self.clear_btn.pack(side="left")
        self.apply_btn = ctk.CTkButton(
            btn_row,
            text=apply_text,
            width=116,
            height=28,
            fg_color="#0d6efd",
            hover_color="#0b5ed7",
            font=_get_font(11, bold=True),
            command=self._handle_apply,
        )
        self.apply_btn.pack(side="right")

    def toggle(self) -> None:
        if self.is_open:
            self.close(cancelled=True)
        else:
            self.open()

    def open(self) -> None:
        top = self.button.winfo_toplevel()
        _ensure_popover_outside_closer(top)
        prev = getattr(top, "_ems_active_filter_popover", None)
        if prev is not None and prev is not self:
            try:
                prev.close(cancelled=True)
            except Exception:
                pass
        if callable(self.on_open):
            try:
                self.on_open()
            except Exception:
                pass
        self.is_open = True
        top._ems_active_filter_popover = self

        try:
            scale = ctk.ScalingTracker.get_widget_scaling(self.overlay_parent) or 1.0
        except Exception:
            scale = 1.0
        try:
            self.overlay_parent.update_idletasks()
            self.panel.update_idletasks()
            op_w = self.overlay_parent.winfo_width()
            op_h = self.overlay_parent.winfo_height()
            op_rx = self.overlay_parent.winfo_rootx()
            op_ry = self.overlay_parent.winfo_rooty()
            btn_rx = self.button.winfo_rootx()
            btn_ry = self.button.winfo_rooty()
            btn_w = self.button.winfo_width()
            btn_h = self.button.winfo_height()
            if op_w > 20 and btn_h > 4:
                op_w_log = round(op_w / scale)
                op_h_log = round(op_h / scale)
                if self.anchor_right:
                    bx_log = round((btn_rx + btn_w - op_rx) / scale) - self.panel_width
                else:
                    bx_log = round((btn_rx - op_rx) / scale)
                bx_log = max(8, min(bx_log, max(8, op_w_log - self.panel_width - 8)))
                by_log = max(28, round((btn_ry + btn_h - op_ry) / scale) + 4)
                panel_req_h = max(140, round(self.panel.winfo_reqheight() / scale))
                if op_h_log > 60 and by_log + panel_req_h > op_h_log - 8:
                    above_y = round((btn_ry - op_ry) / scale) - panel_req_h - 4
                    by_log = max(8, above_y if above_y >= 8 else max(8, op_h_log - panel_req_h - 8))
            else:
                bx_log, by_log = 8, 44
        except Exception:
            bx_log, by_log = 8, 44

        self.panel.place(x=bx_log, y=by_log, anchor="nw")
        self.panel.lift()
        self.refresh_badge()

    def close(self, cancelled: bool = True) -> None:
        was_open = self.is_open
        self.is_open = False
        try:
            top = self.button.winfo_toplevel()
            if getattr(top, "_ems_active_filter_popover", None) is self:
                top._ems_active_filter_popover = None
        except Exception:
            pass
        try:
            if self.panel.winfo_exists():
                self.panel.place_forget()
        except Exception:
            pass
        if was_open and cancelled and not self._closing_committed and callable(self.on_cancel):
            try:
                self.on_cancel()
            except Exception:
                pass
        self.refresh_badge()

    def refresh_badge(self) -> None:
        active = 0
        if callable(self.count_active):
            try:
                active = int(self.count_active() or 0)
            except Exception:
                active = 0
        if self.show_caret:
            caret = " ▴" if self.is_open else " ▾"
            label = f"Filter ({active}){caret}" if active > 0 else f"Filter{caret}"
        else:
            label = f"Filter ({active})" if active > 0 else "Filter"
        try:
            if self.button.winfo_exists():
                self.button.configure(
                    text=label,
                    fg_color=("#0d6efd", "#1f538d") if (active > 0 or self.is_open) else ("gray75", "#2b3a4a"),
                    text_color="white" if (active > 0 or self.is_open) else ("black", "white"),
                )
        except Exception:
            pass

    def _handle_apply(self) -> None:
        self._closing_committed = True
        try:
            result = self.on_apply()
            if result is False:
                return
            self.close(cancelled=False)
        finally:
            self._closing_committed = False
            self.refresh_badge()

    def _handle_clear(self) -> None:
        self._closing_committed = True
        try:
            self.on_clear()
            self.close(cancelled=False)
        finally:
            self._closing_committed = False
            self.refresh_badge()
