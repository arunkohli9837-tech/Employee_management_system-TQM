"""
Backup & Audit Logs Page for Employee Management System.

Implements the consolidated Admin-only Q01 Reliability Workspace:
- Tab 1: Backup & Recovery (compact multi-column table with View Details,
  Verify Integrity, and safe validated Restore + Create Manual Backup)
- Tab 2: Audit Logs (compact multi-column table displaying SQLite audit records
  and local fallback diagnostic entries, multi-criteria filtering, View Details,
  and Excel-compatible CSV export)
- Strict RBAC (Admin only; append-only audit trail with zero edit/delete controls)
"""

from datetime import datetime
import tkinter as tk
from typing import Any, Dict, List, Optional
import customtkinter as ctk
from tkinter import filedialog, messagebox

from app.services.audit_service import (
    VALID_OUTCOMES,
    VALID_SEVERITIES,
    count_total_audit_events,
    export_audit_logs_csv,
    get_audit_filter_options,
    list_audit_logs,
)
from app.services.backup_service import (
    create_backup,
    inspect_backup_details,
    list_backups,
    restore_backup_detailed,
    verify_backup_file,
)
from app.services.rbac import PERM_SYSTEM_AUDIT, PERM_SYSTEM_BACKUP, has_permission
from app.services.session import SessionManager, UserSession
from app.ui.components.data_table import (
    ActiveFilterSummaryBar,
    FilterOverlayPopover,
    close_all_action_overlays,
    close_all_filter_popovers,
    render_data_table,
)
from app.ui.components.scroll_utils import create_dual_scroll_table_host, install_app_scrolling
from app.ui.components.window_utils import prepare_atomic_tabs


class BackupAuditPage(ctk.CTkFrame):
    """Administrative view for SQLite Backup & Recovery and Centralized Audit Monitoring."""

    def __init__(self, master, session: Optional[UserSession] = None, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.session = session or SessionManager.get_current_session()
        self.is_admin = bool(
            has_permission(self.session, PERM_SYSTEM_BACKUP)
            and has_permission(self.session, PERM_SYSTEM_AUDIT)
        )

        self.backup_records: List[Dict[str, Any]] = []
        self.audit_records: List[Dict[str, Any]] = []

        self._setup_layout()
        if self.is_admin:
            self.load_backups()
            self._refresh_audit_filter_options()
            self.load_audit_logs()

    def _setup_layout(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color=("gray90", "gray17"), corner_radius=8)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Backup & Audit Logs",
            font=ctk.CTkFont(size=20, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        ctk.CTkLabel(
            header,
            text=(
                "Live SQLite backup verification, safety-snapshot database recovery, "
                "and centralized application & security activity monitoring."
            ),
            font=ctk.CTkFont(size=12),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        if not self.is_admin:
            unauth_box = ctk.CTkFrame(self, fg_color=("gray95", "gray14"), corner_radius=8)
            unauth_box.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
            ctk.CTkLabel(
                unauth_box,
                text=(
                    "Access Denied: Backup & Audit Logs administration is strictly restricted\n"
                    "to the Administrator role."
                ),
                font=ctk.CTkFont(size=13),
                text_color=("gray40", "gray60"),
            ).pack(expand=True, pady=60)
            return

        # Exactly Two Tabs: Backup & Recovery | Audit Logs
        self.tabview = ctk.CTkTabview(
            self,
            corner_radius=8,
            command=self._on_tab_changed,
        )
        self.tabview.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))

        self.tab_backup = self.tabview.add("Backup & Recovery")
        self.tab_audit = self.tabview.add("Audit Logs")

        self._backup_filter_snap: Dict[str, str] = {}
        self._audit_filter_snap: Dict[str, str] = {}

        self._setup_backup_tab()
        self._setup_audit_tab()
        prepare_atomic_tabs(self.tabview)

    def _on_tab_changed(self) -> None:
        close_all_filter_popovers(self.winfo_toplevel())
        close_all_action_overlays(self.winfo_toplevel())
        if getattr(self, "_audit_overlay_open", False):
            self.close_audit_filter_overlay(cancelled=True)

    def has_active_filters(self) -> bool:
        if hasattr(self, "backup_type_filter_opt") and self.backup_type_filter_opt.get() != "All Types":
            return True
        if hasattr(self, "backup_integ_filter_opt") and self.backup_integ_filter_opt.get() != "All Statuses":
            return True
        if hasattr(self, "backup_date_from_entry") and self.backup_date_from_entry.get().strip():
            return True
        if hasattr(self, "backup_date_to_entry") and self.backup_date_to_entry.get().strip():
            return True
        if hasattr(self, "audit_search_entry") and self.audit_search_entry.get().strip():
            return True
        if hasattr(self, "audit_date_from_entry") and self.audit_date_from_entry.get().strip():
            return True
        if hasattr(self, "audit_date_to_entry") and self.audit_date_to_entry.get().strip():
            return True
        if hasattr(self, "audit_user_opt") and self.audit_user_opt.get() != "All Users":
            return True
        if hasattr(self, "audit_module_opt") and self.audit_module_opt.get() != "All Modules":
            return True
        if hasattr(self, "audit_action_opt") and self.audit_action_opt.get() != "All Actions":
            return True
        if hasattr(self, "audit_outcome_opt") and self.audit_outcome_opt.get() != "All Results":
            return True
        if hasattr(self, "audit_severity_opt") and self.audit_severity_opt.get() != "All Severities":
            return True
        return False

    def reset_filters(self) -> None:
        """Reset Backup & Audit filters cleanly when navigated via sidebar."""
        if hasattr(self, "backup_type_filter_opt"):
            self.backup_type_filter_opt.set("All Types")
        if hasattr(self, "backup_integ_filter_opt"):
            self.backup_integ_filter_opt.set("All Statuses")
        if hasattr(self, "backup_date_from_entry"):
            self.backup_date_from_entry.delete(0, "end")
        if hasattr(self, "backup_date_to_entry"):
            self.backup_date_to_entry.delete(0, "end")
        if self.is_admin:
            self.load_backups()
            self._clear_audit_filters()

    def _setup_backup_tab(self) -> None:
        self.tab_backup.grid_rowconfigure(2, weight=1)
        self.tab_backup.grid_columnconfigure(0, weight=1)

        ctrl = ctk.CTkFrame(self.tab_backup, fg_color="transparent")
        ctrl.grid(row=0, column=0, sticky="ew", pady=(2, 8))
        ctrl.grid_columnconfigure(0, weight=1)

        title_col = ctk.CTkFrame(ctrl, fg_color="transparent")
        title_col.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            title_col,
            text="Database Backups & Recovery Snapshots",
            font=ctk.CTkFont(size=14, weight="bold"),
            anchor="w",
        ).pack(anchor="w")
        self.backup_summary_label = ctk.CTkLabel(
            title_col,
            text="Scanning backup directory...",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        )
        self.backup_summary_label.pack(anchor="w")

        btn_box = ctk.CTkFrame(ctrl, fg_color="transparent")
        btn_box.grid(row=0, column=1, sticky="e")

        self.refresh_backups_btn = ctk.CTkButton(
            btn_box,
            text="⟳ Refresh",
            width=95,
            height=32,
            fg_color="gray45",
            hover_color="gray35",
            command=self.load_backups,
        )
        self.refresh_backups_btn.pack(side="left", padx=(0, 8))

        def _count_backup_filters() -> int:
            cnt = 0
            if self.backup_type_filter_opt.get() != "All Types":
                cnt += 1
            if self.backup_integ_filter_opt.get() != "All Statuses":
                cnt += 1
            if self.backup_date_from_entry.get().strip():
                cnt += 1
            if self.backup_date_to_entry.get().strip():
                cnt += 1
            return cnt

        def _snap_backup() -> None:
            self._backup_filter_snap = {
                "type": self.backup_type_filter_opt.get(),
                "integ": self.backup_integ_filter_opt.get(),
                "from": self.backup_date_from_entry.get(),
                "to": self.backup_date_to_entry.get(),
            }

        def _restore_backup_snap() -> None:
            if not self._backup_filter_snap:
                return
            self.backup_type_filter_opt.set(self._backup_filter_snap.get("type", "All Types"))
            self.backup_integ_filter_opt.set(self._backup_filter_snap.get("integ", "All Statuses"))
            self.backup_date_from_entry.delete(0, "end")
            self.backup_date_from_entry.insert(0, self._backup_filter_snap.get("from", ""))
            self.backup_date_to_entry.delete(0, "end")
            self.backup_date_to_entry.insert(0, self._backup_filter_snap.get("to", ""))

        def _clear_backup_filters() -> None:
            self.backup_type_filter_opt.set("All Types")
            self.backup_integ_filter_opt.set("All Statuses")
            self.backup_date_from_entry.delete(0, "end")
            self.backup_date_to_entry.delete(0, "end")
            self.load_backups()

        self.backup_filter_popover = FilterOverlayPopover(
            button_parent=btn_box,
            overlay_parent=self.tab_backup,
            title="Filter Options",
            on_apply=self.load_backups,
            on_clear=_clear_backup_filters,
            count_active=_count_backup_filters,
            panel_width=310,
            on_open=_snap_backup,
            on_cancel=_restore_backup_snap,
        )
        self.backup_filter_popover.button.pack(side="left", padx=(0, 8))

        pop_bk = self.backup_filter_popover.body
        ctk.CTkLabel(pop_bk, text="Backup Type", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.backup_type_filter_opt = ctk.CTkOptionMenu(
            pop_bk,
            values=["All Types", "Manual", "Auto (Sign Out)", "Auto Safety (Pre-Restore)"],
            width=265,
        )
        self.backup_type_filter_opt.set("All Types")
        self.backup_type_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_bk, text="Integrity Status", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.backup_integ_filter_opt = ctk.CTkOptionMenu(
            pop_bk,
            values=["All Statuses", "Verified: OK", "Not Verified"],
            width=265,
        )
        self.backup_integ_filter_opt.set("All Statuses")
        self.backup_integ_filter_opt.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_bk, text="From Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.backup_date_from_entry = ctk.CTkEntry(pop_bk, placeholder_text="YYYY-MM-DD")
        self.backup_date_from_entry.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(pop_bk, text="To Date (YYYY-MM-DD)", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(0, 2))
        self.backup_date_to_entry = ctk.CTkEntry(pop_bk, placeholder_text="YYYY-MM-DD")
        self.backup_date_to_entry.pack(fill="x", pady=(0, 4))

        self.create_backup_btn = ctk.CTkButton(
            btn_box,
            text="Create Manual Backup",
            width=185,
            height=32,
            fg_color="#198754",
            hover_color="#157347",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._handle_manual_backup,
        )
        self.create_backup_btn.pack(side="left")

        self.backup_active_bar = ActiveFilterSummaryBar(self.tab_backup)

        self._backup_host = create_dual_scroll_table_host(self.tab_backup)
        self._backup_host["container"].grid(row=2, column=0, sticky="nsew")
        self.backup_table_frame = self._backup_host["inner"]

    def load_backups(self) -> Any:
        """Fetch genuine backup metadata and render 7-column backup table."""
        b_type = self.backup_type_filter_opt.get() if hasattr(self, "backup_type_filter_opt") else "All Types"
        b_integ = self.backup_integ_filter_opt.get() if hasattr(self, "backup_integ_filter_opt") else "All Statuses"
        b_from = self.backup_date_from_entry.get().strip() if hasattr(self, "backup_date_from_entry") and self.backup_date_from_entry.get().strip() else None
        b_to = self.backup_date_to_entry.get().strip() if hasattr(self, "backup_date_to_entry") and self.backup_date_to_entry.get().strip() else None

        try:
            f_dt = datetime.strptime(b_from, "%Y-%m-%d").date() if b_from else None
            t_dt = datetime.strptime(b_to, "%Y-%m-%d").date() if b_to else None
            if f_dt and t_dt and f_dt > t_dt:
                raise ValueError("From Date cannot be later than To Date.")
        except ValueError as exc:
            messagebox.showerror("Invalid Backup Date Filter", f"Please enter valid YYYY-MM-DD dates.\n{exc}")
            return False

        chips = []
        if b_type != "All Types":
            def _rm_bt():
                self.backup_type_filter_opt.set("All Types")
                self.load_backups()
            chips.append(("type", f"Type: {b_type}", _rm_bt))
        if b_integ != "All Statuses":
            def _rm_bi():
                self.backup_integ_filter_opt.set("All Statuses")
                self.load_backups()
            chips.append(("integ", f"Integrity: {b_integ}", _rm_bi))
        if b_from:
            def _rm_bf():
                self.backup_date_from_entry.delete(0, "end")
                self.load_backups()
            chips.append(("from", f"From: {b_from}", _rm_bf))
        if b_to:
            def _rm_bto():
                self.backup_date_to_entry.delete(0, "end")
                self.load_backups()
            chips.append(("to", f"To: {b_to}", _rm_bto))

        if hasattr(self, "backup_filter_popover"):
            self.backup_filter_popover.refresh_badge()
        if hasattr(self, "backup_active_bar"):
            if chips:
                self.backup_active_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
            self.backup_active_bar.set_chips(chips)

        try:
            backups = list_backups(self.session)
        except Exception as exc:
            for w in self.backup_table_frame.winfo_children():
                w.destroy()
            ctk.CTkLabel(
                self.backup_table_frame,
                text=f"Error loading backups: {exc}",
                text_color="#dc3545",
            ).pack(padx=20, pady=20)
            self.backup_summary_label.configure(text="Failed to read backup repository.")
            return

        if b_type != "All Types":
            backups = [b for b in backups if (b.get("backup_type_display") or "") == b_type]
        if b_integ != "All Statuses":
            backups = [b for b in backups if (b.get("integrity_display") or "") == b_integ]
        if b_from:
            backups = [b for b in backups if (b.get("created_date") or "") >= b_from]
        if b_to:
            backups = [b for b in backups if (b.get("created_date") or "") <= b_to]

        self.backup_records = backups
        total_kb = sum(b["size_bytes"] for b in backups) / 1024.0
        latest_txt = f"{backups[0]['created_date']} {backups[0]['created_time']}" if backups else "None"
        self.backup_summary_label.configure(
            text=f"Total Snapshots: {len(backups)}  |  Storage Used: {total_kb:.1f} KB  |  Latest: {latest_txt}"
        )

        columns = [
            {"label": "Backup ID / File Name", "minsize": 215, "weight": 2, "anchor": "w"},
            {"label": "Created Date", "minsize": 95, "weight": 0, "anchor": "center"},
            {"label": "Created Time", "minsize": 90, "weight": 0, "anchor": "center"},
            {"label": "File Size", "minsize": 86, "weight": 0, "anchor": "e"},
            {"label": "Backup Type", "minsize": 155, "weight": 1, "anchor": "center"},
            {"label": "Integrity Status", "minsize": 120, "weight": 0, "anchor": "center"},
            {"label": "Actions", "minsize": 108, "weight": 0, "anchor": "center"},
        ]

        rows: List[Dict[str, Any]] = []
        for b in backups:
            integ_disp = b["integrity_display"]
            if integ_disp == "Verified: OK":
                integ_bg, integ_fg = "#198754", "white"
            elif integ_disp == "Not Verified":
                integ_bg, integ_fg = "#6c757d", "white"
            else:
                integ_bg, integ_fg = "#dc3545", "white"

            type_disp = b["backup_type_display"]
            is_auto = type_disp.startswith("Auto") or type_disp == "Automatic"
            type_color = ("#0d6efd", "#4da3ff") if type_disp == "Manual" else (
                ("#6f42c1", "#a370f7") if is_auto else ("gray45", "gray65")
            )

            actions = [
                {
                    "text": "View Details",
                    "width": 84,
                    "command": lambda fp=b["filepath"]: self._open_backup_details_dialog(fp),
                },
                {
                    "text": "Verify Integrity",
                    "width": 96,
                    "fg_color": "#0d6efd",
                    "hover_color": "#0b5ed7",
                    "command": lambda fp=b["filepath"]: self._handle_verify_backup(fp),
                },
                {
                    "text": "Restore",
                    "width": 66,
                    "fg_color": "#dc3545",
                    "hover_color": "#bd2130",
                    "command": lambda fp=b["filepath"]: self._handle_restore_selected_backup(fp),
                },
            ]

            rows.append(
                {
                    "cells": [
                        {"text": b["filename"], "bold": True},
                        {"text": b["created_date"]},
                        {"text": b["created_time"]},
                        {"text": b["size_display"], "bold": True},
                        {"text": type_disp, "bold": True, "text_color": type_color},
                        {"text": integ_disp, "badge_bg": integ_bg, "badge_fg": integ_fg},
                        {"text": ""},
                    ],
                    "actions": actions,
                }
            )

        render_data_table(
            self.backup_table_frame,
            columns,
            rows,
            "No backups found in the backup repository. Click 'Create Manual Backup' to create one.",
            cell_padx=8,
            cell_pady=7,
        )
        self.after_idle(self._backup_host["sync"])

    def _handle_manual_backup(self) -> None:
        try:
            res = create_backup(self.session, backup_type="MANUAL")
            self.load_backups()
            self.load_audit_logs()
            messagebox.showinfo(
                "Backup Completed",
                f"Manual SQLite backup created and verified successfully!\n\n"
                f"File: {res['filename']}\n"
                f"Created: {res['created_date']} {res['created_time']}\n"
                f"Size: {res['size_bytes']} bytes\n"
                f"Integrity Check: {res['integrity_display']}",
            )
        except Exception as exc:
            self.load_audit_logs()
            messagebox.showerror("Backup Failed", str(exc))

    def _open_backup_details_dialog(self, backup_filepath: str) -> Optional[ctk.CTkToplevel]:
        try:
            info = inspect_backup_details(self.session, backup_filepath)
        except Exception as exc:
            messagebox.showerror("Inspection Error", str(exc))
            return None

        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Backup Snapshot Details — {info['filename']}")
        dlg.geometry("540x430")
        dlg.minsize(480, 380)
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        install_app_scrolling(dlg)
        dlg.grid_rowconfigure(0, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        body = ctk.CTkScrollableFrame(dlg, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew", padx=16, pady=(14, 6))

        ctk.CTkLabel(
            body,
            text="Backup Snapshot Inspection",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        box = ctk.CTkFrame(body, fg_color=("gray90", "gray18"), corner_radius=6)
        box.pack(fill="x", pady=(0, 10))

        fields = [
            ("Backup File", info["filename"]),
            ("Created Date", info["created_date"]),
            ("Created Time", info["created_time"]),
            ("File Size", f"{info['size_display']} ({info['size_bytes']} bytes)"),
            ("Backup Type", info["backup_type"]),
            ("Integrity Status", info["integrity_message"]),
            ("EMS Schema Version", str(info["schema_version"])),
            ("Employees in Snapshot", str(info["employee_count"])),
            ("Users in Snapshot", str(info["user_count"])),
            ("Audit Rows in Snapshot", str(info["audit_count"])),
            ("Recorded Creator", str(info["created_by"])),
        ]
        for label, val in fields:
            row_f = ctk.CTkFrame(box, fg_color="transparent")
            row_f.pack(fill="x", padx=12, pady=3)
            ctk.CTkLabel(row_f, text=f"{label}:", width=165, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
            ctk.CTkLabel(row_f, text=val, anchor="w", wraplength=310, font=ctk.CTkFont(size=11)).pack(side="left", fill="x", expand=True)

        ctk.CTkButton(dlg, text="Close", width=110, command=dlg.destroy).grid(row=1, column=0, pady=(4, 14))
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        return dlg

    def _handle_verify_backup(self, backup_filepath: str) -> None:
        try:
            res = verify_backup_file(self.session, backup_filepath)
            self.load_backups()
            self.load_audit_logs()
            if res.get("valid"):
                messagebox.showinfo(
                    "Backup Integrity Verified",
                    f"Backup '{res['filename']}' passed integrity & compatibility checks.\n\n{res['message']}",
                )
            else:
                messagebox.showerror(
                    "Backup Verification Failed",
                    f"Backup '{res['filename']}' failed validation:\n\n{res['message']}",
                )
        except Exception as exc:
            self.load_audit_logs()
            messagebox.showerror("Verification Error", str(exc))

    def _handle_restore_selected_backup(self, backup_filepath: str) -> None:
        try:
            info = inspect_backup_details(self.session, backup_filepath)
        except Exception as exc:
            messagebox.showerror("Restore Pre-Check Failed", str(exc))
            return

        if not info["integrity_valid"]:
            messagebox.showerror(
                "Restore Rejected — Invalid Backup",
                f"Cannot restore '{info['filename']}':\n\n{info['integrity_message']}",
            )
            self.load_audit_logs()
            return

        confirm_msg = (
            f"Confirm Database Restore from Snapshot:\n\n"
            f"Backup File: {info['filename']}\n"
            f"Created: {info['created_date']} {info['created_time']}\n"
            f"Size: {info['size_display']}  |  Schema v{info['schema_version']}\n"
            f"Integrity Status: {info['integrity_message']}\n\n"
            "WARNING: Current active database records will be replaced by this selected snapshot.\n"
            "Before replacing data, EMS will automatically create and verify a Pre-Restore Safety Backup.\n\n"
            "Proceed with verified restore?"
        )
        if not messagebox.askyesno("Confirm Verified Database Restore", confirm_msg):
            return

        try:
            res = restore_backup_detailed(self.session, backup_filepath)
            self.load_backups()
            self._refresh_audit_filter_options()
            self.load_audit_logs()

            safety_name = res.get("safety_backup_file")
            safety_note = f"\nPre-Restore Safety Backup: {safety_name}" if safety_name else ""
            if not res.get("session_valid", True):
                messagebox.showwarning(
                    "Restore Completed — Re-Authentication Required",
                    f"Database restored and verified from '{res['restored_from']}'.{safety_note}\n\n"
                    "Your current Admin account state changed in the restored snapshot. Signing out now.",
                )
                top = self.winfo_toplevel()
                if hasattr(top, "logout"):
                    top.logout()
                return

            messagebox.showinfo(
                "Restore Completed Safely",
                f"Database restored and verified successfully from '{res['restored_from']}'.{safety_note}",
            )
        except Exception as exc:
            self.load_backups()
            self.load_audit_logs()
            messagebox.showerror("Restore Failed Safely", str(exc))

    def _setup_audit_tab(self) -> None:
        self.tab_audit.grid_rowconfigure(2, weight=1)
        self.tab_audit.grid_columnconfigure(0, weight=1)
        self._audit_overlay_open: bool = False
        self._audit_page_index: int = 0
        self._audit_page_size: int = 25

        header_row = ctk.CTkFrame(self.tab_audit, fg_color="transparent")
        header_row.grid(row=0, column=0, sticky="ew", padx=2, pady=(4, 6))
        header_row.grid_columnconfigure(0, weight=1)

        title_col = ctk.CTkFrame(header_row, fg_color="transparent")
        title_col.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            title_col,
            text="Audit Logs",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_col,
            text="Application Activity & Error Monitoring",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray60"),
            anchor="w",
        ).pack(anchor="w")

        hdr_right = ctk.CTkFrame(header_row, fg_color="transparent")
        hdr_right.grid(row=0, column=1, sticky="e")

        count_badge = ctk.CTkFrame(hdr_right, fg_color=("gray86", "gray20"), corner_radius=6)
        count_badge.pack(side="left", padx=(0, 10))
        self.audit_count_label = ctk.CTkLabel(
            count_badge,
            text="Showing 0 of 0 events",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=("gray20", "gray85"),
            padx=12,
            pady=5,
        )
        self.audit_count_label.pack()

        self.export_audit_btn = ctk.CTkButton(
            hdr_right,
            text="Export CSV",
            width=116,
            height=30,
            fg_color="#198754",
            hover_color="#157347",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._handle_export_audit_csv,
        )
        self.export_audit_btn.pack(side="left")

        self.audit_search_bar = ctk.CTkFrame(
            self.tab_audit,
            fg_color=("gray90", "gray18"),
            corner_radius=8,
        )
        self.audit_search_bar.grid(row=1, column=0, sticky="ew", padx=2, pady=(0, 6))
        self.audit_search_bar.grid_columnconfigure(0, weight=1)

        self.audit_search_entry = ctk.CTkEntry(
            self.audit_search_bar,
            height=32,
            placeholder_text="Search username, module, action, record, or details...",
        )
        self.audit_search_entry.grid(row=0, column=0, sticky="ew", padx=(10, 8), pady=8)
        self.audit_search_entry.bind("<Return>", lambda _e: self._on_apply_audit_filters())

        self.search_audit_btn = ctk.CTkButton(
            self.audit_search_bar,
            text="Search",
            width=78,
            height=32,
            fg_color="#0d6efd",
            hover_color="#0b5ed7",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._on_apply_audit_filters,
        )
        self.search_audit_btn.grid(row=0, column=1, padx=(0, 6), pady=8)

        self.toggle_filters_btn = ctk.CTkButton(
            self.audit_search_bar,
            text="Filter ▾",
            width=102,
            height=32,
            fg_color=("gray75", "#2b3a4a"),
            hover_color=("gray65", "#364b60"),
            text_color=("black", "white"),
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.toggle_audit_filter_overlay,
        )
        self.toggle_filters_btn.grid(row=0, column=2, padx=(0, 10), pady=8)

        self._audit_host = create_dual_scroll_table_host(self.tab_audit)
        self._audit_host["container"].grid(row=2, column=0, sticky="nsew")
        self.audit_table_frame = self._audit_host["inner"]

        pag_bar = ctk.CTkFrame(self.tab_audit, fg_color="transparent")
        pag_bar.grid(row=3, column=0, sticky="ew", padx=4, pady=(4, 2))
        pag_bar.grid_columnconfigure(0, weight=1)

        self.audit_page_label = ctk.CTkLabel(
            pag_bar,
            text="Page 1 of 1",
            font=ctk.CTkFont(size=11),
            text_color=("gray40", "gray65"),
            anchor="w",
        )
        self.audit_page_label.grid(row=0, column=0, sticky="w")

        pag_btns = ctk.CTkFrame(pag_bar, fg_color="transparent")
        pag_btns.grid(row=0, column=1, sticky="e")

        self.audit_prev_btn = ctk.CTkButton(
            pag_btns,
            text="◀ Prev",
            width=74,
            height=26,
            fg_color="gray45",
            hover_color="gray35",
            command=self._prev_audit_page,
        )
        self.audit_prev_btn.pack(side="left", padx=(0, 6))

        self.audit_next_btn = ctk.CTkButton(
            pag_btns,
            text="Next ▶",
            width=74,
            height=26,
            fg_color="gray45",
            hover_color="gray35",
            command=self._next_audit_page,
        )
        self.audit_next_btn.pack(side="left")

        self.audit_filter_overlay = ctk.CTkFrame(
            self.tab_audit,
            fg_color=("gray96", "#1e2228"),
            border_width=1,
            border_color=("gray70", "#3a4556"),
            corner_radius=10,
        )
        self._build_audit_overlay_contents()

    def _build_audit_overlay_contents(self) -> None:
        """Populate all structured filter controls inside the collapsible overlay popover."""
        ov = self.audit_filter_overlay
        ov.grid_columnconfigure(0, weight=1, uniform="ov_c")
        ov.grid_columnconfigure(1, weight=1, uniform="ov_c")

        hdr = ctk.CTkFrame(ov, fg_color="transparent")
        hdr.grid(row=0, column=0, columnspan=2, sticky="ew", padx=14, pady=(10, 6))
        ctk.CTkLabel(
            hdr,
            text="Filter Audit Events",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        ).pack(side="left")
        ctk.CTkButton(
            hdr,
            text="✕",
            width=28,
            height=24,
            fg_color="transparent",
            hover_color=("gray82", "gray30"),
            text_color=("gray20", "gray80"),
            command=self.close_audit_filter_overlay,
        ).pack(side="right")

        self._from_cell = ctk.CTkFrame(ov, fg_color="transparent")
        self._from_cell.grid(row=1, column=0, sticky="ew", padx=(14, 6), pady=4)
        ctk.CTkLabel(self._from_cell, text="From Date", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(anchor="w", pady=(0, 2))
        self.audit_date_from_entry = ctk.CTkEntry(self._from_cell, width=165, height=30, placeholder_text="YYYY-MM-DD")
        self.audit_date_from_entry.pack(fill="x")
        self.audit_date_from_entry.bind("<Return>", lambda _e: self._on_apply_audit_filters())

        self._to_cell = ctk.CTkFrame(ov, fg_color="transparent")
        self._to_cell.grid(row=1, column=1, sticky="ew", padx=(6, 14), pady=4)
        ctk.CTkLabel(self._to_cell, text="To Date", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(anchor="w", pady=(0, 2))
        self.audit_date_to_entry = ctk.CTkEntry(self._to_cell, width=165, height=30, placeholder_text="YYYY-MM-DD")
        self.audit_date_to_entry.pack(fill="x")
        self.audit_date_to_entry.bind("<Return>", lambda _e: self._on_apply_audit_filters())

        self._user_cell = ctk.CTkFrame(ov, fg_color="transparent")
        self._user_cell.grid(row=2, column=0, sticky="ew", padx=(14, 6), pady=4)
        ctk.CTkLabel(self._user_cell, text="User", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(anchor="w", pady=(0, 2))
        self.audit_user_opt = ctk.CTkOptionMenu(self._user_cell, values=["All Users"], width=165, height=30)
        self.audit_user_opt.set("All Users")
        self.audit_user_opt.pack(fill="x")

        self._module_cell = ctk.CTkFrame(ov, fg_color="transparent")
        self._module_cell.grid(row=2, column=1, sticky="ew", padx=(6, 14), pady=4)
        ctk.CTkLabel(self._module_cell, text="Module", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(anchor="w", pady=(0, 2))
        self.audit_module_opt = ctk.CTkOptionMenu(self._module_cell, values=["All Modules"], width=165, height=30)
        self.audit_module_opt.set("All Modules")
        self.audit_module_opt.pack(fill="x")

        self._action_cell = ctk.CTkFrame(ov, fg_color="transparent")
        self._action_cell.grid(row=3, column=0, sticky="ew", padx=(14, 6), pady=4)
        ctk.CTkLabel(self._action_cell, text="Action", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(anchor="w", pady=(0, 2))
        self.audit_action_opt = ctk.CTkOptionMenu(self._action_cell, values=["All Actions"], width=165, height=30)
        self.audit_action_opt.set("All Actions")
        self.audit_action_opt.pack(fill="x")

        self._result_cell = ctk.CTkFrame(ov, fg_color="transparent")
        self._result_cell.grid(row=3, column=1, sticky="ew", padx=(6, 14), pady=4)
        ctk.CTkLabel(self._result_cell, text="Result", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(anchor="w", pady=(0, 2))
        self.audit_outcome_opt = ctk.CTkOptionMenu(self._result_cell, values=["All Results", *VALID_OUTCOMES], width=165, height=30)
        self.audit_outcome_opt.set("All Results")
        self.audit_outcome_opt.pack(fill="x")

        self._severity_cell = ctk.CTkFrame(ov, fg_color="transparent")
        self._severity_cell.grid(row=4, column=0, columnspan=2, sticky="ew", padx=14, pady=4)
        ctk.CTkLabel(self._severity_cell, text="Severity", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(anchor="w", pady=(0, 2))
        self.audit_severity_opt = ctk.CTkOptionMenu(self._severity_cell, values=["All Severities", *VALID_SEVERITIES], width=165, height=30)
        self.audit_severity_opt.set("All Severities")
        self.audit_severity_opt.pack(fill="x")

        btn_row = ctk.CTkFrame(ov, fg_color="transparent")
        btn_row.grid(row=5, column=0, columnspan=2, sticky="ew", padx=14, pady=(10, 12))
        self.clear_audit_btn = ctk.CTkButton(
            btn_row,
            text="Clear All",
            width=120,
            height=30,
            fg_color="gray45",
            hover_color="gray35",
            command=self._clear_audit_filters,
        )
        self.clear_audit_btn.pack(side="left")

        self.apply_audit_btn = ctk.CTkButton(
            btn_row,
            text="Apply Filters",
            width=140,
            height=30,
            fg_color="#0d6efd",
            hover_color="#0b5ed7",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._on_apply_audit_filters,
        )
        self.apply_audit_btn.pack(side="right")

    def toggle_audit_filter_overlay(self) -> None:
        """Open or close the floating Audit Logs Filter overlay panel."""
        if self._audit_overlay_open:
            self.close_audit_filter_overlay(cancelled=True)
        else:
            self.open_audit_filter_overlay()

    def open_audit_filter_overlay(self) -> None:
        close_all_filter_popovers(self.winfo_toplevel())
        self._audit_filter_snap = {
            "from": self.audit_date_from_entry.get(),
            "to": self.audit_date_to_entry.get(),
            "user": self.audit_user_opt.get(),
            "module": self.audit_module_opt.get(),
            "action": self.audit_action_opt.get(),
            "outcome": self.audit_outcome_opt.get(),
            "severity": self.audit_severity_opt.get(),
        }
        self._audit_overlay_open = True
        top = self.tab_audit.winfo_toplevel()
        if not getattr(top, "_ems_audit_esc_bound", False):
            top._ems_audit_esc_bound = True

            def _on_audit_esc(_e=None) -> None:
                try:
                    if self.winfo_exists() and self._audit_overlay_open:
                        self.close_audit_filter_overlay(cancelled=True)
                except Exception:
                    pass

            top.bind("<Escape>", _on_audit_esc, add="+")
        try:
            scale = ctk.ScalingTracker.get_widget_scaling(self.tab_audit) or 1.0
        except Exception:
            scale = 1.0
        y_px = self.audit_search_bar.winfo_y() + self.audit_search_bar.winfo_height()
        y_logical = round(y_px / scale) + 4 if y_px > 10 else 104
        self.audit_filter_overlay.place(relx=1.0, x=-6, y=max(96, y_logical), anchor="ne")
        self.audit_filter_overlay.lift()
        self._update_filter_badge_text()

    def close_audit_filter_overlay(self, cancelled: bool = False) -> None:
        was_open = self._audit_overlay_open
        self._audit_overlay_open = False
        self.audit_filter_overlay.place_forget()
        if was_open and cancelled and self._audit_filter_snap:
            self.audit_date_from_entry.delete(0, "end")
            self.audit_date_from_entry.insert(0, self._audit_filter_snap.get("from", ""))
            self.audit_date_to_entry.delete(0, "end")
            self.audit_date_to_entry.insert(0, self._audit_filter_snap.get("to", ""))
            self.audit_user_opt.set(self._audit_filter_snap.get("user", "All Users"))
            self.audit_module_opt.set(self._audit_filter_snap.get("module", "All Modules"))
            self.audit_action_opt.set(self._audit_filter_snap.get("action", "All Actions"))
            self.audit_outcome_opt.set(self._audit_filter_snap.get("outcome", "All Results"))
            self.audit_severity_opt.set(self._audit_filter_snap.get("severity", "All Severities"))
        self._update_filter_badge_text()

    def _update_filter_badge_text(self) -> None:
        active = 0
        if self.audit_date_from_entry.get().strip():
            active += 1
        if self.audit_date_to_entry.get().strip():
            active += 1
        if self.audit_user_opt.get() != "All Users":
            active += 1
        if self.audit_module_opt.get() != "All Modules":
            active += 1
        if self.audit_action_opt.get() != "All Actions":
            active += 1
        if self.audit_outcome_opt.get() != "All Results":
            active += 1
        if self.audit_severity_opt.get() != "All Severities":
            active += 1
        caret = "▴" if self._audit_overlay_open else "▾"
        label = f"Filter ({active}) {caret}" if active > 0 else f"Filter {caret}"
        self.toggle_filters_btn.configure(
            text=label,
            fg_color=("#0d6efd", "#1f538d") if (active > 0 or self._audit_overlay_open) else ("gray75", "#2b3a4a"),
            text_color="white" if (active > 0 or self._audit_overlay_open) else ("black", "white"),
        )

    def _on_apply_audit_filters(self) -> None:
        self._audit_page_index = 0
        self.close_audit_filter_overlay()
        self.load_audit_logs()

    def _prev_audit_page(self) -> None:
        if self._audit_page_index > 0:
            self._audit_page_index -= 1
            self._render_audit_page_slice()

    def _next_audit_page(self) -> None:
        total_pages = max(1, (len(self.audit_records) + self._audit_page_size - 1) // self._audit_page_size)
        if self._audit_page_index + 1 < total_pages:
            self._audit_page_index += 1
            self._render_audit_page_slice()

    def _refresh_audit_filter_options(self) -> None:
        """Preserve active selections while updating dropdown values from real SQLite data."""
        try:
            opts = get_audit_filter_options(self.session)
        except Exception:
            return

        for menu, prefix, new_items in (
            (self.audit_user_opt, "All Users", opts.get("usernames", [])),
            (self.audit_module_opt, "All Modules", opts.get("modules", [])),
            (self.audit_action_opt, "All Actions", opts.get("actions", [])),
        ):
            cur_val = menu.get()
            values = [prefix] + [x for x in new_items if x]
            menu.configure(values=values)
            menu.set(cur_val if cur_val in values else prefix)

    def _clear_audit_filters(self) -> None:
        self.audit_search_entry.delete(0, "end")
        self.audit_date_from_entry.delete(0, "end")
        self.audit_date_to_entry.delete(0, "end")
        self.audit_user_opt.set("All Users")
        self.audit_module_opt.set("All Modules")
        self.audit_action_opt.set("All Actions")
        self.audit_outcome_opt.set("All Results")
        self.audit_severity_opt.set("All Severities")
        self._audit_page_index = 0
        self.close_audit_filter_overlay()
        self.load_audit_logs()

    def load_audit_logs(self) -> None:
        """Query filtered SQLite audit logs & fallback records and render compact paginated table."""
        self._refresh_audit_filter_options()
        self._update_filter_badge_text()

        search_q = self.audit_search_entry.get().strip() or None
        date_from = self.audit_date_from_entry.get().strip() or None
        date_to = self.audit_date_to_entry.get().strip() or None
        user_val = None if self.audit_user_opt.get() == "All Users" else self.audit_user_opt.get()
        mod_val = None if self.audit_module_opt.get() == "All Modules" else self.audit_module_opt.get()
        act_val = None if self.audit_action_opt.get() == "All Actions" else self.audit_action_opt.get()
        out_val = None if self.audit_outcome_opt.get() == "All Results" else self.audit_outcome_opt.get()
        sev_val = None if self.audit_severity_opt.get() == "All Severities" else self.audit_severity_opt.get()

        try:
            logs = list_audit_logs(
                self.session,
                limit=400,
                search=search_q,
                date_from=date_from,
                date_to=date_to,
                username=user_val,
                module=mod_val,
                action=act_val,
                outcome=out_val,
                severity=sev_val,
                include_fallback=True,
            )
        except Exception as exc:
            for w in self.audit_table_frame.winfo_children():
                w.destroy()
            ctk.CTkLabel(
                self.audit_table_frame,
                text=f"Error loading audit trail: {exc}",
                text_color="#dc3545",
            ).pack(padx=20, pady=20)
            return

        self.audit_records = logs
        self._audit_page_index = 0
        try:
            total_events = count_total_audit_events(self.session, include_fallback=True)
        except Exception:
            total_events = len(logs)
        self.audit_count_label.configure(text=f"Showing {len(logs)} of {total_events} events")
        self._render_audit_page_slice()

    def _render_audit_page_slice(self) -> None:
        """Render only the current page slice (up to 25 rows) for zero-lag responsiveness."""
        logs = self.audit_records
        total_filtered = len(logs)
        total_pages = max(1, (total_filtered + self._audit_page_size - 1) // self._audit_page_size)
        if self._audit_page_index >= total_pages:
            self._audit_page_index = total_pages - 1

        start_idx = self._audit_page_index * self._audit_page_size
        end_idx = min(total_filtered, start_idx + self._audit_page_size)
        page_slice = logs[start_idx:end_idx]

        if total_filtered == 0:
            self.audit_page_label.configure(text="Page 0 of 0")
        else:
            self.audit_page_label.configure(
                text=f"Page {self._audit_page_index + 1} of {total_pages}  (Rows {start_idx + 1}–{end_idx} of {total_filtered})"
            )
        self.audit_prev_btn.configure(state="normal" if self._audit_page_index > 0 else "disabled")
        self.audit_next_btn.configure(state="normal" if self._audit_page_index + 1 < total_pages else "disabled")

        columns = [
            {"label": "Log ID", "minsize": 58, "weight": 0, "anchor": "center"},
            {"label": "Date & Time", "minsize": 134, "weight": 0, "anchor": "center"},
            {"label": "User", "minsize": 84, "weight": 0, "anchor": "w"},
            {"label": "Role", "minsize": 84, "weight": 0, "anchor": "center"},
            {"label": "Module", "minsize": 130, "weight": 1, "anchor": "w"},
            {"label": "Action", "minsize": 132, "weight": 1, "anchor": "w"},
            {"label": "Result", "minsize": 80, "weight": 0, "anchor": "center"},
            {"label": "Severity", "minsize": 80, "weight": 0, "anchor": "center"},
            {"label": "Details", "minsize": 195, "weight": 2, "anchor": "w"},
            {"label": "View", "minsize": 106, "weight": 0, "anchor": "center"},
        ]

        outcome_palette = {
            "SUCCESS": ("#198754", "white"),
            "DENIED": ("#ffc107", "black"),
            "FAILURE": ("#dc3545", "white"),
        }
        severity_palette = {
            "INFO": ("#0d6efd", "white"),
            "WARNING": ("#ffc107", "black"),
            "ERROR": ("#fd7e14", "white"),
            "CRITICAL": ("#b02a37", "white"),
        }

        rows: List[Dict[str, Any]] = []
        for entry in page_slice:
            out_bg, out_fg = outcome_palette.get(entry["outcome"], ("#6c757d", "white"))
            sev_val_str = entry.get("severity") or "INFO"
            sev_bg, sev_fg = severity_palette.get(sev_val_str, ("#6c757d", "white"))

            raw_id = str(entry["id"])
            id_disp = raw_id if raw_id.startswith("FB-") else f"#{raw_id}"
            raw_det = entry.get("details") or "—"
            src_prefix = "[FALLBACK] " if entry.get("event_source") == "FALLBACK_LOG" else ""
            short_det = src_prefix + (raw_det if len(raw_det) <= 50 else raw_det[:47] + "...")

            rows.append(
                {
                    "cells": [
                        {"text": id_disp, "bold": True},
                        {"text": str(entry.get("timestamp") or "N/A"), "font_size": 10},
                        {"text": str(entry.get("username") or "ANONYMOUS"), "bold": True},
                        {"text": str(entry.get("actor_role") or "N/A")},
                        {"text": str(entry.get("module") or "System")},
                        {"text": str(entry.get("action") or ""), "bold": True},
                        {"text": entry["outcome"], "badge_bg": out_bg, "badge_fg": out_fg},
                        {"text": sev_val_str, "badge_bg": sev_bg, "badge_fg": sev_fg},
                        {"text": short_det, "wraplength": 190, "text_color": ("gray30", "gray78")},
                        {"text": ""},
                    ],
                    "actions": [
                        {
                            "text": "View Details",
                            "width": 84,
                            "command": lambda rec=entry: self._open_audit_details_dialog(rec),
                        }
                    ],
                }
            )

        render_data_table(
            self.audit_table_frame,
            columns,
            rows,
            "No audit records match the current filter criteria.",
            cell_padx=6,
            cell_pady=5,
        )
        self.after_idle(self._audit_host["sync"])

    def _open_audit_details_dialog(self, record: Dict[str, Any]) -> ctk.CTkToplevel:
        """Read-only modal inspecting full sanitized audit event metadata & details."""
        dlg = ctk.CTkToplevel(self)
        dlg.title(f"Audit Event Details — {record.get('id')}")
        dlg.geometry("620x480")
        dlg.minsize(540, 420)
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()
        install_app_scrolling(dlg)
        dlg.grid_rowconfigure(1, weight=1)
        dlg.grid_columnconfigure(0, weight=1)

        meta_box = ctk.CTkFrame(dlg, fg_color=("gray90", "gray18"), corner_radius=6)
        meta_box.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 8))

        target_str = f"{record.get('entity_type') or 'SYSTEM'}"
        if record.get("record_id") is not None:
            target_str += f" ({record['record_id']})"

        pairs = [
            ("Log ID", str(record.get("id"))),
            ("Timestamp", str(record.get("timestamp") or "N/A")),
            ("Event Source", str(record.get("event_source") or "SQLITE")),
            ("Acting User", str(record.get("username") or "ANONYMOUS")),
            ("Role", str(record.get("actor_role") or "N/A")),
            ("Module", str(record.get("module") or "System")),
            ("Action", str(record.get("action") or "")),
            ("Target Record", target_str),
            ("Result / Outcome", str(record.get("outcome") or "")),
            ("Severity", str(record.get("severity") or "INFO")),
            ("Error Category", str(record.get("error_category") or "None")),
        ]
        for idx, (k, v) in enumerate(pairs):
            rf = ctk.CTkFrame(meta_box, fg_color="transparent")
            rf.pack(fill="x", padx=12, pady=2)
            ctk.CTkLabel(rf, text=f"{k}:", width=135, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
            ctk.CTkLabel(rf, text=v, anchor="w", font=ctk.CTkFont(size=11)).pack(side="left", fill="x", expand=True)

        det_box = ctk.CTkTextbox(dlg, wrap="word", font=ctk.CTkFont(family="Consolas", size=11))
        det_box.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
        det_box.insert("1.0", record.get("details") or "No additional diagnostic details recorded.")
        det_box.configure(state="disabled")

        ctk.CTkButton(dlg, text="Close", width=110, command=dlg.destroy).grid(row=2, column=0, pady=(2, 14))
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        return dlg

    def _handle_export_audit_csv(self) -> None:
        if not self.audit_records:
            messagebox.showinfo("Export Notice", "No filtered audit records available to export.")
            return

        out_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            initialfile="ems_audit_logs_export.csv",
        )
        if out_path:
            try:
                export_audit_logs_csv(self.session, self.audit_records, out_path, excel_bom=True)
                self.load_audit_logs()
                messagebox.showinfo("Export Successful", f"Exported {len(self.audit_records)} audit log(s) to:\n{out_path}")
            except Exception as exc:
                messagebox.showerror("Export Failed", str(exc))
