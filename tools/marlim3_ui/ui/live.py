"""Language and theme changes as events: every widget updates itself, no hand-written chains.

* **Language.** ``set_language(code)`` switches our catalogue and Qt's own translations
  (standard buttons such as *Cancelar*), then ``broadcast_language()`` sends Qt's
  ``QEvent.LanguageChange`` to each top-level widget; Qt forwards it to the children, parent
  first. A widget that mixes in ``Retranslatable`` has its ``retranslate()`` called.
* **Theme.** ``broadcast_theme()`` sends ``THEME_CHANGE`` down the same tree (after
  ``theme.apply``, or when the OS scheme changed). A widget that mixes in ``Themed`` has its
  ``apply_theme()`` called.
* **Units.** ``broadcast_units()`` sends ``UNITS_CHANGE`` the same way when the units shown change
  (``core.unit_system``): a widget that mixes in ``UnitAware`` has its ``apply_units()`` called.

Put the mixin first: ``class StartPage(Retranslatable, QWidget)``. A widget updates only itself
and the non-widget objects it owns (a syntax highlighter, say): its child widgets get their
own event. Calling ``retranslate()`` once in ``__init__`` is still how a widget fills its texts.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QLibraryInfo, QObject, Qt, QTranslator
from PySide6.QtWidgets import QApplication, QWidget

THEME_CHANGE = QEvent.Type(QEvent.registerEventType())
UNITS_CHANGE = QEvent.Type(QEvent.registerEventType())


class Retranslatable:
    """Mixin for a QWidget with ``retranslate()``: called on every language change."""

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.LanguageChange:
            self.retranslate()
        super().changeEvent(event)

    def retranslate(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


class Themed:
    """Mixin for a QWidget with ``apply_theme()``: called on every theme change."""

    def event(self, event: QEvent) -> bool:
        if event.type() == THEME_CHANGE:
            self.apply_theme()
            return True
        return super().event(event)

    def apply_theme(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


class UnitAware:
    """Mixin for a QWidget with ``apply_units()``: called whenever the units shown change."""

    def event(self, event: QEvent) -> bool:
        if event.type() == UNITS_CHANGE:
            self.apply_units()
            return True
        return super().event(event)  # type: ignore[misc]  # the QWidget it is mixed into

    def apply_units(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


def _alive(obj: QObject) -> bool:
    from shiboken6 import isValid

    return isValid(obj)


def _roots() -> list[QWidget]:
    """Windows without a parent: a dialog with one hears from its parent, so it is told once."""
    return [w for w in QApplication.topLevelWidgets() if w.parentWidget() is None and _alive(w)]


def _qt_translator() -> QTranslator:
    """Qt's own strings: one translator, installed once (installing sends a language change of its
    own) and reloaded in place, so a switch is announced exactly once."""
    from ..app.context import context

    ctx = context()
    if ctx.language is None:
        ctx.language = QTranslator(ctx)
        QCoreApplication.installTranslator(ctx.language)
    return ctx.language


def set_language(code: str) -> None:
    """Switch the interface language (ours and Qt's) and tell every widget."""
    from ..core import i18n

    i18n.set_language(code)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if not _qt_translator().load(f"qtbase_{i18n.language().replace('-', '_')}", folder):
        _qt_translator().load("qtbase_en", folder)  # Qt's source strings are English anyway
    broadcast_language()


def broadcast_language() -> None:
    """Tell every widget that the language changed (``Retranslatable.retranslate``)."""
    for top in _roots():
        QCoreApplication.sendEvent(top, QEvent(QEvent.Type.LanguageChange))


def _send_theme(widget: QWidget) -> None:
    QCoreApplication.sendEvent(widget, QEvent(THEME_CHANGE))
    for child in widget.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
        if _alive(child):
            _send_theme(child)


def broadcast_theme() -> None:
    """Tell every widget that the theme changed (``Themed.apply_theme``), parents first."""
    for top in _roots():
        _send_theme(top)


def _send_units(widget: QWidget) -> None:
    QCoreApplication.sendEvent(widget, QEvent(UNITS_CHANGE))
    for child in widget.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
        if _alive(child):
            _send_units(child)


def broadcast_units() -> None:
    """Tell every widget that the units shown changed (``UnitAware.apply_units``), parents first."""
    for top in _roots():
        _send_units(top)
