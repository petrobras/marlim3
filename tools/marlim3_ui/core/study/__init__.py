"""Case generator: planning, names, sequences, key/value matching, generation.

The preview and the generation share :func:`plan`, so names and combinations
shown are exactly those generated. The base model is never modified or run.

The package (``config``, ``naming``, ``planner``, ``generator``) re-exports its names here, so
``from marlim3_ui.core import study`` keeps working.
"""

from __future__ import annotations

from .config import (  # noqa: F401
    MANIFEST, MAX_NAME, MODES, Match, PREVIEW_PAGE, RELATIONS, SEQUENCE_LIMIT,
    StudyColumn, StudyConfig, StudyError, _MAX_SAFE, _MODE_ALIASES, _RELATION_ALIASES, _RESERVED_CHARS,
    _WINDOWS_RESERVED, _alias, _assign, _json_issue, _normalize_column, _pick, category, column_values,
    config_file, config_to_json, deep_equal, default_directory, is_study_config, load_config, lookup,
    normalize_config, normalize_path, output_directory, save_config, stem,
)
from .naming import (  # noqa: F401
    NameRegistry, _TOKEN_RE, effective_template, format_name, key_name, name_issue, sanitize, tokenize,
    validate_template,
)
from .planner import (  # noqa: F401
    PlannedCase, StudyPlan, _clean, apply_case, as_number, build_blocks, check_targets, find_matches,
    indices_at, parse_number, plan, solve_sequence, total,
)
from .generator import GenerationResult, StudyExists, _rebase_dependencies, free_directory, generate  # noqa: F401

__all__ = [  # the names ``from marlim3_ui.core import study`` callers use, defined in the modules above
    "MANIFEST", "MAX_NAME", "MODES", "Match", "PREVIEW_PAGE", "RELATIONS",
    "SEQUENCE_LIMIT", "StudyColumn", "StudyConfig", "StudyError", "_MAX_SAFE", "_MODE_ALIASES",
    "_RELATION_ALIASES", "_RESERVED_CHARS", "_WINDOWS_RESERVED", "_alias", "_assign", "_json_issue",
    "_normalize_column", "_pick", "category", "column_values", "config_file", "config_to_json", "deep_equal",
    "default_directory", "is_study_config", "load_config", "lookup", "normalize_config", "normalize_path",
    "output_directory", "save_config", "stem", "NameRegistry", "_TOKEN_RE", "effective_template", "format_name",
    "key_name", "name_issue", "sanitize", "tokenize", "validate_template", "PlannedCase", "StudyPlan", "_clean",
    "apply_case", "as_number", "build_blocks", "check_targets", "find_matches", "indices_at", "parse_number",
    "plan", "solve_sequence", "total", "GenerationResult", "StudyExists", "_rebase_dependencies",
    "free_directory", "generate",
]
