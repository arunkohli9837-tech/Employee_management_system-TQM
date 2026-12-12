"""
Compatibility wrapper mapping SettingsPage to BackupAuditPage.

Settings & Security has been redesigned into Backup & Audit Logs (2 tabs:
Backup & Recovery, Audit Logs), with Demo Data and Security & Diagnostics UI
sections removed per Task 20 requirements.
"""

from app.ui.pages.backup_audit_page import BackupAuditPage


class SettingsPage(BackupAuditPage):
    """Alias preserving compatibility for code referencing SettingsPage."""
    pass
