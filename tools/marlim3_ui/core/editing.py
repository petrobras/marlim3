"""Structural edits on a ``Document`` (cells, blocks, rows).

Rules:

* every write declares the expected revision;
* a block either applies completely or not at all;
* new schema violations on the edited path block the write, pre-existing
  ones are never "fixed" automatically;
* nothing is coerced to silence the schema.
"""

from __future__ import annotations

import math

from typing import Any

from . import jsonpointer as jp
from .i18n import tr
from .jsondoc import Document, EditError, Node, TextEdit, dumps, indent_unit, insert_item, insert_member, insert_members
from .jsondoc import _separator, pretty, reindent, remove_item, remove_member, replace_value
from .presentation import CellError, parse_cell
from .schema import SchemaIndex
from .model import as_dict


class EditRejected(EditError):
    pass


class Editor:
    def __init__(self, doc: Document, schema: SchemaIndex | None):
        self.doc = doc
        self.schema = schema
        # Template kept after removing the last row of a list, per pointer.
        self._row_templates: dict[str, str] = {}

    # ---- helpers

    def _require_visual(self) -> None:
        if not self.doc.visual_ok:
            raise EditRejected(tr("edit.visualSuspended"))

    def _check_schema(self, pointer: str, old: Any, new: Any) -> None:
        if not self.schema:
            return
        before = set(self.schema.validate_at(pointer, old)) if old is not ... else set()
        after = self.schema.validate_at(pointer, new)
        fresh = [m for m in after if m not in before]
        if fresh:
            raise EditRejected(tr("edit.schemaViolation", message=fresh[0]))

    def _edit_for(self, pointer: str, value: Any) -> TextEdit:
        node = self.doc.node(pointer)
        if node is not None:
            self._check_schema(pointer, node.to_python(), value)
            return replace_value(self.doc.text, node, value)
        parent_ptr = jp.parent(pointer)
        parent = self.doc.node(parent_ptr) if parent_ptr is not None else None
        if parent is None or parent.kind != "object":
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(pointer)))
        self._check_schema(pointer, ..., value)
        return insert_member(self.doc.text, parent, jp.leaf(pointer), dumps(value))

    # ---- values

    def parse_text(self, pointer: str, text: str) -> Any:
        node = self.doc.node(pointer)
        previous = node.to_python() if node is not None else ...
        sub = self.schema.subschema(pointer) if self.schema else None
        return parse_cell(text, previous, sub)

    def set_value(self, pointer: str, value: Any, expected_revision: int) -> int:
        self.doc._check(expected_revision)
        self._require_visual()
        return self.doc.apply([self._edit_for(pointer, value)], expected_revision)

    def set_values(self, changes: list[tuple[str, Any]], expected_revision: int) -> int:
        """Write several values at once (one undo step): existing nodes are replaced, missing keys are
        added to their object, laid out like the rest of the file. All valid, or nothing written."""
        self.doc._check(expected_revision)
        self._require_visual()
        edits: list[TextEdit] = []
        missing: dict[str, list[tuple[str, str]]] = {}
        for pointer, value in changes:
            node = self.doc.node(pointer)
            parent_ptr = jp.parent(pointer)
            parent = self.doc.node(parent_ptr) if parent_ptr is not None else None
            if node is not None:
                self._check_schema(pointer, node.to_python(), value)
                text = self._value_text(parent, value) if parent is not None else dumps(value)
                edits.append(TextEdit(node.start, node.end, text))
                continue
            if parent is None or parent.kind != "object" or parent_ptr is None:
                raise EditRejected(tr("edit.missingNode", pointer=jp.display(pointer)))
            self._check_schema(pointer, ..., value)
            missing.setdefault(parent_ptr, []).append((jp.leaf(pointer), self._value_text(parent, value)))
        for parent_ptr, entries in missing.items():
            parent_node = self.doc.node(parent_ptr)
            if parent_node is None:  # checked above
                raise EditRejected(tr("edit.missingNode", pointer=jp.display(parent_ptr)))
            edits.append(insert_members(self.doc.text, parent_node, entries))
        if not edits:
            return self.doc.revision
        return self.doc.apply(edits, expected_revision)

    def set_text(self, pointer: str, text: str, expected_revision: int) -> int:
        self.doc._check(expected_revision)
        self._require_visual()
        try:
            value = self.parse_text(pointer, text)
        except CellError as e:
            raise EditRejected(str(e)) from None
        return self.set_value(pointer, value, expected_revision)

    def set_texts(self, cells: list[tuple[str, str]], expected_revision: int) -> int:
        """Apply a block of cell texts atomically (all valid, or nothing written)."""
        self.doc._check(expected_revision)
        self._require_visual()
        edits: list[TextEdit] = []
        missing: dict[str, dict[str, str]] = {}  # parent pointer -> {key: value text}, inserted together
        for pointer, text in cells:
            try:
                value = self.parse_text(pointer, text)
            except CellError as e:
                raise EditRejected(f"{jp.display(pointer)}: {e}") from None
            node = self.doc.node(pointer)
            if node is not None and node.to_python() == value and type(node.to_python()) is type(value):
                continue
            if node is None:
                parent_ptr = jp.parent(pointer)
                parent = self.doc.node(parent_ptr) if parent_ptr is not None else None
                if parent is None or parent.kind != "object":
                    raise EditRejected(tr("edit.missingNode", pointer=jp.display(pointer)))
                self._check_schema(pointer, ..., value)
                missing.setdefault(parent_ptr or "", {})[jp.leaf(pointer)] = dumps(value)  # never None here
                continue
            edits.append(self._edit_for(pointer, value))
        for parent_ptr, entries in missing.items():
            parent_node = self.doc.node(parent_ptr)
            if parent_node is None:  # checked above, before any edit
                raise EditRejected(tr("edit.missingNode", pointer=jp.display(parent_ptr)))
            edits.append(insert_members(self.doc.text, parent_node, list(entries.items())))
        if not edits:
            return self.doc.revision
        return self.doc.apply(edits, expected_revision)

    # ---- rows

    def can_add_row(self, array_pointer: str) -> bool:
        node = self.doc.node(array_pointer)
        if node is None or node.kind != "array":
            return False
        # An empty list can still get a first row built from the schema (as add_row does).
        return bool(node.items or array_pointer in self._row_templates
                    or self._schema_item(array_pointer, node) is not None)

    def add_row(self, array_pointer: str, expected_revision: int) -> int:
        """Append a copy of the first item (or of the last removed one); an item with a numeric ``id`` gets a
        new one (one more than the largest), never a copy: the engine and the references would see the first."""
        self.doc._check(expected_revision)
        self._require_visual()
        arr = self.doc.node(array_pointer)
        if arr is None or arr.kind != "array":
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(array_pointer)))
        if arr.items:
            first = arr.items[0]
            source = self.doc.text[first.start:first.end]
            last = arr.items[-1]
            source = reindent(source, self.doc.indent_of(first), self.doc.indent_of(last))
        elif array_pointer in self._row_templates:
            source = self._row_templates[array_pointer]
        else:
            item = self._schema_item(array_pointer, arr)
            if item is None:
                raise EditRejected(tr("table.noFirstItem"))
            source = item
        source = _with_new_id(source, arr.items or [])
        return self.doc.apply([insert_item(self.doc.text, arr, source)], expected_revision)

    def remove_row(self, array_pointer: str, index: int, expected_revision: int) -> int:
        self.doc._check(expected_revision)
        self._require_visual()
        arr = self.doc.node(array_pointer)
        items = (arr.items or []) if arr is not None else []
        if arr is None or arr.kind != "array" or not 0 <= index < len(items):
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(jp.child(array_pointer, index))))
        if len(items) == 1:
            item = items[0]
            self._row_templates[array_pointer] = self.doc.text[item.start:item.end]
        return self.doc.apply([remove_item(self.doc.text, arr, index)], expected_revision)

    def _schema_item(self, array_pointer: str, arr: Node) -> str | None:
        """A first item initialised from the schema, when the schema allows it."""
        from .schema_defaults import NoInitialValue, new_item

        sub = self.schema.subschema(array_pointer) if self.schema else None
        try:
            value = new_item(sub)
        except NoInitialValue:
            return None
        if self.schema and self.schema.validate_at(jp.child(array_pointer, 0), value):
            return None
        base = self.doc.indent_of(arr) + indent_unit(self.doc.text)
        return pretty(value, indent_unit(self.doc.text), base)

    # ---- structure

    def _value_text(self, container: Node, value: Any) -> str:
        unit = indent_unit(self.doc.text)
        return pretty(value, unit, self.doc.indent_of(container) + unit)

    def insert(self, parent_pointer: str, key: str | None, value: Any, expected_revision: int) -> int:
        """Insert ``key`` into an object, or append to a list when ``key`` is None.

        An existing key is replaced in place (callers confirm overwrites first).
        """
        self.doc._check(expected_revision)
        self._require_visual()
        parent = self.doc.node(parent_pointer)
        if parent is None:
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(parent_pointer)))
        if parent.kind == "array" and key is None:
            target = jp.child(parent_pointer, len(parent.items or []))
            self._check_schema(target, ..., value)
            edit = insert_item(self.doc.text, parent, self._value_text(parent, value))
        elif parent.kind == "object" and key is not None:
            target = jp.child(parent_pointer, key)
            existing = self.doc.node(target)
            if existing is not None:
                self._check_schema(target, existing.to_python(), value)
                edit = TextEdit(existing.start, existing.end, self._value_text(parent, value))
            else:
                self._check_schema(target, ..., value)
                edit = insert_member(self.doc.text, parent, key, self._value_text(parent, value))
        else:
            raise EditRejected(tr("edit.pasteTarget"))
        return self.doc.apply([edit], expected_revision)

    def append_items(self, array_pointer: str, values: list[Any], expected_revision: int) -> int:
        """Append ``values`` to a list in one step, leaving its other items' text as it is."""
        self.doc._check(expected_revision)
        self._require_visual()
        arr = self.doc.node(array_pointer)
        if arr is None or arr.kind != "array":
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(array_pointer)))
        count = len(arr.items or [])
        for n, value in enumerate(values):
            self._check_schema(jp.child(array_pointer, count + n), ..., value)
        sources = [self._value_text(arr, v) for v in values]
        if not sources:
            return self.doc.revision
        first = insert_item(self.doc.text, arr, sources[0])
        sep = _separator(self.doc.text, arr, arr.items[0].start) if arr.items else \
            "\n" + self.doc.indent_of(arr) + indent_unit(self.doc.text)
        tail = "".join("," + sep + src for src in sources[1:])
        return self.doc.apply([TextEdit(first.start, first.end, first.text + tail)], expected_revision)

    def remove_items(self, array_pointer: str, indexes: list[int], expected_revision: int) -> int:
        """Remove the items at ``indexes`` in one step, leaving the others' text as it is."""
        self.doc._check(expected_revision)
        self._require_visual()
        arr = self.doc.node(array_pointer)
        items = (arr.items or []) if arr is not None and arr.kind == "array" else None
        if arr is None or items is None or any(not 0 <= i < len(items) for i in indexes):
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(array_pointer)))
        gone = set(indexes)
        if not gone:
            return self.doc.revision
        if len(gone) == len(items):
            return self.doc.apply([TextEdit(arr.start + 1, arr.end - 1, "")], expected_revision)
        edits, i = [], 0
        while i < len(items):
            if i not in gone:
                i += 1
                continue
            j = i
            while j + 1 < len(items) and j + 1 in gone:
                j += 1
            edits.append(TextEdit(items[i].start, items[j + 1].start, "") if j + 1 < len(items)
                         else TextEdit(items[i - 1].end, items[j].end, ""))
            i = j + 1
        return self.doc.apply(edits, expected_revision)

    def replace(self, pointer: str, value: Any, expected_revision: int) -> int:
        self.doc._check(expected_revision)
        self._require_visual()
        node = self.doc.node(pointer)
        if node is None:
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(pointer)))
        self._check_schema(pointer, node.to_python(), value)
        parent = self.doc.node(jp.parent(pointer) or "") if pointer else None
        text = self._value_text(parent, value) if parent is not None else dumps(value)
        return self.doc.apply([TextEdit(node.start, node.end, text)], expected_revision)

    def remove(self, pointer: str, expected_revision: int) -> int:
        self.doc._check(expected_revision)
        self._require_visual()
        if not pointer:
            raise EditRejected(tr("edit.rootRemove"))
        parent_ptr = jp.parent(pointer) or ""  # pointer is below the root here
        parent = self.doc.node(parent_ptr)
        token = jp.leaf(pointer)
        if parent is not None and parent.kind == "array":
            idx = jp.array_index(token)
            return self.remove_row(parent_ptr, idx if idx is not None else -1, expected_revision)
        if parent is None or parent.kind != "object":
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(pointer)))
        indexes = [i for i, m in enumerate(parent.members or []) if m.key == token]
        if len(indexes) != 1:
            raise EditRejected(tr("edit.missingNode", pointer=jp.display(pointer)))
        return self.doc.apply([remove_member(self.doc.text, parent, indexes[0])], expected_revision)

    def can_toggle(self, pointer: str) -> bool:
        node = self.doc.node(pointer)
        flag = node.child("ativo") if node is not None and node.kind == "object" else None
        return flag is not None and flag.kind == "boolean"

    def toggle_active(self, pointer: str, expected_revision: int) -> int:
        """Invert only ``ativo`` of an object that has it as a boolean."""
        if not self.can_toggle(pointer):
            raise EditRejected(tr("edit.noActive"))
        flag = self.doc.node(jp.child(pointer, "ativo"))
        if flag is None:  # can_toggle found it
            raise EditRejected(tr("edit.noActive"))
        return self.set_value(jp.child(pointer, "ativo"), not flag.value, expected_revision)

    def sort_by_schema(self, expected_revision: int) -> int:
        """Explicit action: reorder object members by the schema order (unknown keys keep theirs, after)."""
        self.doc._check(expected_revision)
        self._require_visual()
        if not self.schema:
            raise EditRejected(tr("edit.noSchema"))
        root = self.doc.parsed.root
        if root is None:  # _require_visual let it through: never
            raise EditRejected(tr("edit.visualSuspended"))
        text = self.doc.text
        new = text[: root.start] + self._sorted(text, root, self.schema.schema) + text[root.end:]
        if new == text:
            return self.doc.revision
        return self.doc.apply([TextEdit(0, len(text), new)], expected_revision)

    def _sorted(self, text: str, node: Node, sub: Any) -> str:
        sub = sub if isinstance(sub, dict) else {}
        if node.kind == "array":
            items_schema = sub.get("items")
            out, pos = [], node.start
            for i, item in enumerate(node.items or []):
                s = items_schema[i] if isinstance(items_schema, list) and i < len(items_schema) else items_schema
                out.append(text[pos:item.start])
                out.append(self._sorted(text, item, s))
                pos = item.end
            out.append(text[pos:node.end])
            return "".join(out)
        if node.kind != "object" or not node.members:
            return text[node.start:node.end]
        props = as_dict(sub.get("properties"))
        order = {k: i for i, k in enumerate(props)}
        members = node.members
        chunks = [text[m.key_start:m.value.start] + self._sorted(text, m.value, props.get(m.key)) for m in members]
        seps = [text[members[i].value.end:members[i + 1].key_start] for i in range(len(members) - 1)]
        ranked = sorted(range(len(members)), key=lambda i: (members[i].key not in order,
                                                            order.get(members[i].key, 0), i))
        out = [text[node.start:members[0].key_start]]
        for pos, i in enumerate(ranked):
            out.append(chunks[i])
            if pos < len(seps):
                out.append(seps[pos])
        out.append(text[members[-1].value.end:node.end])
        return "".join(out)


# ---------------------------------------------------------------- copy / paste between documents


class TreeClipboard:
    """Remembers the key name of the last tree copy while the clipboard still holds that text."""

    def __init__(self) -> None:
        self.text: str | None = None
        self.key: str | None = None

    @staticmethod
    def _norm(text: str) -> str:
        return text.replace("\r\n", "\n").strip()

    def remember(self, text: str, key: str | None) -> None:
        self.text, self.key = text, key

    def key_for(self, clipboard_text: str) -> str | None:
        if self.text is not None and self._norm(clipboard_text) == self._norm(self.text):
            return self.key
        return None


def copy_payload(doc: Document, pointer: str) -> tuple[str, str | None]:
    """JSON text of the item and its key name (only for object properties, never list indices)."""
    node = doc.node(pointer)
    if node is None:
        raise EditRejected(tr("edit.missingNode", pointer=jp.display(pointer)))
    import json as _json

    text = _json.dumps(node.to_python(), ensure_ascii=False, indent=2, allow_nan=False)
    parent = doc.node(jp.parent(pointer)) if pointer else None
    key = jp.last(pointer) if parent is not None and parent.kind == "object" else None
    return text, key


def plan_paste(doc: Document, target: str, key: str | None) -> tuple[str, str, str | None]:
    """How a paste on ``target`` applies: (action, container/pointer, key).

    action: ``replace-same`` (property with the copied name: confirm),
    ``insert`` (object: confirm when the key exists), ``append`` (list),
    ``ask-key`` (root without a preserved name), ``replace`` (other value: confirm).
    """
    node = doc.node(target)
    if node is None:
        raise EditRejected(tr("edit.missingNode", pointer=jp.display(target)))
    if target and key is not None and jp.last(target) == key:
        parent = doc.node(jp.parent(target))
        if parent is not None and parent.kind == "object":
            return "replace-same", target, key
    if node.kind == "array":
        return "append", target, None
    if node.kind == "object":
        if key is not None:
            return "insert", target, key
        return "ask-key", target, None
    return "replace", target, None


def _with_new_id(source: str, items: list[Node]) -> str:
    """``source`` (an item's text) with its numeric ``id`` replaced by one no item in ``items`` has."""
    node = Document(source).node("/id") if source.lstrip().startswith("{") else None
    if node is None or node.kind != "number":
        return source
    ids = []
    for it in items:
        member = it.child("id") if it.kind == "object" else None
        value = member.to_python() if member is not None else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            ids.append(int(value))
    if not ids:
        return source
    return source[:node.start] + str(max(ids) + 1) + source[node.end:]
