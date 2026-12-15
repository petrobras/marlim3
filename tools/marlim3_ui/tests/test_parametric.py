"""Parametric analysis (VFP) results (``core/parametric.py``): the files a VFP run of the engine writes."""

from __future__ import annotations

import math
from pathlib import Path

from marlim3_ui.core import dat, results
from marlim3_ui.core import parametric as pm

# As the engine writes it: the first row on the header's line, -1e10 for a failed case.
TABLE = (" Pressao Separador ; BSW fluido 0 ; indice Fonte Liquido = 0 Vazao de Liquido ;20 ;0 ;2000 ;382.382\n"
         "70 ;0 ;2000 ;468.379\n"
         "20 ;0.5 ;2000 ;451.004\n"
         "70 ;0.5 ;2000 ;-1e+10\n"
         "20 ;0 ;4000 ;427.997\n"
         "70 ;0 ;4000 ;502.032\n"
         "20 ;0.5 ;4000 ;484.969\n"
         "70 ;0.5 ;4000 ;555.338\n")
IMEX_WHT = """** Relatorio do IMEX gerado pelo Marlim 3

*WCUT
0 0.5
*WHT
**   WCUT   QLIQ  WHT1    WHT2    [C]
    1       1     30.3   34.5
    2       1     47.5   49.0
    1       2     42.5   46.2
    2       2     56.0   57.3
"""
ECLIPSE_THT = """-- nthp  nwc   nalq    THT1      THT2
---------------------------------------------
     1     1     1     30.3   42.5   /
"""


def test_the_table_reads_with_the_first_row_on_the_header_line():
    t = pm.parse_table(TABLE, "tabelaGenericaAP.dat")
    assert t.error is None and not t.partial and t.cases == 8
    assert [p.name for p in t.parameters] == ["Pressao Separador", "BSW fluido 0",
                                              "Fonte Liquido 0 · Vazao de Liquido"]
    assert [p.unit for p in t.parameters] == ["kgf/cm2", "-", "Sm3/d"]
    assert t.parameters[2].values == [2000, 4000]
    assert t.rows[0] == [20, 0, 2000] and t.results["bhp"][0] == 382.382
    assert t.failed == [False, False, False, True, False, False, False, False]
    assert math.isnan(t.results["bhp"][3])  # a failed case leaves a gap, not -1e10


def test_a_row_still_being_written_is_left_out_and_said():
    t = pm.parse_table(TABLE + "20 ;0 ;", "x")
    assert t.partial and t.cases == 8


def test_text_that_is_not_the_table_is_an_error():
    assert pm.parse_table("", "x").error
    assert pm.parse_table("a ; b ;1 ;2 ;3 ;oops", "x").error


def test_result_columns_of_imex_and_eclipse_tables():
    assert pm.parse_vfp_values(IMEX_WHT) == [30.3, 34.5, 47.5, 49.0, 42.5, 46.2, 56.0, 57.3]
    assert pm.parse_vfp_values(ECLIPSE_THT) == [30.3, 42.5]


def test_read_adds_the_wellhead_temperature_beside_the_table(tmp_path: Path):
    (tmp_path / pm.TABLE_FILE).write_text(TABLE)
    assert "wht" not in pm.read(tmp_path / pm.TABLE_FILE).results  # no file beside it
    (tmp_path / "whtsIMEX.imx").write_text(IMEX_WHT)
    t = pm.read(tmp_path / pm.TABLE_FILE)
    assert t.format == "IMEX" and t.results["wht"][:3] == [30.3, 34.5, 47.5]
    assert math.isnan(t.results["wht"][3])  # the failed case
    (tmp_path / "whtsIMEX.imx").write_text(ECLIPSE_THT)  # one value per case or none
    assert "wht" not in pm.read(tmp_path / pm.TABLE_FILE).results
    assert pm.read(tmp_path / "missing.dat").error


def test_curves_hold_the_other_parameters_and_sort_by_x():
    t = pm.parse_table(TABLE, "x")
    family = pm.curves(t, 2, "bhp")
    assert len(family) == 4 == pm.combinations(t, 2, {})
    first = family[0]
    assert first.fixed == ((0, 20.0), (1, 0.0)) and first.xs == [2000, 4000] and first.ys == [382.382, 427.997]
    some = pm.curves(t, 2, "bhp", {0: [70.0], 1: [0.0, 0.5]})
    assert [c.fixed for c in some] == [((0, 70.0), (1, 0.0)), ((0, 70.0), (1, 0.5))]
    assert math.isnan(some[1].ys[0])
    assert pm.combinations(t, 2, {0: [70.0]}) == 2
    assert pm.curve_label(t, some[1]) == "Pressao Separador = 70 kgf/cm2 · BSW fluido 0 = 0.5"
    assert pm.curve_label(t, some[1], only={1}) == "BSW fluido 0 = 0.5"
    assert pm.curves(t, 9, "bhp") == [] and pm.curves(t, 0, "wht") == []


def test_names_and_units():
    assert pm.clean_name("indice  IPR = 1 P Estatica") == "IPR 1 · P Estatica"
    assert pm.short_name("Fonte Gas 0 · Vazao Gas") == "Vazao Gas 0"
    assert pm.unit_of("Temp Injecao") == "C" and pm.unit_of("RGO fluido 0") == "Sm3/Sm3"
    assert pm.unit_of("Corr Pres Hidro 0 · Corr Pres Hidro") == ""  # a factor, not a pressure
    assert pm.unit_of("Secao Transversal 0 · Rugosidade") == ""


def test_the_table_is_a_result_file():
    assert dat.classify("tabelaGenericaAP.dat") == dat.Identity("parametric", "unknown", "")
    assert results.classify_dat("tabelaGenericaAP.dat") == ("parametric", "unknown")


# A standard run (tipoAP 0): the cases' parameters, successes, summaries and profiles.
RELATION = """0 :  indice PSep = 0 Pressao Separador= 20
0 :  indice Fonte Liquido = 0 celula Fonte 0 indice Vazao Liq = 0 Vazao de Liquido= 2000
1 :  indice PSep = 1 Pressao Separador= 70
1 :  indice Fonte Liquido = 0 celula Fonte 0 indice Vazao Liq = 0 Vazao de Liquido= 2000
2 :  indice PSep = 0 Pressao Separador= 20
2 :  indice Fonte Liquido = 0 celula Fonte 0 indice Vazao Liq = 1 Vazao de Liquido= 4000
3 :  indice PSep = 1 Pressao Separador= 70
3 :  indice Fonte Liquido = 0 celula Fonte 0 indice Vazao Liq = 1 Vazao de Liquido= 4000
"""


def write_standard(out: Path, failed: int | None = 3) -> Path:
    """What a tipoAP 0 run writes: relacaoAP.dat, sucessoAP.dat, one summary and one profile per case."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "relacaoAP.dat").write_text(RELATION)
    (out / "sucessoAP.dat").write_text("relatorio\n" + "".join(
        f"{i} :  Resultado = {'falha' if i == failed else 'sucesso'}\n" for i in range(4)) + "datahora = 1/1/2026\n")
    for i, (p, q) in enumerate([(20, 2000), (70, 2000), (20, 4000), (70, 4000)]):
        (out / f"resumoPermanente-seqAP-{i}.dat").write_text(
            f"Vazao de oleo (Sm3/d); P_INI_TUB (kgf/cm2);\n{q} ; {300 + p + q / 100} ; \n"
            f"Volume de liquido a montante= {10 + i} (m3); \n")
        (out / f"PERFISP-seqAP-{i}-0.dat").write_text(
            "# Passo de tempo = 0\n Comprimento (m) Fronteira F; Comprimento (m) Centro Volume C; Tempo (s) ;"
            " Pressao (kgf/cm2) C;\n"
            + "".join(f"{x} ; {x + 50} ; 0 ; {300 + p - x / 10 + i} ; \n" for x in range(0, 1000, 100)))
    return out


def test_relation_lines_name_the_parameters_like_the_vfp_table():
    assert pm.relation_name("indice PSep = 0 Pressao Separador") == "Pressao Separador"
    assert pm.relation_name("indice RGO = 1 RGO fluido 0") == "RGO fluido 0"
    assert pm.relation_name("indice Fonte Liquido = 0 celula Fonte 0 indice Vazao Liq = 1 Vazao de Liquido") == (
        "Fonte Liquido 0 · Vazao de Liquido")
    names, cases = pm.parse_relation("sequencias da Analise Parametrica para um Tramo\n" + RELATION)
    assert names == ["Pressao Separador", "Fonte Liquido 0 · Vazao de Liquido"]
    assert cases[3] == {"Pressao Separador": 70, "Fonte Liquido 0 · Vazao de Liquido": 4000}
    assert pm.parse_success("2 :  Resultado = falha\n3 :  Resultado = sucesso\n") == {2: True, 3: False}


def test_a_standard_run_reads_its_cases_summaries_and_profiles(tmp_path: Path):
    folder = write_standard(tmp_path / "run")
    t = pm.read(folder / pm.RELATION_FILE)
    assert t.mode == "standard" and t.error is None and not t.partial and t.cases == 4
    assert [p.values for p in t.parameters] == [[20, 70], [2000, 4000]]
    assert t.failed == [False, False, False, True]
    assert [(r.name, r.unit) for r in t.info.values()] == [
        ("Vazao de oleo", "Sm3/d"), ("P_INI_TUB", "kgf/cm2"), ("Volume de liquido a montante", "m3")]
    assert t.results["P_INI_TUB (kgf/cm2)"][:3] == [340, 390, 360] and math.isnan(t.results["P_INI_TUB (kgf/cm2)"][3])
    assert t.lines() == ["production"] and t.instants("production") == [0]
    assert [c.name for c in t.profile_columns["production"]] == ["Pressao (kgf/cm2) C"]
    assert pm.matching_cases(t, {0: [70]}) == [1, 3]
    assert pm.case_label(t, 2, only={1}) == "Vazao de Liquido 0 = 4000 Sm3/d"
    (folder / "resumoPermanente-seqAP-2.dat").unlink()  # neither written nor failed yet: a run still writing
    (folder / "sucessoAP.dat").unlink()
    later = pm.read(folder / pm.RELATION_FILE)
    assert later.partial and later.failed == [False, False, True, False]
    assert pm.read(tmp_path / "none" / pm.RELATION_FILE).error


def test_the_cases_file_is_a_result_file():
    assert dat.classify("relacaoAP.dat").kind == "parametric" == results.classify_dat("relacaoAP.dat")[0]


def test_a_nan_result_is_a_failed_case_not_the_end_of_the_table():
    t = pm.parse_table("a ; b ;1 ;2 ;nan ;3 ;4 ;5 ;", "x")
    assert t.error is None and t.cases == 2 and t.failed == [True, False]
    assert math.isnan(t.results["bhp"][0]) and t.results["bhp"][1] == 5
