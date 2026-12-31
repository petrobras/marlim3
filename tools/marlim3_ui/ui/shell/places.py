"""*Voltar*: the tabs of the window shown before the current one, as a browser's Back.

A ``Place`` is what the window's tabs show: the page, the model (its tab is over every page that uses it) and
the tab inside the page: a view of the model, a view of Resultados, AP or VFP… The window notes the place once
the event that changed it is over, so a double click that opens another view, on another page, is one step
and goes back at once. A closed model (or one moved to another window) takes its views along.

``PlaceHost`` is a mixin of ``MainWindow``. A page with tabs of its own tells them by ``current_tab()``,
``show_tab(name)``, ``tab_title(name)`` and the signal ``tabChanged``; the model in Modelos, by its views.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer

from ...app.commands import BY_ID, PAGE_COMMANDS
from ...core.i18n import tr
from ..command_actions import tooltip
from ..document_parts import VIEW_KEYS
from ..document_tabs import PendingTab
from .host import Window

if TYPE_CHECKING:
    from ..document_tab import DocumentTab

LIMIT = 50  # places remembered
MODELS = "models"
PAGE_TITLES = {name: title for name, _icon, title in PAGE_COMMANDS}


@dataclass(frozen=True)
class Place:
    page: str
    model: DocumentTab | None = None  # None: whichever is open
    tab: str = ""  # inside the page; "" when it has none

    def alike(self, other: Place) -> bool:
        """Whether going from one to the other would change nothing on screen."""
        return (self.page, self.tab) == (other.page, other.tab) and (
            self.model is other.model or self.model is None or other.model is None)


class Trail:
    """The places before the current one, the latest last; two alike never follow each other."""

    def __init__(self) -> None:
        self.past: list[Place] = []
        self.here: Place | None = None

    def arrive(self, place: Place) -> None:
        """The window shows ``place`` now."""
        if self.here is not None and not self.here.alike(place):
            self.past.append(self.here)
            del self.past[:-LIMIT]
        while self.past and self.past[-1].alike(place):
            self.past.pop()
        self.here = place

    def back(self) -> Place | None:
        """The place to go back to, taken off the trail; the window arrives there next."""
        if not self.past:
            return None
        self.here = None
        return self.past.pop()

    def forget(self, model: DocumentTab) -> None:
        """``model`` left the window: so do its views; the other pages keep their place, with another model."""
        places = [p if p.model is not model else replace(p, model=None)
                  for p in (*self.past, *([self.here] if self.here is not None else []))
                  if p.model is not model or p.page != MODELS]
        gone = self.here is not None and self.here.model is model and self.here.page == MODELS
        kept: list[Place] = []
        for place in places:
            if not kept or not kept[-1].alike(place):
                kept.append(place)
        self.here = kept.pop() if kept and not gone else None
        self.past = kept


class PlaceHost(Window):
    def _init_places(self) -> None:
        self._trail = Trail()
        self._arrival = QTimer(self, singleShot=True, interval=0)  # once the event that moved it is over
        self._arrival.timeout.connect(self._arrived)
        self.pages.currentChanged.connect(self._moved)
        self.documents.currentChanged.connect(self._moved)

    def showEvent(self, e) -> None:  # noqa: N802 - Qt API
        super().showEvent(e)
        self._moved()  # the first place is the one the window opens on

    def _moved(self, *_a) -> None:
        self._arrival.start()

    def place(self) -> Place | None:
        """Where the window is; None on the start page, and while a model of the session is being opened."""
        page, model = self.current_page(), self.current_tab()
        if isinstance(self.documents.currentWidget(), PendingTab) or (page == MODELS and model is None):
            return None
        if page == MODELS:
            return Place(page, model, model.current_view())
        widget = self.built_page(page)
        return Place(page, model, widget.current_tab() if hasattr(widget, "current_tab") else "")

    def _arrived(self) -> None:
        place = self.place() if self.isVisible() else None
        if place is not None:
            self._trail.arrive(place)
            self._update_actions()

    def go_back(self) -> None:
        """The tab shown before this one: another view, page or model."""
        place = self._trail.back()
        if place is None:
            return
        if place.model is not None:
            self.documents.setCurrentWidget(place.model)
        if place.page == MODELS:
            place.model.show_view(place.tab)
        elif place.tab:
            self.page(place.page).show_tab(place.tab)
        self.show_page(place.page)
        self._trail.arrive(self.place() or place)  # as it is now: with the model open, if it had none
        self._update_actions()

    def _place_title(self, place: Place) -> str:
        model = place.model.title() if place.model is not None else ""
        if place.page == MODELS:
            return f"{model} › {tr(VIEW_KEYS[place.tab])}"
        tab = self.built_page(place.page).tab_title(place.tab) if place.tab else ""
        title = tr(PAGE_TITLES[place.page]) + (f" › {tab}" if tab else "")
        return f"{title} · {model}" if model and place.model is not self.current_tab() else title

    def _update_back(self) -> None:
        """The button says where it goes."""
        past = self._trail.past
        text = tr("menu.back.to", place=self._place_title(past[-1]).replace("&", "&&")) if past else None
        self.commands.action("go.back").setToolTip(tooltip(BY_ID["go.back"], text))
