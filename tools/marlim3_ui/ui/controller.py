"""Bridges the core document to the widgets.

* ``flush()`` applies pending cell drafts; it runs before save, run, undo,
  selection changes and row operations.
* Edits go through ``Editor`` with the current revision; rejections are
  reported, never silently dropped.
* A file watcher reloads clean documents changed elsewhere and asks when
  there are unsaved changes here.
"""

from __future__ import annotations

import os

import logging
from pathlib import Path
from typing import Any
from collections.abc import Callable

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from ..core import geometry
from ..core import i18n
from ..core import jsonpointer as jp
from ..core import references
from ..core import schema as schema_mod
from ..core import translation
from ..core.editing import Editor
from ..core.i18n import tr
from ..core.jsondoc import Document, EditError, strip_null_members
from ..core.schema import PropertyHelp, SchemaIndex

Confirm = Callable[[str, str], bool]
log = logging.getLogger(__name__)
WATCH_DELAY_MS = 250  # changes on disk settle (editors write in steps) before the file is compared
SAVE_QUIET_MS = 300  # our own save does not count as a change on disk


def _confirm_unreferenced(self: Any, pointer: str) -> bool:
    """Removing an item others refer to (a fluid, a material…) is confirmed, with how many do."""
    model = self.model if self.doc is not None and self.doc.visual_ok else None
    found = references.users(model, pointer) if isinstance(model, dict) else []
    if not found:
        return True
    listing = "\n".join("• " + jp.display(p) for p in found[:8]) + ("\n…" if len(found) > 8 else "")
    return self.confirm(tr("dialog.removeUsed.title"),
                        tr("dialog.removeUsed.text", item=jp.display(pointer), count=len(found), list=listing))


def _command(name: str):
    """A controller method that applies the drafts, then runs ``Editor.<name>(*args, revision)``.

    Pointers and values given with Portuguese keys (the views that read ``model``) reach an English
    document with its own keys (``_to_doc``)."""

    def run(self, *args) -> bool:
        self.flush()
        target = args[0] if name == "remove" else jp.child(args[0], args[1]) if name == "remove_row" else None
        if target is not None and not _confirm_unreferenced(self, target):
            return False
        args = _to_doc(self, name, args)
        return self._guard(lambda: getattr(self.editor, name)(*args, self.doc.revision))

    run.__name__ = run.__qualname__ = name
    run.__doc__ = f"``Editor.{name}`` at the current revision, after the drafts are applied; False if rejected."
    return run


def _to_doc(ctl: DocumentController, name: str, args: tuple) -> tuple:
    """``args`` of an edit command with the document's own keys (an English document's)."""
    if ctl.language != "en":
        return args
    if name == "set_values":
        return ([(ctl.doc_pointer(p), translation.to_en(v)) for p, v in args[0]],) + tuple(args[1:])
    if name == "insert":  # (parent, key or None, value)
        parent, key, value = args
        doc_parent = ctl.doc_pointer(parent)
        if key is not None:
            key = jp.leaf(translation.doc_pointer(ctl.value, jp.child(parent, key)))
        return (doc_parent, key, translation.to_en(value))
    out = list(args)
    if out and isinstance(out[0], str):
        out[0] = ctl.doc_pointer(out[0])
    return tuple(translation.to_en(a) if isinstance(a, (dict, list)) else a for a in out)


def cached(ctl: DocumentController, name: str, compute: Callable[[Document], Any]) -> Any:
    """``compute(doc)`` once per parse of the document (a new parse after every edit, undo or reload);
    None while the document cannot be read as a model."""
    ctl = ctl.__dict__.get("_ctl", ctl)  # the active document's: kept on its own controller, across switches
    doc = ctl.doc
    if doc is None or not doc.visual_ok:
        return None
    store: dict[str, tuple[object, Any]] = ctl.__dict__.setdefault("_per_parse", {})
    parsed = doc.parsed
    hit = store.get(name)
    if hit is None or hit[0] is not parsed:
        hit = store[name] = (parsed, compute(doc))
    return hit[1]


def known(ctl: DocumentController, name: str, stale: bool = False) -> Any:
    """What ``cached`` keeps under ``name`` for this parse, else None; ``stale``: of an earlier one too."""
    ctl = ctl.__dict__.get("_ctl", ctl)
    hit = ctl.__dict__.get("_per_parse", {}).get(name)
    return hit[1] if hit is not None and ctl.doc is not None and (stale or hit[0] is ctl.doc.parsed) else None


def line(ctl: DocumentController, which: str) -> geometry.Line:
    """The geometry of the production or the service line, built once per parse for every view: read it, never
    change it. An empty one while the document cannot be read as a model."""
    built = cached(ctl, f"line {which} {i18n.language()}",  # its diagnostics are translated
                   lambda _doc: geometry.build_line(ctl.model, which))
    return built if built is not None else geometry.build_line(None, which)


def nearest(ctl: DocumentController, pointer: str) -> str:
    """The document's own pointer for ``pointer``, or for the closest object or list above it that exists."""
    found = ctl.doc_pointer(pointer)
    while found and (ctl.doc is None or ctl.doc.node(found) is None):
        found = jp.parent(found) or ""
    return found


class FileWatch(QObject):
    """Watches the document's file: reloads a clean document changed elsewhere, asks when it is dirty."""

    def __init__(self, docs: DocumentController):
        super().__init__(docs)
        self.docs = docs
        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._changed)
        self.timer = QTimer(self, singleShot=True, interval=WATCH_DELAY_MS)
        self.timer.timeout.connect(self.check)
        self.quiet = False  # while saving

    def watch(self, path: Path | None) -> None:
        if self.watcher.files():
            self.watcher.removePaths(self.watcher.files())
        if path:
            self.watcher.addPath(str(path))

    def hush(self) -> None:
        """Our own save is under way: ignore the change it makes (until ``settle``)."""
        self.quiet = True

    def settle(self) -> None:
        """The save is over: changes on disk count again once its own have been seen."""
        QTimer.singleShot(SAVE_QUIET_MS, self._end_quiet)

    def _end_quiet(self) -> None:
        self.quiet = False

    def _changed(self, _path: str) -> None:
        self.timer.start()

    def check(self) -> None:
        doc = self.docs.doc
        if not doc or not doc.path:
            return
        # Editors that save by replacing the file drop the watch; re-arm it.
        if doc.path.exists() and str(doc.path) not in self.watcher.files():
            self.watcher.addPath(str(doc.path))
        if self.quiet or not doc.disk_changed():
            return
        if not doc.dirty:
            self.docs.reload()
            self.docs.notice.emit(tr("notice.reloaded"))
        else:
            self.docs.externalChange.emit()


class DocumentController(QObject):
    changed = Signal()  # text / revision / parse changed
    pathChanged = Signal()
    selectionChanged = Signal(str, bool)  # pointer, reveal in tree (forced even if unchanged)
    helpChanged = Signal(str)  # pointer described by the help card
    error = Signal(str)  # an edit refused, a file that does not open
    fileError = Signal(str)  # the document's file could not be written, or read again
    notice = Signal(str)
    checked = Signal()  # the problems of a large document were found (``ui/problems.py``)
    externalChange = Signal()  # disk changed while dirty: ask the user

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.doc: Document | None = None
        self.refs = references.Resolver()  # ids that point into other lists (indiFluidoPro, idMaterial…)
        self.editor: Editor | None = None
        self.schema: SchemaIndex | None = None
        self.language = "pt"
        self.selection = ""
        self.help_pointer = ""
        self._flushers: list[Callable[[], None]] = []
        self.confirm: Confirm = lambda title, text: False
        self.file_watch = FileWatch(self)
        from ..app.context import context

        context().workspace.add_controller(self)  # unsaved inputs are found across windows before a run

    # ---- drafts

    def register_flusher(self, fn: Callable[[], None]) -> None:
        self._flushers.append(fn)

    def flush(self) -> None:
        for fn in self._flushers:
            fn()

    # ---- open / save

    @property
    def has_document(self) -> bool:
        return self.doc is not None

    @property
    def value(self) -> Any:
        """The document's value, built once per parse and shared: read it, never change it in place
        (``doc.value`` gives a fresh copy to change)."""
        return cached(self, "value", lambda doc: doc.value)

    # ---- the model with Portuguese keys (English documents are read as the engine reads them)

    @property
    def model(self) -> Any:
        """The document's value with Portuguese keys: itself, or an English document translated (cached
        per revision). What the XY, timeline, summary, sections, fluids and command bar read."""
        value = self.value
        if value is None or not self.language == "en":
            return value
        return cached(self, "model", lambda _doc: translation.to_pt(value))

    def doc_pointer(self, pointer: str) -> str:
        """The document's own pointer for a pointer with Portuguese keys (the same for Portuguese documents)."""
        value, doc = self.value, self.doc
        if self.language != "en" or value is None or doc is None or doc.node(pointer) is not None:
            return pointer
        return translation.doc_pointer(value, pointer)

    def model_pointer(self, pointer: str) -> str:
        """The Portuguese-key pointer of a document pointer (what the views compare with)."""
        return translation.model_pointer(pointer) if self.language == "en" else pointer

    def open(self, path: Path | str) -> bool:
        try:
            doc = Document.load(path)
        except (OSError, UnicodeDecodeError) as e:
            log.warning("could not open %s: %s", path, e)
            self.error.emit(tr("run.err.inputUnreadable", path=path, error=e))
            return False
        bom = doc.text.startswith("\ufeff")  # the engine refuses a model that starts with one
        text, removed = strip_null_members(doc.text[1:] if bom else doc.text)  # keys some tools write as null
        if removed or bom:  # removed: one undo step, the file unsaved until the user saves it
            doc.set_text(text, doc.revision)
        self._set_document(doc)
        if bom:
            self.notice.emit(tr("doc.bomRemoved"))
        if removed:
            shown = ", ".join(jp.display(p) for p in removed[:5]) + ("…" if len(removed) > 5 else "")
            self.notice.emit(tr("doc.nullsRemoved", count=len(removed), keys=shown))
        return True

    def _set_document(self, doc: Document) -> None:
        self.doc = doc
        self._refresh_schema()
        self.editor = Editor(doc, self.schema)
        self.file_watch.watch(doc.path)
        self.selection = ""
        self.help_pointer = ""
        self.pathChanged.emit()
        self.changed.emit()
        self.selectionChanged.emit("", False)
        self.helpChanged.emit("")

    def _refresh_schema(self) -> None:
        value = self.doc.value if self.doc and self.doc.parsed.ok else None
        language = schema_mod.detect_language(value)
        schema = schema_mod.for_document(value)
        if schema is not self.schema or language != self.language:
            self.language = language
            self.schema = schema
            if self.editor:
                self.editor.schema = self.schema

    def save(self, path: Path | str | None = None) -> bool:
        if not self.doc:
            return False
        self.flush()
        target = Path(path) if path else self.doc.path
        if target is None:
            return False
        if not self.doc.parsed.ok and not self.confirm(tr("dialog.saveInvalid.title"),
                                                       tr("dialog.saveInvalid.text", name=target.name)):
            return False  # the engine would refuse it: saved only when the user says so
        if target.exists() and not os.access(target, os.W_OK) and not self.confirm(
                tr("dialog.readOnly.title"), tr("dialog.readOnly.text", name=target.name)):
            return False
        self.file_watch.hush()
        try:
            try:
                self.doc.save(target)
            except EditError as e:
                if str(e) != "disk-changed":
                    raise
                if not self.confirm(tr("dialog.external.title"), tr("dialog.overwriteDisk.text", name=target.name)):
                    return False
                self.doc.save(target, force=True)
        except (OSError, EditError) as e:
            log.warning("could not save %s: %s", target, e)
            self.fileError.emit(str(e))
            return False
        finally:
            self.file_watch.settle()
        self.file_watch.watch(self.doc.path)
        self.pathChanged.emit()
        self.changed.emit()
        self.notice.emit(tr("notice.saved", path=self.doc.path))
        return True

    def reload(self) -> None:
        if not self.doc or not self.doc.path:
            return
        self.flush()  # drafts of an open cell count as edits too
        if self.doc.dirty and not self.confirm(tr("dialog.reload.title"),
                                               tr("dialog.reload.text", name=self.doc.path.name)):
            return
        try:
            self.doc.reload()
        except (OSError, UnicodeDecodeError) as e:
            self.fileError.emit(str(e))
            return
        self._after_edit()

    # ---- editing

    def _after_edit(self) -> None:
        self._refresh_schema()
        if self.doc and self.doc.node(self.selection) is None:
            self.selection = nearest(self, self.selection)
            self.selectionChanged.emit(self.selection, False)
        self.changed.emit()

    def _guard(self, fn: Callable[[], Any]) -> bool:
        if not self.doc or not self.editor:
            return False
        try:
            fn()
        except EditError as e:
            self.error.emit(str(e))
            return False
        self._after_edit()
        return True

    def edit_text(self, pointer: str, text: str) -> bool:
        pointer = self.doc_pointer(pointer)
        return self._guard(lambda: self.editor.set_text(pointer, text, self.doc.revision))

    def edit_block(self, cells: list[tuple[str, str]]) -> bool:
        return self._guard(lambda: self.editor.set_texts(cells, self.doc.revision))

    add_row = _command("add_row")  # (array pointer)
    remove_row = _command("remove_row")  # (array pointer, index)
    append_items = _command("append_items")  # (array pointer, [value, …]): one undo step
    remove_items = _command("remove_items")  # (array pointer, [index, …]): one undo step
    insert = _command("insert")  # (parent pointer, key or None, value)
    replace = _command("replace")  # (pointer, value)
    set_values = _command("set_values")  # ([(pointer, value), …]): one write, one undo step
    remove = _command("remove")  # (pointer)
    toggle_active = _command("toggle_active")  # (pointer)
    sort_by_schema = _command("sort_by_schema")  # ()

    def set_document_text(self, text: str, expected_revision: int | None = None) -> bool:
        """Whole-text edit from the Text view (allowed even when the JSON is invalid)."""
        if not self.doc:
            return False
        rev = self.doc.revision if expected_revision is None else expected_revision
        if text == self.doc.text:
            return True
        try:
            self.doc.set_text(text, rev)
        except EditError as e:
            self.error.emit(str(e))
            return False
        self._after_edit()
        return True

    def undo(self) -> None:
        self.flush()
        if self.doc and self.doc.undo():
            self._after_edit()

    def redo(self) -> None:
        self.flush()
        if self.doc and self.doc.redo():
            self._after_edit()

    # ---- selection and help

    def select(self, pointer: str, reveal: bool = True) -> None:
        """Select ``pointer``. ``reveal`` re-reveals it in the tree even when unchanged."""
        if not self.doc:
            return
        self.flush()
        pointer = self.doc_pointer(pointer)
        if self.doc.node(pointer) is None:
            return
        self.selection = pointer
        self.selectionChanged.emit(pointer, reveal)
        self.set_help(pointer)

    def set_help(self, pointer: str) -> None:
        self.help_pointer = pointer
        self.helpChanged.emit(pointer)

    def reference(self, pointer: str | None, cell: Any) -> references.Reference | None:
        """The item an id at ``pointer`` points to (label shown beside it), or None for other keys."""
        return self.refs.resolve(self.value, pointer, cell)

    def reference_choices(self, pointer: str | None) -> list[references.Target]:
        key = jp.split(pointer)[-1] if pointer and jp.split(pointer) else ""
        return self.refs.choices(self.value, key)

    def help_for(self, pointer: str) -> PropertyHelp | None:
        return self.schema.help(self.doc_pointer(pointer)) if self.schema else None
