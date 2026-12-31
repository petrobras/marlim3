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

A text that never changes but with the language needs no ``retranslate()``: ``say(button, setText="common.browse")``
sets it now and again on each change.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QLibraryInfo, QObject, Qt, QTranslator
from PySide6.QtWidgets import QApplication, QWidget

_SAID = "_said"  # the dynamic property with the texts of ``say``: it lives as long as the widget itself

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
    return [w for w in QApplication.topLevelWidgets() if _alive(w) and w.parentWidget() is None]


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


def say[W: QWidget](widget: W, **texts: str) -> W:
    """Give ``widget`` its fixed texts, by setter: ``say(QPushButton(), setText="key")``. They follow the language."""
    from ..core.i18n import tr

    widget.setProperty(_SAID, {**(widget.property(_SAID) or {}), **texts})
    for setter, key in texts.items():
        getattr(widget, setter)(tr(key))
    return widget


def broadcast_language() -> None:
    """Tell every widget that the language changed (``Retranslatable.retranslate``)."""
    for widget in QApplication.allWidgets():
        if _alive(widget) and (texts := widget.property(_SAID)):
            say(widget, **texts)
    for top in _roots():
        if _alive(top):  # still: a window can go while another is told
            QCoreApplication.sendEvent(top, QEvent(QEvent.Type.LanguageChange))


def _tell(widget: QWidget, change: QEvent.Type) -> None:
    """Send ``change`` to ``widget``, then to what is in it.

    Any of them can go while another is told: its owner lets go of it, or Python collects a window without a
    parent. So each one is looked at just before its turn, not when the list is made."""
    if not _alive(widget):
        return
    QCoreApplication.sendEvent(widget, QEvent(change))
    if not _alive(widget):
        return
    for child in widget.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
        _tell(child, change)


def broadcast_theme() -> None:
    """Tell every widget that the theme changed (``Themed.apply_theme``), parents first."""
    for top in _roots():
        _tell(top, THEME_CHANGE)


def broadcast_units() -> None:
    """Tell every widget that the units shown changed (``UnitAware.apply_units``), parents first."""
    for top in _roots():
        _tell(top, UNITS_CHANGE)
