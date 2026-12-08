"""Compact, textless per-term switches shared by query pages."""
from PySide6.QtWidgets import QCheckBox


def term_checkbox(tooltip):
    checkbox = QCheckBox()
    checkbox.setToolTip(tooltip)
    checkbox.setAccessibleName(tooltip)
    checkbox.setFixedSize(16, 18)
    checkbox.setStyleSheet("QCheckBox { spacing: 0px; margin: 0px; padding: 0px; } "
                          "QCheckBox::indicator { width: 12px; height: 12px; }")
    return checkbox


def update_regex_options(whole, case, checked):
    if checked:
        whole.setChecked(False)
        case.setChecked(False)
    whole.setEnabled(not checked)
    case.setEnabled(not checked)
