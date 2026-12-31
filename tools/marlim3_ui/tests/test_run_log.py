"""The engine's log (``simulacao.log``) read for people. The logs are the engine's own, as version 3.10.3 writes them.

Run: ``uv run pytest tests/test_run_log.py``
"""

from __future__ import annotations

import json

import pytest

from marlim3_ui.core import i18n, run_log
from marlim3_ui.core.run_log import ERROR, INFO, WARNING, Entry

RULE = "Encontrada falha durante a validacao das regras de negocio do MRT:"


def entry(kind: str, code: str, text: str, where: str = "", cause: str = "", line: int = 0) -> dict:
    return {"log": kind, "codigo": code, "descricao": text, "propriedade": where, "causa": cause, "linha": line}


STEP = entry("INFO", "1100", "Fim de etapa do processo de parse do arquivo MRT:Verificar formato JSON", cause="SUCESSO")
END = entry("INFO", "1200", "Fim da execucao do simulador:", cause="SUCESSO")


def log(*entries: dict, status: str = "falha", file: str = "caso.mr3", date: str = "3/2/2026 hora: 7:5") -> str:
    return json.dumps({"resultadoSimulacao": {"arquivo": file, "data": date, "status": status, "logs": list(entries)},
                       "versao": "Marlim - 3.10.3"}, indent=4, ensure_ascii=False)


@pytest.fixture(autouse=True)
def _portuguese():
    i18n.set_language("pt-BR")
    yield
    i18n.set_language(i18n.DEFAULT)


def test_a_run_that_ended_well():
    found = run_log.parse(log(STEP, END, status="sucesso", file=r"C:\casos\poço 1\caso.mr3"))
    assert (found.file, found.date, found.version, found.failed) == ("caso.mr3", "2026-02-03 07:05", "Marlim 3.10.3", False)
    assert [e.message for e in found.entries] == ["Verificar o formato JSON do modelo", "Fim da simulação"]
    assert found.count(ERROR) == found.count(WARNING) == 0 and found.count(INFO) == 2
    i18n.set_language("en")
    assert [e.message for e in found.entries] == ["Check the JSON format of the model", "End of the simulation"]


@pytest.mark.parametrize("written, message, where, line", [
    (entry("FALHA", "1003", RULE + "#/separador", "#/separador",
           "Chaves #/separador/tempo, #/separador/pressao com tamanhos diferentes"),
     "Chaves #/separador/tempo, #/separador/pressao com tamanhos diferentes", "#/separador", 0),
    (entry("FALHA", "1003", RULE + "Chaves 'BSWVec', 'emulVec' requeridas", "#/fluidosProducao", "tipoEmul=6"),
     "Chaves 'BSWVec', 'emulVec' requeridas: tipoEmul=6", "#/fluidosProducao", 0),
    (entry("FALHA", "1003", RULE + "tempExterna requerida", "#/dutosServico/0"),
     "tempExterna requerida", "#/dutosServico/0", 0),
    (entry("FALHA", "1000", "Encontrada falha inesperada:identificarFormacao", cause="formacao nÃ£o encontrada"),
     "identificarFormacao: formacao não encontrada", "", 0),
    (entry("FALHA", "1000", "Encontrada falha inesperada:Falsa corda", "N/A", "Maximo falhas atingido: 401"),
     "Falsa corda: Maximo falhas atingido: 401", "", 0),
    (entry("FALHA", "1001", "O arquivo lido apresentou falha na sintaxe JSON:Verificar formato JSON", "Posicao = 31",
           "Falta virgula ',' ou fecha-chaves '}' depois de membro de objeto.", 3),
     "Verificar formato JSON: Falta virgula ',' ou fecha-chaves '}' depois de membro de objeto.", "Posicao = 31", 3),
    (entry("FALHA", "1000", "Encontrada falha inesperada:", cause="bad allocation"), "bad allocation", "", 0),
    (entry("FALHA", "9999", "Uma falha nova"), "Uma falha nova", "", 0),
])
def test_a_failure_tells_what_and_where(written, message, where, line):
    found = run_log.parse(log(STEP, written))
    assert found.failed and found.count(ERROR) == 1
    failure = found.entries[1]
    assert (failure.kind, failure.message, failure.where, failure.line) == (ERROR, message, where, line)
    assert failure.about == ("" if failure.code == "9999" else i18n.tr(
        "logs.code", what=i18n.tr(f"logs.code.{failure.code}"), code=failure.code))


def test_a_message_written_many_times_comes_once_with_its_count():
    warning = entry("AVISO", "1003", RULE + "Busca de valores iniciais atingiu maximo de iteracoes")
    found = run_log.parse(log(STEP, *[warning] * 40, entry("AVISO", "1003", RULE + "outra"), END, status="sucesso"))
    assert [(e.kind, e.times) for e in found.entries] == [(INFO, 1), (WARNING, 40), (WARNING, 1), (INFO, 1)]
    assert found.count(WARNING) == 41 and not found.failed


def test_what_a_step_holds_for_the_developers_stays_out():
    parsed = entry("INFO", "1100", "Fim de etapa do processo de parse do arquivo MRT:JSON parseado: ",
                   json.dumps({"a": [0] * 5000}), "SUCESSO")
    assert run_log.parse(log(parsed)).entries == (Entry(INFO, "1100", "JSON parseado:"),)


def test_the_properties_a_message_names():
    text = "Chaves #/a/tempo, '#/b/0/valor'. Veja #/c."
    assert [(text[s:e], p) for s, e, p in run_log.pointers(text)] == [
        ("#/a/tempo", "/a/tempo"), ("#/b/0/valor", "/b/0/valor"), ("#/c", "/c")]
    assert run_log.pointers("#sistema, 3 # 4 e a/b") == []


@pytest.mark.parametrize("text", ["", "passo 1\npasso 2\n", '{"a": 1}', "[1, 2]", '{"resultadoSimulacao": 3}', "{",
                                  log(STEP)[:-30]])
def test_other_files_are_no_log_of_the_engine(tmp_path, text):
    path = tmp_path / "simulacao.log"
    path.write_text(text, encoding="utf-8")
    assert run_log.read(path) is None


def test_reading_the_file(tmp_path, monkeypatch):
    path = tmp_path / "simulacao.log"
    path.write_text(log(STEP, file="poço.mr3"), encoding="utf-8")
    assert run_log.read(path).file == "poço.mr3"
    path.write_bytes(log(STEP, file="poço.mr3").encode("cp1252"))  # a message of Windows, in its code page
    assert run_log.read(path).file == "poço.mr3"
    monkeypatch.setattr(run_log, "MAX_BYTES", 100)
    assert run_log.read(path) is None  # too large for a report
    assert run_log.read(tmp_path / "none.log") is None
    odd = json.dumps({"resultadoSimulacao": {"logs": [3, {"log": None, "linha": "x"}], "status": None}})
    assert run_log.parse(odd).entries == (Entry(INFO, "", ""),)  # whatever comes, no exception
