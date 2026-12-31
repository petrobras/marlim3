"""Marlim3 DAT outputs: identity, decoding, parsing, profile index, CSV.

Parsing never raises for data problems: a dataset carries ``partial``,
``incomplete_rows`` and ``error`` instead, so partial results are shown as
partial and never as a successful complete set.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator

from typing import TYPE_CHECKING, Any

import csv
import math
import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

if TYPE_CHECKING:  # numpy is imported where profiles are read: start-up never pays for it
    import numpy as np
    from numpy.typing import NDArray

NAME_RE = re.compile(r"^(?:Tramo(\d+)-R-(\d+)-)?(?:(TEND|PERFIS)([PG])|(resumoPermanente)|"
                     r"(tabelaGenericaAP|relacaoAP))(?:-(.*))?\.dat$",
                     re.IGNORECASE)
NUMBER_RE = re.compile(r"^[-+]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eEdD][-+]?\d+)?$")
METRIC_RE = re.compile(
    r"^(.*?)\s*=\s*([-+]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eEdD][-+]?\d+)?)(?:\s+(.*?))?\s*;?\s*$")
INPUT_RE = re.compile(r"#\s*(?:arquivo|file)\s*=\s*", re.IGNORECASE)
UNIT_RE = re.compile(r"\(((?:[^()]|\([^()]*\))*)\)")  # one nesting level: "(Sm3/(d))"


@dataclass(frozen=True)
class Identity:
    kind: str  # trend | profile | summary | parametric
    line: str  # production | service | unknown
    suffix: str
    branch: tuple[int, int] | None = None  # of a network: the internal network and the branch in it (both from 0)


@dataclass
class Column:
    name: str
    unit: str
    location: str  # "F" boundary, "C" cell centre, "" unknown

    @property
    def label(self) -> str:
        return self.name


@dataclass
class Metric:
    label: str
    value: float
    unit: str


@dataclass
class Metadata:
    length: float | None = None
    label: str | None = None
    cell_index: float | None = None
    input_path: str | None = None
    version: str | None = None
    time: float | None = None
    fields: dict[str, object] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)


@dataclass
class Dataset:
    file: str
    label: str
    kind: str
    line: str
    columns: list[Column] = field(default_factory=list)
    rows: list[list[float]] = field(default_factory=list)
    metadata: Metadata = field(default_factory=Metadata)
    partial: bool = False
    incomplete_rows: int = 0
    metrics: list[Metric] = field(default_factory=list)
    profile_times: list[float] = field(default_factory=list)
    error: str | None = None
    encoding: str = "utf-8"
    bad_cells: int = 0  # nan/inf written by the engine: the row is kept, the cell is NaN

    def column_index(self, predicate: Callable[[str], bool]) -> int:
        return next((i for i, c in enumerate(self.columns) if predicate(c.name)), -1)


@dataclass
class Instant:
    time: float
    start: int  # character offsets in the decoded text
    end: int
    rows: int


@dataclass
class ProfileIndex:
    file: str
    line: str
    columns: list[Column]
    instants: list[Instant]
    metadata: Metadata
    time_column: int
    partial: bool
    incomplete_rows: int
    encoding: str
    error: str | None = None


@dataclass
class ProfileValues:
    """Every instant of a PERFIS file in numbers (``read_profile_values``)."""

    index: ProfileIndex
    values: list[NDArray[np.float64]]  # per instant: its rows (rows x columns), as ``load_instant`` reads them
    bad: list[int]  # per instant: the engine's nan and inf cells (NaN in ``values``)
    ranges: dict[str, tuple[float, float]]  # as ``profile_ranges``: each column's finite span over the file
    at: dict[float, int] = field(default_factory=dict)  # each time's first instant

    def __post_init__(self) -> None:
        for k, inst in enumerate(self.index.instants):
            self.at.setdefault(inst.time, k)

    @property
    def nbytes(self) -> int:
        """The memory its numbers take (the instants of a file read at once share one array)."""
        arrays: dict[int, int] = {}
        for v in self.values:
            whole = v if v.base is None else v.base
            arrays[id(whole)] = whole.nbytes
        return sum(arrays.values())


# ---------------------------------------------------------------- identity and helpers


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(text)) if not unicodedata.combining(c)).lower().strip()


def classify(file_name: str | Path) -> Identity | None:
    m = NAME_RE.match(Path(str(file_name).replace("\\", "/")).name)
    if not m:
        return None
    branch = (int(m.group(2)), int(m.group(1))) if m.group(1) else None
    suffix = m.group(7) or ""
    if m.group(5):
        return Identity("summary", "unknown", suffix, branch)
    if m.group(6):  # a parametric analysis's table (VFP) or cases (standard): ``core.parametric``
        return Identity("parametric", "unknown", suffix, branch)
    return Identity("trend" if m.group(3).upper() == "TEND" else "profile",
                    "production" if m.group(4).upper() == "P" else "service", suffix, branch)


def natural_key(text: str) -> tuple[Any, ...]:
    """Case/accent-insensitive key where digit runs compare by numeric value."""
    parts = re.split(r"(\d+)", str(text))
    return tuple((0, int(p), p) if i % 2 else (1, fold(p), p) for i, p in enumerate(parts))


def decode(data: bytes) -> tuple[str, str]:
    """Strict UTF-8 first; old engines write ANSI, so fall back explicitly to Windows-1252."""
    try:
        text, enc = data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        text, enc = _decode_lines(data)
    return (text[1:] if text.startswith("\ufeff") else text), enc


def _decode_lines(data: bytes) -> tuple[str, str]:
    """Line by line: a Windows path written in ANSI (``# arquivo = C:\\Usuários…``) leaves the UTF-8 column
    names readable. "mixed" when both kinds of line were found."""
    parts, utf8, ansi = [], False, False
    for line in data.split(b"\n"):
        try:
            parts.append(line.decode("utf-8"))
            utf8 = utf8 or not line.isascii()
        except UnicodeDecodeError:
            parts.append(line.decode("cp1252", errors="replace"))
            ansi = True
    return "\n".join(parts), "mixed" if utf8 and ansi else "windows-1252"


def to_number(value: str) -> float | None:
    v = value.strip()
    if not NUMBER_RE.match(v):
        return None
    try:
        n = float(v.replace(",", ".").replace("d", "e").replace("D", "e"))
    except ValueError:
        return None
    return n if n == n and n not in (float("inf"), float("-inf")) else None


_NOT_FINITE = re.compile(r"^[-+]?(?:nan|inf|infinity)(?:\(\w*\))?$", re.IGNORECASE)


def cell_number(value: str) -> float | None:
    """A table cell: a number, NaN for the engine's nan/inf (row kept), None when unreadable."""
    n = to_number(value)
    if n is None and _NOT_FINITE.match(value.strip()):
        return math.nan
    return n


def _row(values: list[str]) -> tuple[list[float] | None, int]:
    row: list[float] = []
    for v in values:
        n = cell_number(v)
        if n is None:
            return None, 0
        row.append(n)
    return row, sum(1 for v in row if v != v)


def split_fields(line: str) -> list[str]:
    values = [v.strip() for v in line.split(";")]
    if len(values) > 1 and values[-1] == "":
        values.pop()
    return values


def make_column(raw: str) -> Column:
    name = raw.strip()
    units = UNIT_RE.findall(name)
    loc = ""
    m = re.search(r"\s([FC])\s*$", name)
    if m:
        loc = m.group(1)
    return Column(name, units[-1].strip() if units else "", loc)


def is_time_column(name: str) -> bool:
    return bool(re.match(r"^(?:tempo|time)\s*\(", fold(name)))


def is_length_column(name: str) -> bool:
    return bool(re.match(r"^(?:comprimento|length)\s*\(m\)", fold(name)))


def variable_name(column: Column) -> str:
    """Column name without unit and location marker (``Pressao``)."""
    text = re.sub(r"\s+[FC]\s*$", "", column.name)
    return UNIT_RE.sub("", text).strip()


PRESSURE_NAMES, TEMPERATURE_NAMES = ("pressao", "pressure"), ("temperatura", "temperature")


def pt_columns(columns: list[Column]) -> tuple[int, int] | None:
    """The pressure and temperature columns of a profile at the same place (cell centres first), as
    ``(temperature, pressure)`` indexes; None when the file has no such pair."""
    def find(names: tuple[str, ...], loc: str) -> int:
        return next((i for i, c in enumerate(columns)
                     if fold(variable_name(c)) in names and c.location == loc), -1)

    for loc in ("C", "F", ""):
        ti, pi = find(TEMPERATURE_NAMES, loc), find(PRESSURE_NAMES, loc)
        if ti >= 0 and pi >= 0:
            return ti, pi
    return None


def _set_field(md: Metadata, key: str, value: str) -> None:
    n = to_number(value)
    md.fields[key] = value if n is None else n
    k = fold(key)
    if re.match(r"^(?:comprimento|length|measured length|posicao|position)\b", k) and "anm" not in k:
        if n is not None:
            md.length = n
    elif re.match(r"^(?:indice da celula|cell index|celula|cell)\b", k):
        if n is not None:
            md.cell_index = n
    elif re.match(r"^(?:rotulo|label)\b", k):
        md.label = value
    elif re.match(r"^(?:tempo|time)\b", k):
        if n is not None:
            md.time = n
    elif re.match(r"^(?:versao|version)$", k):
        md.version = value


def _metadata_field(md: Metadata, text: str) -> None:
    f = text.strip()
    if not f:
        return
    m = re.match(r"^(?:Vers[aã]o|Version)\s+([^=:]+)$", f, re.IGNORECASE)
    if m:
        md.version = m.group(1).strip()
        md.fields[f[: len(f) - len(m.group(1))].strip()] = md.version
        return
    sep = f.find("=")
    if sep < 0 and not re.match(r"^[A-Za-z]:[\\/]", f):  # legacy "Posicao (m) : 100"
        sep = f.find(":")
    if sep <= 0:
        md.fields[f] = f
        return
    _set_field(md, f[:sep].strip(), f[sep + 1:].strip())


def _metadata_line(md: Metadata, line: str) -> None:
    rest = line
    m = INPUT_RE.search(rest)
    if m:  # the input path is the final field and may itself contain '#'
        md.input_path = rest[m.end():].strip()
        md.fields["arquivo" if "arquivo" in m.group(0).lower() else "file"] = md.input_path
        rest = rest[: m.start()]
    for part in rest.split("#"):
        _metadata_field(md, part)


def _lines(text: str, start: int = 0) -> Iterator[tuple[str, int, int]]:
    pos, n = start, len(text)
    while pos < n:
        nl = text.find("\n", pos)
        nxt = n if nl < 0 else nl + 1
        end = n if nl < 0 else nl
        if end > pos and text[end - 1] == "\r":
            end -= 1
        yield text[pos:end], pos, nxt
        pos = nxt


def _pre_header_kind(line: str) -> str:
    values = split_fields(line)
    if all(to_number(v) is not None for v in values):
        return "row"
    if ";" in line and all(v and to_number(v) is None for v in values):
        return "header"
    if ";" not in line and re.search(r"[=:]", line):
        return "assignment"
    return "unknown"


def _metric(line: str) -> Metric | None:
    m = METRIC_RE.match(line)
    if not m or not m.group(1).strip():
        return None
    value = to_number(m.group(2))
    if value is None:
        return None
    return Metric(m.group(1).strip(), value, re.sub(r";\s*$", "", m.group(3) or "").strip())


# ---------------------------------------------------------------- parsing


def parse(text: str, file: str = "", kind: str | None = None, line: str | None = None,
          encoding: str = "utf-8") -> Dataset:
    ident = classify(file) if file else None
    ds = Dataset(file, Path(file).name if file else "", kind or (ident.kind if ident else "trend"),
                 line or (ident.line if ident else "unknown"), encoding=encoding)
    if kind is None and ident is None:
        ds.partial = True
        ds.error = f"Unrecognized DAT file name: {Path(file).name}"
        return ds
    src = text[1:] if text.startswith("\ufeff") else text
    md = ds.metadata
    truncated = bool(src) and not src.endswith(("\n", "\r"))
    for line_no, (raw, _s, nxt) in enumerate(_lines(src), 1):
        stripped = raw.strip()
        if truncated and nxt >= len(src) and stripped and not stripped.startswith("#") and ds.columns:
            ds.incomplete_rows += 1  # an unterminated final line may be cut mid-number
            continue
        if not stripped:
            continue
        if stripped.startswith("#"):
            md.lines.append(raw)
            _metadata_line(md, stripped)
            continue
        if ds.kind == "summary" and stripped.find("=") > 0:
            metric = _metric(stripped)
            if metric:
                ds.metrics.append(metric)
                continue
        if not ds.columns:
            k = _pre_header_kind(stripped)
            if k == "header":
                ds.columns = [make_column(c) for c in split_fields(raw)]
            elif k == "assignment":
                md.lines.append(raw)
                _metadata_field(md, stripped)
            elif k == "row":
                ds.incomplete_rows += 1
            else:
                ds.error = f"Unknown DAT format at line {line_no}"
                break
            continue
        values = split_fields(stripped)
        if len(values) != len(ds.columns):
            ds.incomplete_rows += 1
            continue
        row, bad = _row(values)
        if row is None:
            ds.incomplete_rows += 1
            continue
        ds.bad_cells += bad
        ds.rows.append(row)
    has_table = bool(ds.columns)
    if ds.error or ds.incomplete_rows or (not has_table and not ds.metrics) or (has_table and not ds.rows):
        ds.partial = True
    if src and not src.endswith(("\n", "\r")):
        ds.partial = True  # truncated final line
    if md.label:
        ds.label = md.label
    if ds.kind == "profile":
        t = ds.column_index(is_time_column)
        if t >= 0 and ds.rows:
            for r in ds.rows:
                if not ds.profile_times or ds.profile_times[-1] != r[t]:
                    ds.profile_times.append(r[t])
            md.time = ds.profile_times[0]
        elif md.time is not None:
            ds.profile_times = [md.time]
    return ds


def read(path: str | Path) -> Dataset:
    path = Path(path)
    try:
        text, enc = decode(path.read_bytes())
    except OSError as e:
        ident = classify(path)
        return Dataset(str(path), path.name, ident.kind if ident else "trend", ident.line if ident else "unknown",
                       partial=True, error=str(e))
    return parse(text, str(path), encoding=enc)


_FRACTION = re.compile(r"^(.*-\d+)\.\d+$")


def split_trend_partner(path: str | Path) -> Path | None:
    """For a header-only ``TENDP-864.dat``, the data-only ``TENDP-864.175.dat`` beside it.

    The engine (``SisProd.cpp``) names a trend point's header file after the rounded length and appends
    the data to a file named after the exact length; until that is fixed, the two are read as one."""
    path = Path(path)
    try:
        siblings = sorted(path.parent.glob(glob_escape(path.stem) + ".*" + path.suffix))
    except OSError:
        return None
    for s in siblings:
        m = _FRACTION.match(s.stem)
        if m and m.group(1) == path.stem and s != path:
            return s
    return None


def is_split_data(path: str | Path) -> bool:
    """A data-only ``TENDP-864.175.dat`` whose header went to ``TENDP-864.dat``."""
    path = Path(path)
    m = _FRACTION.match(path.stem)
    return bool(m) and (path.parent / (m.group(1) + path.suffix)).exists()  # type: ignore[union-attr]


def glob_escape(text: str) -> str:
    return re.sub(r"([*?\[])", r"[\1]", text)


def read_trend(path: str | Path) -> Dataset:
    """``read``, with the data of a split trend point (see ``split_trend_partner``) joined to its header."""
    ds = read(path)
    if not ds.columns or ds.rows:
        return ds
    partner = split_trend_partner(path)
    if partner is None:
        return ds
    try:
        header, enc = decode(Path(path).read_bytes())
        data, _enc = decode(partner.read_bytes())
    except OSError:
        return ds
    if header and not header.endswith(("\n", "\r")):
        header += "\n"
    joined = parse(header + data, str(path), encoding=enc)
    return joined if joined.rows else ds


def read_header(path: str | Path, limit: int = 64 * 1024) -> Dataset:
    """Metadata, columns and at most the first data row (cheap listing of trend positions).

    Reads a few kB first and more (up to ``limit``) only when no data row came in them.
    """
    path = Path(path)
    data = b""
    try:
        with open(path, "rb") as fh:
            for size in (8 * 1024, limit):
                more = fh.read(max(0, size - len(data)))
                data += more
                head, enc, done = _decode_head(data)
                if done or not more:
                    break
    except OSError as e:
        return Dataset(str(path), path.name, "trend", "unknown", partial=True, error=str(e))
    return parse(head, str(path), encoding=enc)


def _decode_head(data: bytes) -> tuple[str, str, bool]:
    """The complete lines of ``data`` up to the first data row after the column header, and whether that
    row was found (parsing the rest is wasted on a listing)."""
    cut = data.rfind(b"\n")  # cut the bytes first: the chunk may end inside a multi-byte character
    text, enc = decode(data[: cut + 1] if cut >= 0 else data)
    header = False
    for raw, _s, nxt in _lines(text):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if header:
            return text[:nxt], enc, True
        header = ";" in stripped and _pre_header_kind(stripped) == "header"
    return text, enc, False


# ---------------------------------------------------------------- profile index


def _profile_head(src: str, file: str, encoding: str) -> tuple[ProfileIndex, int]:
    """The metadata and columns of a PERFIS text (no instants yet), and where its rows start (-1: no header)."""
    md = Metadata()
    columns: list[Column] = []
    header_end = -1
    rows_before = 0
    error = None
    for line_no, (raw, _s, nxt) in enumerate(_lines(src), 1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            md.lines.append(raw)
            _metadata_line(md, stripped)
            continue
        k = _pre_header_kind(stripped)
        if k == "header":
            columns = [make_column(c) for c in split_fields(raw)]
            header_end = nxt
            break
        if k == "assignment":
            md.lines.append(raw)
            _metadata_field(md, stripped)
        elif k == "row":
            rows_before += 1
        else:
            error = f"Unknown DAT format at line {line_no}"
            break
    ident = classify(file) if file else None
    index = ProfileIndex(file, ident.line if ident else "unknown", columns, [], md, -1, False, rows_before,
                         encoding, error)
    if header_end < 0:
        index.partial = True
    else:
        index.time_column = next((i for i, c in enumerate(columns) if is_time_column(c.name)), -1)
    return index, header_end


def index_profile(text: str, file: str = "", encoding: str = "utf-8") -> ProfileIndex:
    """Index every instant of a PERFIS text without building rows.

    Consecutive rows sharing one time value form an instant.
    """
    src = text[1:] if text.startswith("\ufeff") else text
    index, header_end = _profile_head(src, file, encoding)
    if header_end < 0:
        return index
    width, t, md = len(index.columns), index.time_column, index.metadata
    current: Instant | None = None
    truncated = bool(src) and not src.endswith(("\n", "\r"))
    for raw, start, nxt in _lines(src, header_end):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if truncated and nxt >= len(src):
            index.incomplete_rows += 1  # an unterminated final line may be cut mid-number
            continue
        values = split_fields(stripped)
        time = to_number(values[t]) if 0 <= t < len(values) else md.time
        if len(values) != width or time is None:
            index.incomplete_rows += 1
            continue
        if current is not None and current.time == time:
            current.end, current.rows = nxt, current.rows + 1
        else:
            current = Instant(time, start, nxt, 1)
            index.instants.append(current)
    if index.incomplete_rows or not index.instants or (src and not src.endswith(("\n", "\r"))):
        index.partial = True
    return index


def index_profile_file(path: str | Path) -> ProfileIndex:
    path = Path(path)
    try:
        text, enc = decode(path.read_bytes())
    except OSError as e:
        return ProfileIndex(str(path), "unknown", [], [], Metadata(), -1, True, 0, "utf-8", str(e))
    return index_profile(text, str(path), enc)


def _instant_rows(text: str, inst: Instant, width: int) -> tuple[list[list[float]], int]:
    """The readable rows of one indexed instant, and their nan or inf cells."""
    rows: list[list[float]] = []
    bad_cells = 0
    for raw, _s, _n in _lines(text[: inst.end], inst.start):
        values = split_fields(raw.strip())
        row, bad = _row(values) if len(values) == width else (None, 0)
        if row is not None:
            bad_cells += bad
            rows.append(row)
    return rows, bad_cells


def load_instant(path: str | Path, time: float) -> Dataset:
    """Rows of exactly one instant of a PERFIS file (the header is re-read)."""
    path = Path(path)
    try:
        text, enc = decode(path.read_bytes())
    except OSError as e:
        return Dataset(str(path), path.name, "profile", "unknown", partial=True, error=str(e))
    idx = index_profile(text, str(path), enc)
    ds = Dataset(str(path), idx.metadata.label or path.name, "profile", idx.line, list(idx.columns),
                 metadata=idx.metadata, partial=idx.partial, incomplete_rows=idx.incomplete_rows,
                 profile_times=[i.time for i in idx.instants], error=idx.error, encoding=enc)
    inst = next((i for i in idx.instants if i.time == time), None)
    if inst is None:
        ds.partial = True
        ds.error = ds.error or f"Instant {time} not found"
        return ds
    ds.rows, ds.bad_cells = _instant_rows(text, inst, len(ds.columns))
    ds.metadata.time = time
    return ds


_PLAIN = b"0123456789.eE+-; \t\r\n"  # all that rows of plain numbers hold


def _plain_values(src: str, header_end: int, index: ProfileIndex) -> ProfileValues | None:
    """The rows of a PERFIS text read at once (numpy), when they are plain numbers; None when anything needs the
    line-by-line reading: another character (comma decimals, Fortran exponents, nan, comments), a row of another
    width, an unreadable or infinite number, an unterminated last line. What it gives is what that reading gives."""
    import numpy as np

    body = src[header_end:]
    if not body.endswith("\n") or not body.isascii() or body.encode("ascii").translate(None, _PLAIN):
        return None
    width = len(index.columns)
    rows: list[list[str]] = []
    spans: list[tuple[int, int]] = []  # each row's line in ``src``: where it starts, where the next one does
    pos = header_end
    for line in body[:-1].split("\n"):
        nxt = pos + len(line) + 1
        fields = line.split(";")
        if len(fields) > 1 and not fields[-1].strip():
            fields.pop()
        if len(fields) == width:
            rows.append(fields)
            spans.append((pos, nxt))
        elif line.strip():
            return None
        pos = nxt
    if not rows:
        return None
    try:
        values = np.array(rows, dtype=float)
    except ValueError:
        return None
    if not np.isfinite(values).all():
        return None
    times = values[:, index.time_column]
    cuts = [0, *(np.flatnonzero(times[1:] != times[:-1]) + 1).tolist(), len(rows)]
    parts = []
    for a, b in zip(cuts, cuts[1:]):
        index.instants.append(Instant(float(times[a]), spans[a][0], spans[b - 1][1], b - a))
        parts.append(values[a:b])
    index.partial = bool(index.incomplete_rows)  # rows before the header
    ranges = {c.name: (float(lo), float(hi)) for c, lo, hi in zip(index.columns, values.min(0), values.max(0))}
    return ProfileValues(index, parts, [0] * len(parts), ranges)


def read_profile_values(path: str | Path) -> ProfileValues:
    """Every instant of a PERFIS file, read once: its index (as ``index_profile_file``), the rows of each
    instant (as ``load_instant``) and each column's span (as ``profile_ranges``)."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as e:
        return ProfileValues(ProfileIndex(str(path), "unknown", [], [], Metadata(), -1, True, 0, "utf-8", str(e)),
                             [], [], {})
    return profile_values(path, data)


def profile_values(path: str | Path, data: bytes) -> ProfileValues:
    """``read_profile_values`` of a file already read (``data``, its bytes). Rows of plain numbers, as the engine
    writes them, are read at once (numpy); anything else is read line by line."""
    import numpy as np

    path = Path(path)
    text, enc = decode(data)
    index, header_end = _profile_head(text, str(path), enc)
    if header_end >= 0 and index.time_column >= 0:
        plain = _plain_values(text, header_end, index)
        if plain is not None:
            return plain
    index = index_profile(text, str(path), enc)
    width = len(index.columns)
    values, bad = [], []
    for inst in index.instants:
        rows, n = _instant_rows(text, inst, width)
        values.append(np.array(rows, dtype=float).reshape(len(rows), width))
        bad.append(n)
    ds = parse(text, str(path), kind="profile", encoding=enc)
    ranges: dict[str, tuple[float, float]] = {}
    for j, col in enumerate(ds.columns):
        finite = [r[j] for r in ds.rows if j < len(r) and math.isfinite(r[j])]
        if finite:
            ranges[col.name] = (min(finite), max(finite))
    return ProfileValues(index, values, bad, ranges)


def instant_dataset(path: str | Path, pv: ProfileValues, time: float) -> Dataset:
    """One instant of a file read by ``read_profile_values``, as ``load_instant(path, time)`` gives it."""
    path = Path(path)
    idx = pv.index
    md = replace(idx.metadata, fields=dict(idx.metadata.fields), lines=list(idx.metadata.lines))
    ds = Dataset(str(path), md.label or path.name, "profile", idx.line, list(idx.columns), metadata=md,
                 partial=idx.partial, incomplete_rows=idx.incomplete_rows,
                 profile_times=[i.time for i in idx.instants], error=idx.error, encoding=idx.encoding)
    k = pv.at.get(time, -1)
    if k < 0:
        ds.partial = True
        ds.error = ds.error or f"Instant {time} not found"
        return ds
    ds.rows, ds.bad_cells = pv.values[k].tolist(), pv.bad[k]
    md.time = time
    return ds


# ---------------------------------------------------------------- CSV


def _csv_cell(value: object) -> object:
    return format(value, ".17g") if isinstance(value, float) else value


def csv_rows(ds: Dataset) -> list[list[object]]:
    """The whole dataset (not just the curve or instant shown), then its metrics."""
    rows: list[list[object]] = []
    if ds.columns:
        rows.append([c.name for c in ds.columns])
        rows += [list(r) for r in ds.rows]
    if ds.metrics:
        if rows:
            rows.append([])
        rows.append(["Metric", "Value"])
        rows += [[f"{m.label} ({m.unit})" if m.unit else m.label, m.value] for m in ds.metrics]
    return rows


def write_csv(path: str | Path, rows: Iterable[Iterable[object]]) -> None:
    """Every CSV of the interface: ``;`` between cells, as in the engine's files, points as decimals, and the
    mark that tells Excel the text is UTF-8 (without it, accents come out wrong)."""
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh, delimiter=";").writerows([_csv_cell(v) for v in row] for row in rows)
