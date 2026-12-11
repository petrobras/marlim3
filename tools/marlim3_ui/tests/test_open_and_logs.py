"""Opening cleans keys written as null; the engine's event logs (duration, log list); default values."""

from __future__ import annotations

import json

from marlim3_ui.app.viewmodels.simulation import LOG_NAME
from marlim3_ui.core import results
from marlim3_ui.core.jsondoc import strip_null_members
from marlim3_ui.ui.overview.table_view import same_value

LOG_EVENTO = """*******************************************************************************
                                  UFA!!!!!!!!
*******************************************************************************
datahora = 11/12/2026 18:12:36
     DURACAO    127 segundos
     Versao    Marlim - 3.10.3
"""


def test_null_members_go_with_their_line_and_comma():
    text = ('{\n  "a": 1,\n  "CondicaoContPocInjec": null,\n  "b": {"x": null},\n'
            '  "c": [{"k": null, "z": 2}],\n  "last": null\n}\n')
    cleaned, removed = strip_null_members(text)
    assert json.loads(cleaned) == {"a": 1, "b": {}, "c": [{"z": 2}]}
    assert "CondicaoContPocInjec" not in cleaned and '"a": 1,\n  "b"' in cleaned
    assert sorted(removed) == ["/CondicaoContPocInjec", "/b/x", "/c/0/k", "/last"]
    assert strip_null_members('{"a": [null, 1]}') == ('{"a": [null, 1]}', [])  # list items stay
    assert strip_null_members('{"a": null') == ('{"a": null', [])  # invalid JSON is left alone


def test_duration_from_log_evento(tmp_path):
    assert results.event_duration(tmp_path) is None
    (tmp_path / "LogEvento.dat").write_text(LOG_EVENTO, encoding="latin-1")
    assert results.event_duration(tmp_path) == 127


def test_event_logs_are_offered_with_the_logs():
    for name in ("simulacao.log", "resultado.log", "LogEvento.dat", "EventosExternos.dat"):
        assert LOG_NAME.search(name), name
    assert not LOG_NAME.search("PERFISP-0.dat")


def test_default_comparison():
    assert same_value(1, 1.0) and same_value("a", "a") and same_value(False, False)
    assert not same_value(1, True) and not same_value(0, False) and not same_value(2, 1)
