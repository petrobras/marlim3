# Instruction: make the engine write the position of the pig

A task for another conversation. It was agreed and postponed; nothing of it is done. Line numbers go stale: look the
functions up by name.

## Goal

A transient run with pigs writes where each pig is over time, so that Results › 3D shows the real position and not the
estimate it works out today. The results that the engine already writes must not change by a single digit.

## Before starting

- Read `CLAUDE.md` of `main` and the files it imports, above all `.github/instructions/engine.instructions.md`.
- This changes the engine (`src/`), so it is a change of its own: a branch from `main` for the engine, and another from
  `desktop-ui-pyside6` for the interface. Do not mix them in a pull request.
- Ask the owner to confirm the decisions at the end of this file.

## How the engine moves a pig today

The production line is `SProd` (`src/core/SisProd.cpp`) with its cells `celula[0..ncel]` (`src/include/celula3.h`).

| What | Where |
|---|---|
| Reading `pig` from the model | `src/core/Leitura.cpp`, `pig_json[indAtivo].lancador()`: `pig[i].compL`, `compR`, `tempo`, `lanca` (cell of the launcher) |
| Launch | `src/core/Leitura.cpp`: when `tempo` is within 0.1 s of `pig[i].tempo`, the cell gets `estadoPig = 1`, `razPig = 0.5`, `indpig = i` |
| Velocity and reception | `src/core/SisProd.cpp`, the loop that sets `velPig = jL * razPig + jR * (1 - razPig) - VazaPig / AC`; in the receiver's cell (`receb[j] == i`) `estadoPig` goes back to 0 |
| Going to the next cell | `SProd::AtualizaPig()`, called once per accepted step in the transient solution |
| Undoing a step | `SProd::ReiniEvolFrac()` puts `razPig` back; a step can be repeated |

- `estadoPig == 1`: a pig is in the cell. `indpig`: which pig (index of the active ones, from 0). `razPig`: the fraction
  of the cell it has gone through, 0 to 1. `velPig`: m/s, negative when it goes back.
- The position, from the start of the line, is the sum of `dx` of the cells before plus `razPig * dx`.
- The only trace of a pig in the output is the event "Lancando PIG" in the event log.
- `SProdVap` (`src/core/SisProdVap.cpp`) has its own copy of the same logic.

## Proposal

One text file per run, `PIG.dat` (`Tramo<n>-PIG.dat` in a network, following the names of `ImprimeTrendP`), in the format of
the trends: comment lines, a header with units, columns separated by `;`, a row per recorded time and pig.

```
 Tempo (s) ; Pig (-) ; Comprimento (m) ; Velocidade do pig (m/s) ; Estado (-) ;
```

- In English with `output_i18n::tr`: `Time (s) ; Pig (-) ; Length (m) ; Pig velocity (m/s) ; State (-) ;`.
- `Pig`: the number of the pig in the model's `pig` list, from 1. `Estado`: 1 travelling, 2 received.
- `Comprimento` in the same origin as "Comprimento (m) Fronteira F" of `PERFISP`: check the cases that count it from the
  platform (injection systems), in the profile writer of `Leitura.cpp`.
- Write only when the model has active pigs, with a row at the launch, at every instant of the production profiles, at
  the arrival, and between them at an interval. The interval should need no new input key at first.
- Write from the accepted state only: after `AtualizaPig()` and any repeat of the step, never inside a step that
  `ReiniEvolFrac()` can undo. Do not touch `dt`, the state of the cells or the order of the calculation.
- No static variables: networks and parallel runs have several `SProd` at once. Keep the file and the time of the last row
  as members, and mind the constructors, the copy and the assignment of `SProd`.
- A run continued from a snapshot must not lose or repeat rows.

If a new input key is wanted after all, it lives in the six places that the "Input keys" checklist of `CONTRIBUTING.md` lists.

## Engine tests

1. The demo `demos/extended-shutdown-combined-ESP-CGL-PIG-complete` launches a pig. Compare all its outputs before and
   after: only `PIG.dat` may be new.
2. `uv run python -m marlim3.testing demos/manifest.json` with no reference changed.
3. In `PIG.dat`: the first row is in the launcher's cell, the last in the receiver's; the position follows the integral of the
   velocity column; a model without pigs writes no file; Portuguese and English differ only in the header.
4. A pig that goes back, one that stops, and two pigs in the line at once.

A copy of the engine with a print in `AtualizaPig()` was used to check the estimate. In that demo, with the launch at 20,000 s
from 2,060 m to 6,960 m, the pig arrived at about 35,600 s, and was at about 2,930 m at 21,360 s, 5,410 m at 26,036 s
and 5,650 m from 28,700 s to 34,200 s, when the flow stood still. Useful to check the new file.

## Then, in the interface (`tools/marlim3_ui`)

1. `core/pigs.py` works out the estimate: `trips()` gives a `Trip` per pig, with `times` and `places`. Add a function that makes the
   same `Trip`s from `PIG.dat`, and a field that says that they are written by the engine.
2. `read_trips()` in `ui/results_3d.py` uses the file when the results have it, and the estimate otherwise: results of older
   engines must keep working.
3. With the file, `state_text()` drops the "≈" and `trip_notes()` its note about the estimate and about `folgaArea`.
4. Find the file in the results folder (`core/results.py`) without listing it as a trend; include it in what a rerun
   replaces.
5. Tests beside those of the estimate in `tests/test_ui_fittings.py`, both languages of the header, and the README
   (the paragraph about the pig under **3D**).

## To confirm with the owner

- A file of its own, as proposed, or a column in the trends and profiles?
- The interval between rows: fixed (which?), or the one of the trends?
- Is the steam line (`SProdVap`) included now, or only the production line (`SProd`)?
