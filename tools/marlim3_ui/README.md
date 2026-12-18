# Marlim 3 UI (PySide6)

> **For prototyping and academic purposes only.** This desktop interface is an experimental tool for
> building, running and inspecting Marlim 3 models in research and teaching. It is not validated for
> engineering decisions, operations or any production use, and it comes with no warranty. Check every
> model and result independently.

A desktop interface for the Marlim 3 multiphase-flow simulator, written in Python with Qt (PySide6).
It edits `.mr3` models, runs the engine locally (or through WSL on Windows), and plots the results.
The interface speaks Portuguese (Brazil) and English (*View › Language*) and follows the system's light
or dark theme. This document names the controls as the English interface shows them, with the
Portuguese label in parentheses the first time.

| | |
|---|---|
| ![Start page, dark theme](docs/screenshots/dark-start.png) | ![Flowline view of a model, dark theme](docs/screenshots/dark-tramo.png) |
| *Start page: recent files, demos, engine set-up.* | *Flowline: XY geometry and ambient conditions beside the tree, the editing table and the contextual help.* |

## Running it

The interface is its own uv project in this folder (`pyproject.toml`, `uv.lock`), separate from the
engine's at the repository root. Run it from `tools/`, so `marlim3_ui` is importable:

```bash
cd tools
uv run --project marlim3_ui python -m marlim3_ui [a.mr3 b.mr3 ...] [--theme system|dark|light] [--lang pt-BR|en]
uv run --project marlim3_ui python -m marlim3_ui --add-to-batch a.mr3 b.mr3
uv run --project marlim3_ui python -m marlim3_ui --smoke-test   # start, show the window, print the start-up times, quit (checks a build)
```

Portable Windows and Linux builds are produced by CI (see *Builds* below): unzip and run, nothing is
installed.

## What the interface uses from the engine repository

Only `resources.py` names paths outside this folder (`tests/test_ui_engine_contract.py` checks them and
fails when one is renamed upstream):

| What | From the repository | Why |
|---|---|---|
| `ENGINE_FILES` | `docs/schemas/branch.{pt,en}.json`, `docs/schemas/leituraAP.pt.json` | the editor's forms and the parametric-analysis editor |
| | `_version.py` | the repository's version, written in TPL/PPL headers and shown in About |
| | `tools/marlim3/_output_headers.py`, `tools/marlim3/_conversores/_conversor_marlim3_tplppl.py` | the TPL/PPL converter, loaded from source |
| | `tools/marlim3/translations.json` | models written with English keys |
| `ENGINE_DIRS` | `demos/` | *File › Demos*, shipped beside the executable |
| `ENGINE_BUILD_ICONS` | `tools/marlim3_desktop/assets/icons` | the executable's icon (build only) |
| `ENGINE_BINARY_DIR` | `tools/marlim3` | an engine built in the repository, offered in *Preferences › Engines* |

The Marlim2 and FLOWedit imports run in a separately configured Python with the `marlim3` package
installed (`resources/convert_adapter.py`), not inside the interface. Everything else here belongs to the
interface, so the repository root stays as upstream has it.

## The window

A slim bar on the left switches pages: **Models** (*Modelos*), **Simulation** (*Simulação*),
**Results** (*Resultados*), **Parametrization/VFP** (*Parametrização/VFP*), **Library** (*Biblioteca*),
**Tools** (*Ferramentas*) and, at the bottom, the **Preferences** (*Preferências*) dialog. The open models
show as tabs on every page except Tools; on the other pages they behave as in Models (× or a middle click
closes one, right-click gives the same menu) and a click makes that model the active one.

The **command bar** holds Open, Save, Undo and Redo; two indicators of the open model, each a menu to
change it: **Transient / Steady state** (`configuracaoInicial.transiente`; Transient adds a minimal
`tempo` object when the model has none) and **Black oil / Table / Compositional**
(`modeloFluidoTabelaFlash`, `modeloFluidoComposicional`); the path of the selection; the engine menu;
**Run ▾** (add to batch, TPL/PPL, open results, engine) and Stop; the status of the current model (with
its log, results and folder a click away); search and the command palette; and a folder icon that opens
the model's folder (where TPL/PPL output is written, beside the `.mr3`): the same command as
*Model › Show in folder* (*Mostrar na pasta*).

The **status bar** shows state only: the problem count, what is running (a click opens **Activity**, with
progress and a stop button per task), the cursor position in Text and the engine. Notices appear as
toasts; errors as a banner.

The **command palette** (Ctrl+K) searches open tabs, recent files, commands and the model's JSON paths;
Ctrl+Shift+P opens it on commands, `/` or `@` searches paths. Matching is fuzzy and ignores case and
accents.

Other behaviour:

- Opening a file that is already open focuses its tab, in whichever window. Dragging a tab off the tab bar
  moves it to a new window with its undo history.
- Only one instance runs per user: launching again (or opening a `.mr3` from the file manager) opens the
  files in the running window (`--new-instance` opts out). The last session's tabs reopen at start: the
  model shown opens then, each other one the first time its tab is shown or used (until then the tab holds
  only the file's name, and closing it opens nothing).
- A **splash screen** shows what *Help › About* says (versions and description) from the first moment, before
  the heavy modules load, and then names the model of the last session that opens (*Opening X…*). It is up a
  fraction of a second after the launch: Qt's splash screen (6.12) waits a second when shown, for a window Qt
  maps only after that wait, and ours skips the wait. The schema validator (*jsonschema*, with what it imports
  a twentieth of a second, most of a second on a first start on Windows) loads with the first model, not
  before the splash screen. Start-up builds only what the first screen needs: **Results**,
  **Parametrization/VFP**, **Library** and **Tools** are built the first time they are shown or used, and
  **Preferences** the first time it opens. In Results, *Multiple results* waits until it is chosen or given
  folders, and each view (*Trends*, *Profiles*…) until it has cases to show. The window is built in a fifth of
  the time (300 widgets where there were 1,500), Results opens at once (it took two and a half seconds), and a
  start that reopens three or six models takes under a second (three took almost three seconds). Tables
  measure a sample of 60 rows to fit their columns (Qt measured up to 1000 per column, set on the wrong header
  before). A model tab builds *Tramo* and *Tabela* when it opens and each other view (*Regime permanente*,
  *Dutos*, *Resumo*, *Texto*, *Seções*, *Fluidos*, *Saída*, *Transientes*) the first time it is shown, which
  halves both the time to open a model and the time to change the theme with models open. The parts of a tab
  are built in their place, the containers first: Qt styles a filled widget again, all of it, each time it
  moves into another parent (the application's style sheet), and putting the parts together one level at a
  time styled each widget eleven times (under four now). A model opens in a fifth of a second (0.43 s before;
  offscreen on Linux).
- Changing the theme, high contrast, font size or density restyles every widget built so far at once, which
  Qt cannot interrupt: about a third of a second with three models open, under half a second with every
  view of a model and *Results* opened as well (what was never opened is not built, so not restyled). The
  stylesheet is cleared before the new one is set: replacing it, Qt restyles each widget once per ancestor,
  which took four seconds with three models and ten with everything built, for the same result. Meanwhile a
  notice says *Applying the new look…* and the pointer is the slug-flow cursor
  (`resources/cursors/slugflow.ani`): on Windows the system animates it even while the window does not
  answer; elsewhere it shows its first frame still. Changing the language uses the same cursor.
- Keys written as `null` by other tools (`"CondicaoContPocInjec": null,`) are removed when a file is
  opened, line and comma included; a notice lists them and Ctrl+Z restores them. A byte-order mark is
  removed the same way: the engine refuses a model that starts with one.
- Unsaved models are drafted every minute; after a crash, the next start offers to recover the drafts.
  Saving warns before writing invalid JSON or over a read-only file; a file deleted outside the app keeps
  its tab marked unsaved.
- Every pane resizes and hides from the chevron in its header; a hidden pane leaves a small round button
  to bring it back. The **▥** button lists the panes of the current view. Sizes are remembered.
- With no model open, the Models page lists the recent files (pinnable), the demos and the engine set-up.
  Dropped models open as tabs; dropped folders go to Results.
- The window fits 1280×720 (minimum 1024×640).

## Models

Each model opens in its own tab on **Flowline** (*Tramo*). The views sit in the tab strip: **Flowline**,
**Steady state** (*Permanente*), **Ducts** (*Dutos*), **Table** (*Tabela*), **Summary** (*Resumo*), **Text** (*Texto*),
**Cross-sections** (*Seções transversais*), **Fluids** (*Fluidos*), **Output** (*Saída*) and
**Transients** (*Transientes*), then ▥ and ⋯ (sort by the schema,
open in an external editor, show in folder, copy path).

The **Timeline** (*Linha do tempo*) runs along the top of every view: each change of the model over
simulated time (valves, chokes, ESPs, sources, separator, time step, pig launch) is its object's XY symbol,
with a bar for the ramp to the next row of its `tempo` table. Hovering shows the schedule; a click selects
the object; the wheel zooms the time axis. During a run the line fills up to the time the engine has
reached; afterwards it reads *Last run completed in …* with the run's duration from `LogEvento.dat`
(`DURACAO … segundos`).

| | |
|---|---|
| ![Steady-state view](docs/screenshots/light-steady.png) | ![Fluids view](docs/screenshots/light-fluids.png) |
| *Steady state: a short form of what a steady-state run uses.* | *Fluids: every fluid object, the fluid options and where each fluid is used.* |
| ![Table view](docs/screenshots/light-table.png) | ![Text view](docs/screenshots/light-text.png) |
| *Table: the editing table at full size.* | *Text: the JSON with its own tree, folding and find/replace.* |
| ![Cross-sections view](docs/screenshots/light-sections.png) | ![Summary view](docs/screenshots/light-summary.png) |
| *Cross-sections: layers drawn to scale, U and TEC.* | *Summary: cards per line, equipment by position, elevation sparkline.* |
| ![Output view](docs/screenshots/light-output.png) | ![Transients view](docs/screenshots/light-transients.png) |
| *Output: profile instants from a sampling plan, profile and trend variables, trend points.* | *Transients: every input that changes over time, one chart per unit.* |

- **Flowline**: on the left the **XY** chart (projections, colouring, cell boundaries, PNG/SVG export) over
  the **Environmental conditions and walls** chart; on the right the **Tree** (*Árvore*) and **Editing**
  (*Edição*) side by side, with the **Contextual help** (*Ajuda Contextual*) below. A click on an XY symbol
  selects it in Tree and Editing; a double click opens equipment in Editing and a duct in **Ducts**, at its
  row. Below 1200 px the two columns become tabs.
- The XY toolbar's **trend points** toggle (two small chart cards, production blue and solid, service
  amber and dashed) draws each active `tendP` / `tendS` point on its line, at the cell the engine
  records; hovering shows its label, measured length, dt and variables, a click selects it.
- **Editing** shows units beside names, the label of the item an id refers to (`3 · Cement`), **values
  equal to the schema default in italic** (the tooltip says so) and **values the schema rejects in bold
  red**, with a warning icon and the schema's message in the tooltip (the fluid options of Fluids mark their
  labels the same way). Nothing stops a run: the engine is still the judge. Right-click › *Restore default
  value* writes the default.
- **Ducts**: `dutosProducao` (or, with the *Service line* switch, `dutosServico`) in Editing's table,
  beside the Flowline XY and ambient charts, which follow every edit. A read-only **Length** column follows
  the coordinates (`xCoor`/`yCoor`) or the angle: the length the XY draws, from the coordinates in XY mode
  or the sum of the discretization's cells. **Expand nested objects** shows `condicoesIniciais` as one column
  per member (`tempExterna`, `velExterna`…) and `discretizacao` as one column per field (`nCelulas`,
  `comprimento`), each cell the list of its groups' values (typing it needs one value per group). A double
  click on another nested object opens it in Table. Rules in `ui/edit/ducts_view.py`.
- **Steady state**: the Flowline XY and ambient charts beside four sections. **Settings**: service line,
  XY mode and line origins, annulus–tubing coupling steps (`acopColAnulPermForte`), production time.
  **Fluids**: the fluid model, PVT file, fluid type and the production fluids (API, GOR, gas density,
  BSW). **Flow model**: *Use the drift-flux model* (`tipoModeloDrift`); on, one slip correlation for every
  flow pattern (`correlacoesPorArranjo`); off, a vertical and a horizontal black-box model and a transition
  angle, applied to every production duct's `correlacaoMR2` after a confirmation with the count.
  **Boundary conditions**: every pressure, temperature and flow rate of the separator, IPRs, gas
  injection, sources and injector in one table, filtered by kind, edited in place or several at once
  (= value, + value, × factor). Every change is one undo step. Rules in `core/steady.py`.
- **Output**: two panes. **Profiles**: the instants of `perfilProducao.tempo` and `perfilServico.tempo`
  from a sampling plan, rows of *From (s)* and *Every (s)*, so the rate can change over time (read back
  from the model, or 600 s proposed for a transient model without one); a preview of the instants and
  *Generate tempo* writes them to one or both; below, the variables of each profile as check lists with
  a filter and *All* / *None*. **Trends**: the `tendP` or `tendS` points in a table (active, label,
  measured length, dt, edited in place), *Add point*, *Spread points…* (N points evenly along the line,
  with the selected point's variables and dt) and *Remove*; the check list beside it sets the variables of
  every selected point at once. Rules in `core/output.py`.
- **Transients**: a tree of only what changes over simulated time (object › variable, with its unit;
  check boxes choose what is drawn, a double click opens the object in Table) beside stacked charts, one
  per unit, the series of that unit together, time axes linked, each carried at its last value to
  `tempoFinal`. Schedules with a `tempo` list and paired keys (`tempoPressaoEstatica` with
  `pressaoEstatica`) are read. Rules in `core/transients.py`.
- **Fluids**: one row per fluid object, edited in place; the fluid options of `configuracaoInicial` (PVT
  file first); where each fluid is used, as the engine reads it. Rules in `core/fluids.py`.
- **Table**, **Text**, **Summary**, **Cross-sections**: Editing at full size (paging, block copy/paste
  from spreadsheets); a JSON editor with line numbers, folding, bracket matching, find/replace and schema
  hover; model and line cards; cross-section drawings with a legend of layers.
- The **bottom panel** (Ctrl+J) shows the model's **Problems**, the **Runs** and the **Log** of a run.

Edits are text splices over the original file, so formatting, key order and number spelling of untouched
content survive a save. Every write declares the revision it was based on.

## Simulation

![Simulation page](docs/screenshots/light-simulation-model.png)

*Simulation: the batch, the status of the runs and their logs.*

One screen: the **Batch** (*Lote*: files, folders, drag and drop), the **Execution status** (state,
elapsed time, details) and the **Logs** of the selected run (1 s tail, filter, autoscroll). The log list
offers `simulacao.log`, `stdout.log`, `stderr.log`, the engine's other `.log` files and its event logs,
`LogEvento.dat` and `EventosExternos.dat`. Without an engine, a banner offers *Set up an engine*.

A run:

1. asks to save unsaved inputs;
2. checks the engine once (`-h` must list `-i -d -o -p`), the JSON, the dependencies (recursively through
   auxiliary JSON) and path collisions; schema warnings never block;
3. queues one job per case × engine (at most *parallelism* at a time; several engines write to sibling
   folders `<base>_<engine id>`);
4. runs in the model's folder, so files it refers to are found, and starts the engine without a shell;
   results are written in place: the files the previous run recorded in its manifest are moved to the
   Recycle Bin (deleted where the drive has none) after confirmation, and nothing else is touched;
5. derives the outcome: failure evidence (`FALHA`, `FATAL`, …) beats exit code 0, a confirmed stop is
   "cancelled", partial results are kept; AP/VFP and network runs whose cases partly failed are
   "completed with N failed cases".

The engine outlives the interface: at the next start a job still running is recognised by its process id
and start time (*started in an earlier session*, which can be stopped); one that ended meanwhile is judged
by the files it left. WSL engines (Windows only) run through `run-wsl.sh`.

## Results

| | |
|---|---|
| ![Trends](docs/screenshots/light-results-trends.png) | ![Profiles](docs/screenshots/light-results-profiles.png) |
| *Trends: a variable over time at a position.* | *Profiles: a variable along the line at an instant.* |

Two tabs: **Current case** (*Caso atual*), the results of the model open in Models, and **Multiple
results** (*Múltiplos resultados*), which takes folders and files to compare cases. Both show **Trends**,
**Profiles**, **pT profiles** (*Perfis pT*), **Steady-state summary**, **Parametric analysis** (*Análise paramétrica*) and **Parametric
profiles** (*Perfis paramétricos*) (views that do not fit beside the tabs fold into a menu at the end), with
**Refresh** and **Refresh automatically** (on by default: a transient run's results appear while it writes
them). Trends keeps different variables per position; Profiles has a time slider marked on the timeline and
a fixed scale over the whole run. Steady-state cases open on the summary, a table of every value in
`resumoPermanente.dat`. A folder of hundreds of files opens in a fraction of a second (only each file's
header is read). Compared cases pair a trend position by its file name, then its label, then its length
(within half a metre); a case without it is named under the chart. `nan` values are gaps, a line cut by a
run still writing is left out, and a trend point at a fractional length (whose header and data the engine
writes to two files, `TENDP-864.dat` and `TENDP-864.175.dat`) is read as one. Right-click a case for TPL/PPL output, written beside the input `.mr3`.

**pT profiles** draws each line's pressure against its temperature (both at the cell centres, else both at
the boundaries) at the instant of the time slider, as Profiles does, production and service on one chart
(service dotted) or stacked. Over them, dashed: a **hydrate curve** from the library (Library › Hydrate,
converted to the profiles' units) and a **constant temperature line** at the temperature typed, named as you
like (by default WAT in English, TCD in Portuguese). The choices are remembered.

**Parametric analysis** shows the cases of a parametric-analysis run and is where such a case opens. A VFP run
(`tipoAP` 1, any `vfp` format) is read from `tabelaGenericaAP.dat` (the swept parameters and the bottomhole
pressure of every case, kgf/cm² absolute) and, when the IMEX or Eclipse temperature table beside it
(`whtsIMEX.imx`, `thtsEclipse.ecp`, or their `new` variants) has one value per case, the wellhead
temperature. A standard run (`tipoAP` 0) is read from `relacaoAP.dat` (each case's parameters),
`sucessoAP.dat` and each case's `resumoPermanente-seqAP-N.dat`, whose columns and "name = value" lines are
its results. The chart draws the chosen **Result** (by default the bottomhole pressure, `P_INI_TUB` in a
standard run) against the **X axis** parameter, one curve per combination of the values checked for the
other parameters. X starts on the liquid rate when it is swept, the next swept parameter draws all its
values (the family of curves) and the others hold their first value. Failed cases (−1e10 in a VFP table,
`falha` in `sucessoAP.dat`) leave a gap and are counted above the chart. **Data** lists every case with its
parameters and results, with CSV export. Rules in `core/parametric.py`.

**Parametric profiles** draws the profiles of a standard run written with profiles (`PERFISP-seqAP-N-T.dat`
and `PERFISG-…`): a profile variable against the length at the chosen line and instant, one curve per case
checked. Beside the chart, **Options** sits over **Cases**, a table of every case with its conditions (the
value of each swept parameter) and whether it ran; check any number of cases to draw them together (each
drawn case shows its curve's colour), sort by any column, **All** / **None** check the cases shown, and
**Only the cases drawn** hides the rest. It starts on the first swept parameter's cases, the others at their
first value. **Data** shows the profile of the case highlighted in the table.
(With `tipoAP` 1 the engine writes no per-case profiles, trends or summaries.)

Every chart has a small toolbar in its top-right corner, shown while the pointer is over the chart (or the
focus is in it): **Fit to window**, **Track values** (a dot on the point of the curve nearest to the pointer,
with its X and Y in the units the axes show), **Markers** (a dot on every point), **Copy image** and **Copy
data** (tab-separated, an X and Y column per curve); the XY view has no Markers, its lines carry symbols of
their own. The same commands are in the chart's right-click menu,
with save image, CSV export, grid, legend, crosshair, log scale and axis units.

Right-click an axis to show it in another unit of the same quantity (length, pressure, temperature, time,
flows, density, viscosity, gradients, power); only tick labels change. Without a unit chosen there, an
axis follows *Preferences › Units*; copies and CSV of the chart are in the units its axes show.

## Parametrization/VFP

![AP / VFP editor](docs/screenshots/light-ap-vfp.png)

*AP / VFP: the parametric-analysis file in sections, a table of sweeps and a check pane.*

Two tabs. **Case generator** (*Gerador de casos*): input, options and output sections, a value grid with a
column inspector (each column a model *Parameter*), a preview and a run row. **AP / VFP**: the
parametric-analysis file (`leituraAP.json`) in three panes: **Sections**, **Edit** with a **Table** of the
sweeps, and **Check** (case count, problems, the file as it will be written); *Use in model* sets `AP` and
`arquivoAP` in one undo step. Steady state only; a banner offers to switch a transient model. Rules in
`app/viewmodels/generator.py` and `core/ap_input.py`.

## Library

![Library page](docs/screenshots/dark-library.png)

*Library: saved profiles, the profile table with the apply buttons, and the chart against the open model.*

Profiles saved as JSON files in a library folder (default `Documents/Marlim3/Biblioteca`; *Change
folder…* and the folder icon), one tab per kind: **Temperature** (ambient temperature, °C, in
`temperatura/`), **Speed** (ambient current speed, m/s, in `velocidade/`) and **Hydrate** (hydrate curves,
in `hidrato/`). Three panes:

- **Library**: the saved profiles (a click opens one), New, Delete;
- **Profile**: a name, the table Y (m) × value (Ctrl+V or *Paste* takes two columns from a spreadsheet),
  Save, and the apply buttons: **Apply to the current model**, **Apply to several models…** (open models
  get an unsaved edit, other files are written in place, with a result per file) and, for temperature,
  **Apply as initial condition** (`temp`, used when `condicaoInicial` is 0);
- **Chart**: the profile and the values the open model's production and service lines would get.

The ducts' Y comes from the geometry: with XY (`modoXY`) the model's own coordinates, otherwise from the
angles with the surface at 0, as the XY chart draws it (*Y reference* switches). Each active duct gets a
value at both ends and at every profile point inside it, merged with its `compInter`, the other series of
`condicoesIniciais` re-interpolated onto the merged positions. Outside the table the end values hold.
Rules in `core/library.py`.

**Hydrate** keeps hydrate envelopes the same way: the saved curves, a name and the table temperature (°C) ×
pressure (kgf/cm²), with the envelope drawn on the right (pressure against temperature). They are not
applied to models: Results › pT profiles draws one over a run's profiles.

## Tools and Preferences

![Preferences](docs/screenshots/light-preferences.png)

*Preferences: sections with cards; engines with a test button.*

**Tools** has one card per tool: the Marlim2 → Marlim3 and FLOWedit → Marlim3 converters (through the
configured Python and `marlim3` package) and TPL/PPL output for one or several cases.

**Preferences** has sections for General (language, theme, font size, density: changes may take a few
seconds to reach every window, as the dialog notes; the `.mr3` association), Engines (up to 10, native or
WSL, each checked as it is typed and with *Test engine*; *Add engines from the engine folder*),
Execution (output folder, parallelism, confirm before replacing results), Python and converters, Legacy
Marlim2 and Saved data. Export and import as JSON from the footer.

**Units** (*Preferences › Units*). The engine reads and writes fixed units (kgf/cm², °C, m, Sm³/d…);
the interface shows them in a unit system: *As the engine* (the default), *SI* (bar, °C, m, m³/d, Sm³/d…)
or *Field* (psi, °F, ft, bbl/d, STB/d, Mscf/d…), and any quantity can take another unit of its own. The
choice reaches every open window at once: the model's tables, the steady-state form, the fluids, the
transient charts, the Library's tables, the results' charts and data tables, the parametric views and the
pT tab's constant temperature. Models and library files stay in the engine's units: what is typed is
converted when it is written, and a value can be typed with its own unit (`10 bar`, `50 °F`, `1.5 psi`),
which wins over the one shown; a unit of another quantity is refused with a message. Numbers always take a
dot for decimals and a comma between list items (`1.5`, `[1, 2]`); `1,5` is not a number. Pressures are
absolute (no gauge units), apart from the gas-lift calibration (`pressaoCalibracao`, kgf/cm² gauge; and
`temperaturaCalibracao`, °C), whose units the interface sets over the engine's schema. A value whose shown
text did not change keeps its stored value exactly. A step (*Add* in the boundary conditions) is converted as a difference: 9 °F
more is 5 °C more. Copies and CSV files of tables and charts are in the units shown, their headers saying
which. A unit chosen on a chart's axis (right-click › unit) is kept for that chart over the unit system.

## Shortcuts

Every menu entry, toolbar button and shortcut comes from one table of commands (`app/commands.py`), so a
command shows the same label, icon and state everywhere. Standard keys follow the platform (⌘ on macOS);
the Windows and Linux keys are:

| Shortcut | Action |
|---|---|
| Ctrl+K / Ctrl+Shift+P | Go to… (palette) / Command palette |
| Ctrl+O / Ctrl+N / Ctrl+Shift+T | Open / New window / Reopen closed tab |
| Ctrl+S / Ctrl+Shift+S / Ctrl+Alt+S / Ctrl+Shift+R | Save / Save as / Save all / Reload |
| Ctrl+W / Ctrl+Shift+M | Close tab / Move to new window |
| Ctrl+Tab, Ctrl+PgDown / Ctrl+Shift+Tab, Ctrl+PgUp | Next / previous tab |
| Ctrl+1 … Ctrl+6 / Ctrl+, | Models, Simulation, Results, Parametrization/VFP, Library, Tools / Preferences |
| F5 / Shift+F5 / Ctrl+Shift+F5 | Run / Stop the current model / Stop all |
| Ctrl+Shift+B / Ctrl+Shift+E | Add to batch / Open results |
| Ctrl+Z / Ctrl+Y (Ctrl+Shift+Z) / Ctrl+Alt+O | Undo / Redo / Sort by the schema |
| Ctrl+B / Ctrl+Alt+B / Ctrl+J | Tree / Contextual help / bottom panel |
| F11 / Ctrl+Q | Full screen / Quit |

F6 and Shift+F6 move the focus between the window's regions; Esc closes the palette, drawers and the
find bar. Every focusable control shows a focus ring and every icon-only button has an accessible name and
a tooltip. A high-contrast theme is used when the system asks for it (*View › Theme › High contrast*).

## Tables

Every table shares the same behaviour (`ui/table_tools.py`): header titles wrap over up to three lines;
right-click the header to show or hide columns, fit them to the width or to the content; read-only tables
copy the selection as TSV with Ctrl+C (and with headers from the header menu); Editing and the case
generator paste cell blocks from Excel or LibreOffice. Choices are remembered per table.

## Logs and unexpected errors

The interface logs to `marlim3-ui.log` in its data folder (Windows `%APPDATA%\Marlim3\Marlim 3\logs`, Linux
`~/.local/share/Marlim3/Marlim 3/logs`, macOS `~/Library/Application Support/Marlim3/Marlim 3/logs`),
rotating at 2 MB with four older copies; `MARLIM3_UI_LOG=DEBUG` gives more detail. An unhandled exception
opens the *Unexpected error* dialog with the traceback, *Copy details* and *Open logs folder*. *Help ›
Copy diagnostic information* gives versions, platform, screen, engines and the log file.

Each start logs how long it took, once the window is ready: the time each phase ended, counted from the
launch of the process (from the start of `main()` where the system does not say when that was: macOS).

```text
start-up: ready in 0.96 s (python 0.11, qt 0.17, services 0.19, splash 0.21, theme 0.21, imports 0.46, window 0.64, model (3 tabs) 0.92; seconds since the launch)
```

*python* is the interpreter and the first imports, *qt* PySide6 and the application object, *services* the
log, preferences and engines, *splash* the splash screen on screen, *theme* the styling, *imports* the
charts and model tabs, *window* the main window shown, then the model of the last session that opens
(*model*, *model (3 tabs)* when the session had more, which open when first shown; its time is logged as
`session: X.mr3 opened in 0.25 s`) and the files given on the command line (*1 file*), and *ready*
the first moment the window can take input. `--smoke-test` prints the same line; the Windows portable build
in CI shows it from the log.

## Code layout

| Package | Role |
|---|---|
| `app/` | Qt without widgets: the `AppContext` composition root, `TaskManager` (background work with progress, cancel and locks), `Workspace` (windows, open documents, recent files), typed `Preferences` with migrations, the command table, services (settings, jobs, batch) and page view-models. |
| `core/` | Pure Python, no Qt: strict JSON parser with spans, revisioned `Document`, editing, schema help, geometry, thermal, ambient, equipment, DAT reader and results service, parametric-analysis results, VFP and standard (`parametric.py`), jobs (queue, staging, WSL), case generator, converters, TPL/PPL, steady-state form rules (`steady.py`), library profiles (`library.py`). |
| `ui/` | Widgets: main window, document tabs, panes (`PaneSplitter`), charts (`PlotView` and its toolbar), one module per page; language and theme changes travel as events (`Retranslatable`, `Themed`). No module keeps mutable state. |
| `ui/shell/` | The window's frame: command bar, status bar, activity, palette, start page, activity bar, case tabs, and the `MainWindow` mixins. |
| `ui/design/`, `ui/components/` | The design system (tokens, chart palette) and reusable widgets; `python -m marlim3_ui.gallery` shows them. |
| `resources/` | Equipment SVGs, interface icons (Lucide, ISC licence), app icon, WSL launcher, converter adapter, translations. |
| `devtools/` | Developer tools (screenshots, mypy ratchet), not bundled. |

## Tests

From this folder (`tools/marlim3_ui`):

```bash
uv sync --group dev
QT_QPA_PLATFORM=offscreen uv run pytest            # all tests (about half an hour); or name files
uvx ruff@0.17.6 check                              # lint
PYTHONPATH=.. uv run --with mypy==2.4.1 mypy --strict -p marlim3_ui.core -p marlim3_ui.app
PYTHONPATH=.. uv run --with mypy==2.4.1 python -m marlim3_ui.devtools.mypy_ratchet
PYTHONPATH=.. uv run --with import-linter==2.17 lint-imports
```

On Linux without a display Qt also needs `libegl1`, `libgl1`, `libxkbcommon0`, `libfontconfig1` and
`libdbus-1-3`. Besides behaviour, the tests check theme contrast (WCAG AA), the chart palette for
colour-vision deficiencies, accessible names and focus rings, the window at 1366×768 and 1280×720, that
no `ui/` class has more than 25 methods and that no module keeps mutable state. `core/` and `app/` pass
`mypy --strict`; `ui/` is checked with a ratchet that fails when its remaining errors grow. import-linter
keeps the layers: `ui` above `app` above `core`, and `core` without Qt.

Screenshots (these in `docs/screenshots` were taken with `--lang en`; `--results` takes a folder written
by an engine run for the Results screens):

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=.. uv run python -m marlim3_ui.devtools.screenshots shots/ --lang en
```

## Builds

A one-folder PyInstaller bundle (`Marlim3-UI/Marlim3-UI.exe` on Windows), built natively:

```bat
cd tools\marlim3_ui
uv sync --group build
uv run --group build pyinstaller packaging/marlim3-ui.spec --noconfirm
```

To ship an engine, put its executable in `dist/Marlim3-UI/engine/` (or set `MARLIM3_ENGINE` when
building): at first start it becomes the default engine. The *Desktop UI portable* workflow
(`.github/workflows/ui-installer.yml`) builds the Windows zip and the Linux tar.gz on `ui-v*` tags, on pull
requests that change the packaging, and by hand (choosing Windows, Linux or both). The executable is signed when
the repository has `WINDOWS_CERT_PFX` and `WINDOWS_CERT_PASSWORD`; otherwise SmartScreen asks once.

The interface has its own version (`version` in this folder's `pyproject.toml`, released as `ui-v*`
tags), shown in About with the repository's version. Its CI stays apart from the engine's: the *Desktop UI*
workflow (`ui.yml`) runs the checks and Linux tests on pull requests that touch the interface or an engine
file it reads, and adds Windows on `ui-v*` tags and manual runs; neither UI workflow has a schedule or runs
on engine releases, and the engine's *Build, Test & Release* skips changes made only to the interface. *Help › Check for updates at startup* is off by
default; when on, it asks the GitHub releases API once per start and downloads nothing.
