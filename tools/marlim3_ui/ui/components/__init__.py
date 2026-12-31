"""Reusable widgets of the design system; ``python -m marlim3_ui.gallery`` shows them all.

Each one takes its colours, sizes and type from ``ui.design`` through the stylesheet or
``theme.tokens()`` at paint time, so a theme or density switch restyles it at once.
"""

from __future__ import annotations

from ..widgets import Banner, Panel
from .breadcrumb import Breadcrumb
from .buttons import SplitButton, button, ghost_button, icon_button
from .empty_state import EmptyState
from .icon_label import IconLabel, IconView
from .number_field import DecimalBox, NumberField
from .search_field import SearchField
from .segmented import SegmentedControl
from .status_chip import Spinner, StatusChip
from .switch import Switch
from .toast import Toast

__all__ = [
    "Banner", "Breadcrumb", "DecimalBox", "EmptyState", "IconLabel", "IconView", "NumberField", "Panel",
    "SearchField", "SegmentedControl", "Spinner", "SplitButton", "StatusChip", "Switch", "Toast", "button", "ghost_button",
    "icon_button",
]
