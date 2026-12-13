"""
Placeholder page view for Employee Management System modules.

Presents module headers, planned functional descriptions, and explicit
development status banners without fabricating operational business data.
"""

import customtkinter as ctk
from app.core import config


class PlaceholderPage(ctk.CTkFrame):
    """
    Standard content frame for modules in the initial foundation phase.
    Accurately communicates module purpose and development status.
    """

    def __init__(self, master: ctk.CTkBaseClass, module_name: str, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)
        self.module_name = module_name
        self._build_ui()

    def _build_ui(self) -> None:
        """Construct the page layout based on whether this is the Dashboard or a placeholder."""
        header_frame = ctk.CTkFrame(self, corner_radius=8)
        header_frame.pack(fill="x", padx=24, pady=(24, 16))

        title_label = ctk.CTkLabel(
            header_frame,
            text=self.module_name,
            font=ctk.CTkFont(size=24, weight="bold"),
            anchor="w",
        )
        title_label.pack(fill="x", padx=20, pady=(16, 4))

        desc_text = config.MODULE_DESCRIPTIONS.get(
            self.module_name,
            "Detailed specifications for this module will be introduced in subsequent phases."
        )
        desc_label = ctk.CTkLabel(
            header_frame,
            text=desc_text,
            font=ctk.CTkFont(size=13),
            text_color=("gray30", "gray70"),
            anchor="w",
            wraplength=700,
            justify="left",
        )
        desc_label.pack(fill="x", padx=20, pady=(0, 16))

        content_card = ctk.CTkFrame(self, corner_radius=8)
        content_card.pack(fill="both", expand=True, padx=24, pady=(0, 24))

        if self.module_name == "Dashboard":
            self._build_dashboard_content(content_card)
        else:
            self._build_placeholder_content(content_card)

    def _build_dashboard_content(self, container: ctk.CTkFrame) -> None:
        """
        Dashboard initial content:
        - Application title
        - Project overview
        - Quality Goal: Q01 – Improve Reliability
        - Development status: Foundation Setup
        No fake operational data or statistics.
        """
        status_banner = ctk.CTkFrame(container, fg_color=("gray85", "gray20"), corner_radius=6)
        status_banner.pack(fill="x", padx=20, pady=(20, 16))

        status_tag = ctk.CTkLabel(
            status_banner,
            text="CURRENT PHASE: PHASE 1 — FOUNDATION SETUP",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("gray10", "gray90"),
        )
        status_tag.pack(anchor="w", padx=16, pady=10)

        overview_frame = ctk.CTkFrame(container, fg_color="transparent")
        overview_frame.pack(fill="x", padx=20, pady=8)
        overview_frame.grid_columnconfigure((0, 1), weight=1)

        info_box = ctk.CTkFrame(overview_frame, corner_radius=6)
        info_box.grid(row=0, column=0, sticky="nsew", padx=(0, 10), pady=6)

        info_title = ctk.CTkLabel(
            info_box,
            text="Project Overview",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        )
        info_title.pack(fill="x", padx=16, pady=(14, 8))

        info_items = [
            ("Application Title", config.APP_TITLE),
            ("Academic Subject", config.ACADEMIC_SUBJECT),
            ("Academic Session", config.ACADEMIC_SESSION),
            ("Quality Goal", config.QUALITY_GOAL),
            ("Development Status", config.DEVELOPMENT_STATUS),
        ]
        for label, val in info_items:
            row_frame = ctk.CTkFrame(info_box, fg_color="transparent")
            row_frame.pack(fill="x", padx=16, pady=3)
            ctk.CTkLabel(
                row_frame,
                text=f"{label}:",
                font=ctk.CTkFont(size=12, weight="bold"),
                width=140,
                anchor="w",
            ).pack(side="left")
            ctk.CTkLabel(
                row_frame,
                text=val,
                font=ctk.CTkFont(size=12),
                anchor="w",
                wraplength=260,
                justify="left",
            ).pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(info_box, text="", height=10).pack()

        # Quality Goal Box (Q01 - Improve Reliability)
        goal_box = ctk.CTkFrame(overview_frame, corner_radius=6)
        goal_box.grid(row=0, column=1, sticky="nsew", padx=(10, 0), pady=6)

        goal_title = ctk.CTkLabel(
            goal_box,
            text="Mandatory Q01 Reliability Target",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        )
        goal_title.pack(fill="x", padx=16, pady=(14, 8))

        ctk.CTkLabel(
            goal_box,
            text="Assigned Goal: Q01 – Improve Reliability\n"
                 "The system architecture is structured to support five mandatory "
                 "reliability pillars in future phases:",
            font=ctk.CTkFont(size=12),
            text_color=("gray25", "gray75"),
            anchor="w",
            justify="left",
            wraplength=340,
        ).pack(fill="x", padx=16, pady=(0, 8))

        for feat in config.PLANNED_RELIABILITY_FEATURES:
            feat_label = ctk.CTkLabel(
                goal_box,
                text=f"• {feat['name']}: {feat['description']}",
                font=ctk.CTkFont(size=11),
                text_color=("gray30", "gray70"),
                anchor="w",
                justify="left",
                wraplength=330,
            )
            feat_label.pack(fill="x", padx=20, pady=2)

        ctk.CTkLabel(goal_box, text="", height=10).pack()

        # Operational Note (No Fake Statistics)
        note_box = ctk.CTkFrame(container, corner_radius=6, fg_color=("gray90", "gray17"))
        note_box.pack(fill="x", padx=20, pady=(14, 20))

        ctk.CTkLabel(
            note_box,
            text="Notice on Operational Statistics",
            font=ctk.CTkFont(size=13, weight="bold"),
            anchor="w",
        ).pack(fill="x", padx=16, pady=(12, 4))

        ctk.CTkLabel(
            note_box,
            text="In compliance with academic standards and total quality guidelines, "
                 "no fabricated counts, fake revenue figures, or mock transactional charts "
                 "are displayed. Real-time statistics will populate once the database engine "
                 "and entity records are established in their scheduled phases.",
            font=ctk.CTkFont(size=12),
            text_color=("gray30", "gray70"),
            anchor="w",
            justify="left",
            wraplength=680,
        ).pack(fill="x", padx=16, pady=(0, 12))

    def _build_placeholder_content(self, container: ctk.CTkFrame) -> None:
        """
        Placeholder content for unbuilt modules:
        - Prominent 'Planned — Not Implemented' badge
        - Module architectural intent
        - Planned role access
        No fake operational data or nonfunctional buttons.
        """
        center_frame = ctk.CTkFrame(container, fg_color="transparent")
        center_frame.pack(expand=True, padx=40, pady=30)

        badge_frame = ctk.CTkFrame(center_frame, fg_color=("gray85", "gray25"), corner_radius=8)
        badge_frame.pack(pady=(0, 16))

        status_text = ctk.CTkLabel(
            badge_frame,
            text="Planned — Not Implemented",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=("gray10", "gray95"),
        )
        status_text.pack(padx=24, pady=10)

        info_label = ctk.CTkLabel(
            center_frame,
            text=(
                f"The '{self.module_name}' module is part of the approved 10-module scope.\n"
                "Its business logic, data models, and interactive views are scheduled for "
                "development in subsequent project phases.\n\n"
                "No business actions or mock database entries are exposed at this stage."
            ),
            font=ctk.CTkFont(size=13),
            text_color=("gray30", "gray70"),
            justify="center",
            wraplength=600,
        )
        info_label.pack(pady=(0, 20))

        scope_note = ctk.CTkLabel(
            center_frame,
            text=f"Quality Goal Alignment: Q01 – Improve Reliability | Subject: {config.ACADEMIC_SUBJECT}",
            font=ctk.CTkFont(size=11, slant="italic"),
            text_color=("gray40", "gray60"),
        )
        scope_note.pack()

