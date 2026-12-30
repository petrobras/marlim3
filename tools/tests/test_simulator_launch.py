from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_relevant_simulator_launches_do_not_use_shell():
    sources = [
        ROOT / "marlim3" / "_tramo" / "_branch.py",
        ROOT / "marlim3" / "_rede" / "_rede.py",
        ROOT / "marlim3" / "_conversores" / "_conversor_mr2" / "_mr2_simulator.py",
    ]

    for source_path in sources:
        assert "shell=True" not in source_path.read_text(encoding="utf-8-sig")
