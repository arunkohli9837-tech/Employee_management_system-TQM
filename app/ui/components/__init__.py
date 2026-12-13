"""Reusable CustomTkinter UI components for Employee Management System."""

from app.ui.components.data_table import render_data_table
from app.ui.components.window_utils import apply_maximized_state, configure_maximized_startup

__all__ = ["apply_maximized_state", "configure_maximized_startup", "render_data_table"]
