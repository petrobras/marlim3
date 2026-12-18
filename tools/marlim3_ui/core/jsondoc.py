"""Strict JSON parsing with source spans, and the revisioned ``Document``.

The original text is the source of truth. The parser keeps the span of every
node so that edits are applied as text splices: the formatting, key order and
number spelling of everything the user did not touch survive a save.

Strict means: no comments, no trailing commas, no NaN/Infinity, no
non-finite numbers, and duplicate keys are reported (a duplicated key makes the
visual projections ambiguous, so they are suspended until it is fixed).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from collections.abc import Iterator

from . import jsonpointer as jp
from .i18n import tr
from .text_tools import newline_of

_WS = re.compile(r"[ \t\n\r]*")
_STRING = re.compile(r'"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"')
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?")
_MAX_DEPTH = 512


@dataclass
class Issue:
    """A problem anchored to a pointer and, when known, a text range."""

    pointer: str
    message: str
    severity: str = "error"  # error | warning | info
    source: str = "syntax"  # syntax | schema | geometry
    offset: int | None = None
    length: int | None = None


@dataclass(eq=False)
class Node:
    kind: str  # object | array | string | number | boolean | null
    start: int
    end: int
    pointer: str
    value: Any = None  # scalars only
    members: list[Member] | None = None
    items: list[Node] | None = None

    def to_python(self) -> Any:
        if self.kind == "object":
            return {m.key: m.value.to_python() for m in self.members or []}
        if self.kind == "array":
            return [n.to_python() for n in self.items or []]
        return self.value

    def child(self, token: str) -> Node | None:
        if self.kind == "object":
            found = None
            for m in self.members or []:
                if m.key == token:
                    found = m.value  # last wins, like the Python value
            return found
        if self.kind == "array":
            idx = jp.array_index(token)
            items = self.items or []
            if idx is not None and idx < len(items):
                return items[idx]
        return None

    def walk(self) -> Iterator[Node]:
        yield self
        for m in self.members or []:
            yield from m.value.walk()
        for n in self.items or []:
            yield from n.walk()


@dataclass(eq=False)
class Member:
    key: str
    key_start: int
    key_end: int
    value: Node


class _Syntax(Exception):
    def __init__(self, message: str, offset: int, length: int = 1):
        super().__init__(message)
        self.message = message
        self.offset = offset
        self.length = length


@dataclass
class ParseResult:
    root: Node | None
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Syntactically valid (duplicates and non-object roots may still exist)."""
        return self.root is not None

    @property
    def visual_ok(self) -> bool:
        """Safe to project into tree/table/plot: valid, object root, no duplicate keys."""
        return (
            self.root is not None
            and self.root.kind == "object"
            and not any(i.severity == "error" for i in self.issues)
        )


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.issues: list[Issue] = []

    def ws(self, pos: int) -> int:
        m = _WS.match(self.text, pos)
        return m.end() if m else pos  # the pattern matches the empty string: always a match

    def fail_at(self, pos: int, what: str | None = None) -> _Syntax:
        if pos >= len(self.text):
            return _Syntax(tr("parse.unexpectedEnd"), max(0, len(self.text) - 1))
        if what:
            return _Syntax(tr("parse.expected", what=what), pos)
        return _Syntax(tr("parse.unexpectedChar", char=self.text[pos]), pos)

    def value(self, pos: int, pointer: str, depth: int) -> Node:
        if depth > _MAX_DEPTH:
            raise _Syntax(tr("parse.tooDeep"), pos)
        text = self.text
        if pos >= len(text):
            raise self.fail_at(pos)
        c = text[pos]
        if c == "{":
            return self.obj(pos, pointer, depth)
        if c == "[":
            return self.arr(pos, pointer, depth)
        if c == '"':
            start, end, s = self.string(pos)
            return Node("string", start, end, pointer, s)
        if c == "-" or c.isdigit():
            return self.number(pos, pointer)
        for word, val in (("true", True), ("false", False), ("null", None)):
            if text.startswith(word, pos):
                kind = "null" if val is None else "boolean"
                return Node(kind, pos, pos + len(word), pointer, val)
        raise self.fail_at(pos, tr("parse.value"))

    def string(self, pos: int) -> tuple[int, int, str]:
        m = _STRING.match(self.text, pos)
        if not m:
            raise _Syntax(tr("parse.invalidString"), pos)
        return pos, m.end(), json.loads(m.group(0))

    def number(self, pos: int, pointer: str) -> Node:
        m = _NUMBER.match(self.text, pos)
        if not m or m.end() == pos:
            raise _Syntax(tr("parse.invalidNumber"), pos)
        raw = m.group(0)
        if m.group(1) is None and m.group(2) is None:
            val: int | float = int(raw)
        else:
            val = float(raw)
            if not math.isfinite(val):
                self.issues.append(
                    Issue(pointer, tr("parse.nonFinite"), offset=pos, length=len(raw))
                )
        return Node("number", pos, m.end(), pointer, val)

    def obj(self, pos: int, pointer: str, depth: int) -> Node:
        start = pos
        pos = self.ws(pos + 1)
        members: list[Member] = []
        seen: dict[str, int] = {}
        if pos < len(self.text) and self.text[pos] == "}":
            return Node("object", start, pos + 1, pointer, members=members)
        while True:
            if pos >= len(self.text) or self.text[pos] != '"':
                raise self.fail_at(pos, tr("parse.key"))
            ks, ke, key = self.string(pos)
            pos = self.ws(ke)
            if pos >= len(self.text) or self.text[pos] != ":":
                raise self.fail_at(pos, tr("parse.colon"))
            pos = self.ws(pos + 1)
            child_ptr = jp.child(pointer, key)
            node = self.value(pos, child_ptr, depth + 1)
            if key in seen:
                self.issues.append(
                    Issue(child_ptr, tr("parse.duplicateKey", key=key), offset=ks, length=ke - ks)
                )
            seen[key] = len(members)
            members.append(Member(key, ks, ke, node))
            pos = self.ws(node.end)
            if pos < len(self.text) and self.text[pos] == ",":
                pos = self.ws(pos + 1)
                continue
            if pos < len(self.text) and self.text[pos] == "}":
                return Node("object", start, pos + 1, pointer, members=members)
            raise self.fail_at(pos, tr("parse.comma"))

    def arr(self, pos: int, pointer: str, depth: int) -> Node:
        start = pos
        pos = self.ws(pos + 1)
        items: list[Node] = []
        if pos < len(self.text) and self.text[pos] == "]":
            return Node("array", start, pos + 1, pointer, items=items)
        while True:
            node = self.value(pos, jp.child(pointer, len(items)), depth + 1)
            items.append(node)
            pos = self.ws(node.end)
            if pos < len(self.text) and self.text[pos] == ",":
                pos = self.ws(pos + 1)
                continue
            if pos < len(self.text) and self.text[pos] == "]":
                return Node("array", start, pos + 1, pointer, items=items)
            raise self.fail_at(pos, tr("parse.comma"))


def parse(text: str) -> ParseResult:
    p = _Parser(text)
    start = 0
    if text.startswith("\ufeff"):
        start = 1  # tolerate a UTF-8 BOM; it stays in the text untouched
    try:
        pos = p.ws(start)
        root = p.value(pos, "", 0)
        end = p.ws(root.end)
        if end != len(text):
            raise _Syntax(tr("parse.trailing"), end, len(text) - end)
    except _Syntax as e:
        issues = p.issues + [Issue("", e.message, offset=e.offset, length=e.length)]
        return ParseResult(None, issues)
    except RecursionError:
        return ParseResult(None, p.issues + [Issue("", tr("parse.tooDeep"), offset=0)])
    if root.kind != "object":
        p.issues.append(Issue("", tr("parse.rootNotObject"), offset=root.start, length=1))
    return ParseResult(root, p.issues)


# ---------------------------------------------------------------- serialization


def dumps(value: Any) -> str:
    """Compact, standard JSON for a new value. Non-finite numbers are refused."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


# ---------------------------------------------------------------- text edits


@dataclass(frozen=True)
class TextEdit:
    start: int
    end: int
    text: str


class EditError(ValueError):
    pass


class StaleRevision(EditError):
    pass


_LONE_LF = re.compile(r"(?<!\r)\n")


def apply_edits(text: str, edits: list[TextEdit]) -> str:
    ordered = sorted(edits, key=lambda e: (e.start, e.end))
    for a, b in zip(ordered, ordered[1:]):
        if b.start < a.end:
            raise EditError("Overlapping edits")
    out = text
    for e in reversed(ordered):
        out = out[:e.start] + e.text + out[e.end:]
    return out


def _line_indent(text: str, pos: int) -> str:
    line_start = text.rfind("\n", 0, pos) + 1
    m = re.match(r"[ \t]*", text[line_start:])
    return m.group(0) if m else ""


def _separator(text: str, container: Node, first_start: int | None) -> str:
    """Whitespace style used between elements of ``container``."""
    if first_start is not None:
        between = text[container.start + 1:first_start]
        if "\n" in between:
            return "\n" + between.rsplit("\n", 1)[1]
        return " "
    return " "


def replace_value(text: str, node: Node, value: Any) -> TextEdit:
    return TextEdit(node.start, node.end, dumps(value))


def insert_member(text: str, obj: Node, key: str, value_text: str) -> TextEdit:
    if obj.kind != "object":
        raise EditError("Not an object")
    members = obj.members or []
    entry = f"{dumps(key)}: {value_text}"
    if members:
        sep = _separator(text, obj, members[0].key_start)
        last = members[-1].value
        return TextEdit(last.end, last.end, "," + sep + entry)
    return TextEdit(obj.start + 1, obj.end - 1, entry)


def _read_umask() -> int:
    mask = os.umask(0o022)  # reading the umask means setting it: done once, at import (single thread)
    os.umask(mask)
    return mask


_UMASK = _read_umask()


def default_mode() -> int:
    """Mode a new file gets from the umask (mkstemp would leave it 0600)."""
    return 0o666 & ~_UMASK


def write_atomic(target: Path, data: bytes) -> None:
    """``data`` into ``target`` all at once: a temporary file beside it, flushed to disk, then renamed over it
    (a crash leaves the old file or the new one, never half of it)."""
    target = Path(target)
    fd, tmp = tempfile.mkstemp(prefix="." + target.name + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        match_mode(tmp, target)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.chmod(tmp, 0o600)  # a read-only copy of a read-only target cannot be removed on Windows
            os.unlink(tmp)
        except OSError:
            pass
        raise


def match_mode(tmp: str | Path, target: Path) -> None:
    """Give a temporary file the target's mode, or the umask default when the target is new."""
    try:
        mode = target.stat().st_mode & 0o777 if target.exists() else default_mode()
        os.chmod(tmp, mode)
    except OSError:
        pass


def insert_members(text: str, obj: Node, entries: list[tuple[str, str]]) -> TextEdit:
    """Insert several new members in one edit (separate inserts into ``{}`` would touch the same spot)."""
    if obj.kind != "object":
        raise EditError("Not an object")
    if not entries:
        raise EditError("Nothing to insert")
    members = obj.members or []
    parts = [f"{dumps(k)}: {v}" for k, v in entries]
    if members:
        sep = _separator(text, obj, members[0].key_start)
        last = members[-1].value
        return TextEdit(last.end, last.end, "".join("," + sep + p for p in parts))
    return TextEdit(obj.start + 1, obj.end - 1, ", ".join(parts))


def insert_item(text: str, arr: Node, item_text: str) -> TextEdit:
    """Append ``item_text`` at the end of ``arr``, following its layout."""
    if arr.kind != "array":
        raise EditError("Not an array")
    items = arr.items or []
    if items:
        sep = _separator(text, arr, items[0].start)
        return TextEdit(items[-1].end, items[-1].end, "," + sep + item_text)
    return TextEdit(arr.start + 1, arr.end - 1, item_text)


def remove_item(text: str, arr: Node, index: int) -> TextEdit:
    items = arr.items or []
    if not 0 <= index < len(items):
        raise EditError("Index out of range")
    if len(items) == 1:
        return TextEdit(arr.start + 1, arr.end - 1, "")
    if index < len(items) - 1:
        return TextEdit(items[index].start, items[index + 1].start, "")
    return TextEdit(items[index - 1].end, items[index].end, "")


def remove_member(text: str, obj: Node, index: int) -> TextEdit:
    members = obj.members or []
    if not 0 <= index < len(members):
        raise EditError("Index out of range")
    if len(members) == 1:
        return TextEdit(obj.start + 1, obj.end - 1, "")
    if index < len(members) - 1:
        return TextEdit(members[index].key_start, members[index + 1].key_start, "")
    return TextEdit(members[index - 1].value.end, members[index].value.end, "")


def indent_unit(text: str) -> str:
    """Indentation step used by the document (two spaces when unknown)."""
    m = re.search(r"\n([ \t]+)\S", text)
    return m.group(1) if m else "  "


def pretty(value: Any, unit: str, base: str) -> str:
    """Indented JSON for a new value placed at an element starting with indentation ``base``."""
    if not isinstance(value, (dict, list)) or not value:
        return dumps(value)
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=1)
    lines = raw.split("\n")
    out = [lines[0]]
    for line in lines[1:]:
        stripped = line.lstrip(" ")
        depth = len(line) - len(stripped)
        out.append(base + unit * depth + stripped)
    return "\n".join(out)


def reindent(source: str, from_indent: str, to_indent: str) -> str:
    """Re-indent a multi-line snippet copied from one nesting level to another."""
    if from_indent == to_indent or "\n" not in source:
        return source
    lines = source.split("\n")
    out = [lines[0]]
    for line in lines[1:]:
        out.append(to_indent + line[len(from_indent):] if line.startswith(from_indent) else line)
    return "\n".join(out)


# ---------------------------------------------------------------- document


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Document:
    """An open model: text, revision, undo history and its parse.

    Every write declares the revision it was based on; a write based on an
    older revision is rejected instead of overwriting concurrent changes.
    """

    MAX_HISTORY = 500
    MAX_HISTORY_CHARS = 100_000_000  # undo copies of a 5 MB model stop at about 20, not 500 (2.5 GB)

    def __init__(self, text: str = "{}\n", path: Path | None = None):
        self.path: Path | None = Path(path) if path else None
        self._text = text
        self.revision = 1
        self._saved_text = text if path else None
        self._disk_digest: str | None = None
        self._undo: list[str] = []
        self._redo: list[str] = []
        self._parse = parse(text)

    # ---- loading / saving

    @classmethod
    def load(cls, path: Path | str) -> Document:
        path = Path(path).resolve()
        data = path.read_bytes()
        text = data.decode("utf-8")
        doc = cls(text, path)
        doc._disk_digest = _digest(data)
        return doc

    def disk_changed(self) -> bool:
        """True when the file on disk differs from what we loaded or saved."""
        if not self.path or self._disk_digest is None:
            return False
        try:
            return _digest(self.path.read_bytes()) != self._disk_digest
        except OSError:
            return True

    def save(self, path: Path | str | None = None, *, force: bool = False) -> Path:
        target = Path(path).resolve() if path else self.path
        if target is None:
            raise EditError("No file path")
        if target == self.path and not force and self.disk_changed():
            raise EditError("disk-changed")
        data = self._text.encode("utf-8")
        write_atomic(target, data)
        self.path = target
        self._saved_text = self._text
        self._disk_digest = _digest(data)
        return target

    def reload(self) -> None:
        if not self.path:
            return
        data = self.path.read_bytes()
        self._push(data.decode("utf-8"))
        self._saved_text = self._text
        self._disk_digest = _digest(data)

    # ---- state

    @property
    def text(self) -> str:
        return self._text

    @property
    def dirty(self) -> bool:
        return self._saved_text is None or self._text != self._saved_text

    @property
    def parsed(self) -> ParseResult:
        return self._parse

    @property
    def visual_ok(self) -> bool:
        return self._parse.visual_ok

    @property
    def value(self) -> Any:
        return self._parse.root.to_python() if self._parse.root else None

    def node(self, pointer: str | None) -> Node | None:
        """The node at ``pointer``; None when it does not exist (or ``pointer`` is None: above the root)."""
        if pointer is None:
            return None
        node = self._parse.root
        for token in jp.split(pointer):
            if node is None:
                return None
            node = node.child(token)
        return node

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    # ---- mutation

    def _check(self, expected_revision: int) -> None:
        if expected_revision != self.revision:
            raise StaleRevision(
                tr("edit.staleRevision", expected=expected_revision, actual=self.revision)
            )

    def _push(self, new_text: str) -> None:
        if new_text == self._text:
            return
        self._undo.append(self._text)
        if len(self._undo) > self.MAX_HISTORY:
            del self._undo[0]
        size = sum(len(t) for t in self._undo)
        while len(self._undo) > 1 and size > self.MAX_HISTORY_CHARS:
            size -= len(self._undo.pop(0))
        self._redo.clear()
        self._set(new_text)

    def _set(self, new_text: str) -> None:
        self._text = new_text
        self._parse = parse(new_text)
        self.revision += 1

    def apply(self, edits: list[TextEdit], expected_revision: int) -> int:
        self._check(expected_revision)
        if "\r\n" in self._text and newline_of(self._text) == "\r\n":  # new lines take the file's line end
            edits = [TextEdit(e.start, e.end, _LONE_LF.sub("\r\n", e.text)) for e in edits]
        self._push(apply_edits(self._text, edits))
        return self.revision

    def set_text(self, text: str, expected_revision: int) -> int:
        self._check(expected_revision)
        self._push(text)
        return self.revision

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._text)
        self._set(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._text)
        self._set(self._redo.pop())
        return True

    def indent_of(self, node: Node) -> str:
        return _line_indent(self._text, node.start)


def _null_runs(obj: Node) -> list[TextEdit]:
    """Edits removing every member of ``obj`` whose value is ``null``, one per run of such members (a run
    followed by a member goes up to that member's key; a run at the end takes the comma before it)."""
    members = obj.members or []
    gone = [m.value.kind == "null" for m in members]
    if not any(gone):
        return []
    if all(gone):
        return [TextEdit(obj.start + 1, obj.end - 1, "")]
    edits: list[TextEdit] = []
    i = 0
    while i < len(members):
        if not gone[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(members) and gone[j + 1]:
            j += 1
        if j + 1 < len(members):
            edits.append(TextEdit(members[i].key_start, members[j + 1].key_start, ""))
        else:
            edits.append(TextEdit(members[i - 1].value.end, members[j].value.end, ""))
        i = j + 1
    return edits


def strip_null_members(text: str) -> tuple[str, list[str]]:
    """``text`` without the object members whose value is ``null`` (``"CondicaoContPocInjec": null,``):
    each goes with its line and the comma that joined it. Returns the new text and the removed pointers.
    Some tools write such keys; the engine and the schema expect them absent. Invalid JSON is left alone.
    One parse and one pass, however many there are."""
    parsed = parse(text)
    if not parsed.ok or parsed.root is None:
        return text, []
    removed: list[str] = []
    edits: list[TextEdit] = []
    for node in parsed.root.walk():
        if node.kind != "object":
            continue
        removed += [jp.child(node.pointer, m.key) for m in node.members or [] if m.value.kind == "null"]
        edits += _null_runs(node)
    return (apply_edits(text, edits), removed) if edits else (text, [])
