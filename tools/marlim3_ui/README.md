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
| ![Start page, dark theme](docs/screenshots/dark-start.png) | ![Branch view of a model, dark theme](docs/screenshots/dark-tramo.png) |
| *Start page: recent files, demos, engine set-up.* | *Branch: XY geometry and ambient conditions beside the tree, the editing table and the contextual help.* |

## Running it

The interface is its own uv project in this folder (`pyproject.toml`, `uv.lock`), separate from the
engine's at the repository root. Run it from `tools/`, so `marlim3_ui` is importable:

```bash
cd tools
uv run --project marlim3_ui python -m marlim3_ui [a.mr3 b.mr3 ...] [--theme system|dark|light] [--lang pt-BR|en]
uv run --project marlim3_ui python -m marlim3_ui --add-to-batch a.mr3 b.mr3
uv run --project marlim3_ui python -m marlim3_ui --smoke-test   # start, print the start-up times, draw a 3D view, quit (checks a build)
```

Portable Windows and Linux builds are produced by CI (see *Builds* below): unzip and run, nothing is
installed. The engine's releases have them with the engine included (`Marlim3-xGUI-v…`). On macOS, run it from source.

## What the interface uses from the engine repository

Only `resources.py` names paths outside this folder (`tests/test_ui_engine_contract.py` checks them and
fails when one is renamed upstream):

| What | From the repository | Why |
|---|---|---|
| `ENGINE_FILES` | `docs/schemas/branch.{pt,en}.json`, `docs/schemas/leituraAP.pt.json` | the editor's forms and the parametric-analysis editor |
| | `_version.py` | the repository's version, written in TPL/PPL headers and shown in About |
| | `tools/marlim3/_output_headers.py`, `tools/marlim3/_conversores/_conversor_marlim3_tplppl.py` | the TPL/PPL converter, loaded from source |
| | `tools/marlim3/translations.json` | models written with English keys |
| `ENGINE_DIRS` | `demos/` | *File › Demos*, shipped beside the executable with the interface's own (`resources/demos`) |
| `ENGINE_BINARY_DIR` | `tools/marlim3` | an engine built in the repository, offered in *Preferences › Engines* |

The Marlim2 and FLOWedit imports run in a separately configured Python with the `marlim3` package
installed (`resources/convert_adapter.py`), not inside the interface. Everything else here belongs to the
interface: the project at the repository root knows nothing of it.

## The window

A slim bar on the left switches pages: **Models** (*Modelos*), **Simulation** (*Simulação*),
**Results** (*Resultados*), **Parametrization/VFP** (*Parametrização/VFP*), **Library** (*Biblioteca*),
**Tools** (*Ferramentas*) and, at the bottom, the **Preferences** (*Preferências*) dialog. The open models
show as tabs on a line of their own on every page except Tools; on the other pages they behave as in Models
(× or a middle click closes one, right-click gives the same menu) and a click makes that model the active one.
With no room for the whole names they lose the extension, then the middle: `mo…01` for `model01.mr3`.

The **command bar** holds **Back** (*Voltar*, Alt+Left), which returns to the tab shown before (a view of the
model, another model, another page or a tab inside one: its tooltip says which); Open, Save, Undo and Redo; two
indicators of the open model, each a menu to change it: **Transient / Steady state**
(`configuracaoInicial.transiente`; Transient adds a minimal `tempo` object when the model has none) and **Black
oil / Table / Compositional** (`modeloFluidoTabelaFlash`, `modeloFluidoComposicional`); the path of the
selection; the engine menu; **Run ▾** (check for errors, add to batch, TPL/PPL, open results, engine) and Stop;
the status of the current model (with its log, results and folder a click away); search and the command palette;
and a folder icon that opens the model's folder (where TPL/PPL output is written, beside the `.mr3`): the same
command as *Model › Show in folder* (*Mostrar na pasta*).

The **status bar** shows state only: the problem count, what is running (a click opens **Activity**, with
progress and a stop button per task), the cursor position in Text and the engine. Notices appear as
toasts; errors as a banner, over the window or over the model they are about, which goes once what it tells is
put right (*Models › Errors*).

The **command palette** (Ctrl+K) searches open tabs, recent files, commands and the model's JSON paths;
Ctrl+Shift+P opens it on commands, `/` or `@` searches paths. Matching is fuzzy and ignores case and
accents.

Other behaviour:

- Opening a file that is already open focuses its tab, in whichever window. Dragging a tab off the tab bar
  moves it to a new window with its undo history.
- Only one instance runs per user: launching again (or opening a `.mr3` from the file manager) opens the
  files in the running window (`--new-instance` opts out), also when several files opened together start the
  program several times. The last session's tabs reopen at start: the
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
  *Dutos*, *Seções*, *Fluidos*, *Transientes*, *Saída*, *Resumo*, *Texto*) the first time it is shown, which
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
- Unsaved models are drafted every minute; after a crash, the next start offers to open the drafts, discard them or
  decide later. Drafts of a model that can't be read (a network drive not connected, a model erased) stay for
  90 days, or until discarded in the message that names them.
  AP, VFP and library files have no drafts. Saving warns before writing invalid JSON, over a read-only file or
  over a file another program changed (models, AP and VFP files); a file deleted outside the app keeps its tab
  marked unsaved.
- Every pane resizes and hides from the chevron in its header; a hidden pane leaves a small round button
  to bring it back. The **▥** button lists the panes of the current view. Sizes are remembered.
- With no model open, the Models page lists the recent files (pinnable), the demos and the engine set-up.
  Dropped models open as tabs; dropped folders go to Results.
- The window fits 1280×720 (minimum 1024×640).

## Models

Each model opens in its own tab on **Branch** (*Tramo*): the well, the flowline and the riser. The views sit in the
row under the open models: **Branch**, **Steady state** (*Permanente*), **Ducts** (*Dutos*), **Cross-sections**
(*Seções transversais*), **Fluids** (*Fluidos*), **Transients** (*Transientes*), **Output** (*Saída*), **Summary**
(*Resumo*), **Table** (*Tabela*) and **Text** (*Texto*), then ▥ and ⋯ (sort by the schema,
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

- **Branch**: on the left the **XY** chart (projections, colouring, cell boundaries, PNG/SVG export) over
  the **Environmental conditions and walls** chart, with check boxes for the production and service lines and,
  in them, for the **well** and the **line** outside it (cut where *Summary* cuts them; *Well* is off when
  nothing in the model tells where it is); on the right the **Tree** (*Árvore*) and **Editing**
  (*Edição*) side by side, with the **Contextual help** (*Ajuda Contextual*) below. A click on an XY symbol
  selects it in Tree and Editing; a double click opens equipment in Editing and a duct in **Ducts**, at its
  row. Below 1200 px the two columns become tabs.
- The XY toolbar's **trend points** toggle (two small chart cards, production blue and solid, service
  amber and dashed) draws each active `tendP` / `tendS` point on its line, at the cell the engine
  records; hovering shows its label, measured length, dt and variables, a click selects it.
- **Editing** shows units beside names (every table of the interface has its values' units in its headers), the
  label of the item an id refers to (`3 · Cement`), **values
  equal to the schema default in italic** (the tooltip says so) and **values the schema rejects in bold
  red**, with a warning icon and the schema's message in the tooltip (the fluid options of Fluids mark their
  labels the same way). Nothing stops a run: the engine is still the judge. Right-click › *Restore default
  value* writes the default.
- **Ducts**: `dutosProducao` (or `dutosServico`, picked with *Production line* / *Service line*) in Editing's
  table, beside the Branch XY and ambient charts, which follow every edit. A row over the table, not over the charts, holds the line's
  **start** (`xProdInicio`/`yProdInicio`, or `xServInicio`/`yServInicio`), editable when the geometry comes
  from XY coordinates (`modoXY`), the only mode that reads it, and, on the service line, **Service line on**
  (`linhaGas`): off, its ducts are neither drawn nor simulated. A read-only **Length** column follows
  the coordinates (`xCoor`/`yCoor`) or the angle: the length the XY draws, from the coordinates in XY mode
  or the sum of the discretization's cells. **Expand nested objects** shows `condicoesIniciais` as one column
  per member (`tempExterna`, `velExterna`…) and `discretizacao` as one column per field (`nCelulas`,
  `comprimento`), each cell the list of its groups' values (typing it needs one value per group). A double
  click on another nested object opens it in Table. A right click on cells of `temp`, `tempExterna` or `velExterna` (or
  of the whole `condicoesIniciais`) offers the temperature and speed tables saved in Library: the ducts selected, and
  only them, take the values, by their elevation, as one undo step. Rules in `ui/edit/ducts_view.py`.
- **Steady state**: the Branch XY and ambient charts beside five sections. **Geometry**: service line
  (`linhaGas`), XY mode (`modoXY`) and, in XY mode, the line origins. **Selected settings**: annulus–tubing
  coupling steps (`acopColAnulPermForte`), production time (`Formacao.TempoProducao`).
  **Fluids**: the fluid model, PVT file, fluid type and the production fluids (API, GOR, gas density,
  BSW). **Flow model**: *Use the drift-flux model* (`tipoModeloDrift`); on, one slip correlation for every
  flow pattern (`correlacoesPorArranjo`); off, a vertical and a horizontal black-box model and a transition
  angle, applied to every production duct's `correlacaoMR2` after a confirmation with the count. Model
  *51 · TUFFP UM 2026* needs TUFFP's own library, which does not come with Marlim3 (beside the engine's
  executable, or named by `MARLIM3_TUFFP_LIB`), as a note under the model says.
  **Boundary conditions**: every pressure, temperature and flow rate of the separator, IPRs, gas
  injection, sources and injector in one table, filtered by kind, edited in place or several at once
  (= value, + value, × factor). Every change is one undo step. On a transient model a banner says that most
  of these settings apply to steady-state runs only, with *Switch to steady state*. Rules in `core/steady.py`.
- **Output**: two panes. **Profiles**: the instants of `perfilProducao.tempo` and `perfilServico.tempo`
  from a sampling plan, rows of *From* and *Every*, so the rate can change over time (read back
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
  from spreadsheets, through the columns on the screen: a hidden one is skipped); a JSON editor with line numbers, folding, bracket matching, find/replace and schema
  hover; model and line cards, with the length and volume of the well and the production line, and of the
  service line and the annulus. The ducts in the well (formation or thermal coupling) say where it ends; the
  wellhead valve (`master1`, or `master2` on the service line) parts the line only when no duct tells, and a
  warning says when it is more than 100 m from that end; cross-section drawings with a legend of layers.
- The **bottom panel** (Ctrl+J) shows the model's **Problems** (its syntax, what the schema rejects, the
  geometry, ids that repeat or lead nowhere, implausible values, and files it names that are missing or cannot be
  read), the **Runs** and the **Log** of a run. A large model (some 90 ducts or more) is checked in the
  background, once the edits pause: until then the list stays as it was (`ui/problems.py`).

Edits are text splices over the original file, so formatting, key order and number spelling of untouched
content survive a save. Every write declares the revision it was based on.

### New models and equipment

![Adding a pump](docs/screenshots/light-equipment.png)

- **New model…** (*Novo modelo…*, Ctrl+N, also on the start page) writes a complete model, ready for a steady-state
  run, from a few numbers: a **producer well** with a short jumper, a **flowline and riser**, or a **gathering network**
  of equal wells and the line to the platform, in a folder of its own with a file per branch. The numbers start with
  ordinary values, are shown in the units chosen and take others when typed (`6 in`, `200 bar`). Nothing is ever
  written over. Rules in `core/templates.py`.
- **Add equipment…** (*Adicionar equipamento…*, Ctrl+Shift+A, the ⊕ of Tree and its right-click menu) has a form for
  each kind: IPR, liquid, gas and mass sources, gas-lift valve, ESP, displacement pump, pressure increase, valve,
  wellhead valve, surface choke, separator, gas injection and pig. It asks for the position on the line (the middle
  of the duct selected, to start with, and says which duct it falls in), the main values and a table of what changes
  over time (one row: a constant); an ESP has its curve, which takes the columns of a spreadsheet with Ctrl+V. The
  identifier is given; the other properties keep the engine's defaults, to be changed in Editing. What the model
  cannot take now is off and says why (one separator only; the gas-lift valve needs the service line on). Rules in
  `core/equipment_forms.py`. **Add key (schema)…**, in the right-click menu, still reaches every property.

### Going on from a saved state

![Going on from a saved state](docs/screenshots/light-continue.png)

A transient run saves the whole state of the line at its end, and at the instants typed in *Output › Save the state
at* (`tempo.gravaMomento`). **Continue from a saved state…** (*Continuar de um estado salvo…*, in *Model*, and in the
right-click menu of a case in Results) lists those the last run left, takes any other `.snp` file, asks for how long
to go on, and writes a new model beside the first one, with a copy of the state. The first model and its results stay
as they are.

- The engine starts the clock of such a run at zero and plays the schedules of the model from their beginning. The
  new model has them **moved** by the instant of the state: each starts with the value it had then, and the changes
  still to come, the instants of the profiles and the pigs not launched yet keep their place. What follows is the
  same as in a run that never stopped (checked with the engine in `tests/test_ui_real_engine.py`).
- Results › Trends draws it from that instant on, after the earlier run, however many times it went on (*Options ›
  Time of the whole simulation*; off, every run starts at zero).
- A state is refused when a **pig** was on its way (the file does not say which one, and the engine reads the data of
  none), or when it has another number of cells than the model. The engine cannot go on from the state of a
  **network**. Rules in `core/restart.py`.

### Comparing models

![What changed between two models, and what it did](docs/screenshots/light-compare.png)

**Compare models…** (*Comparar modelos…*, in *Model*, and in the right-click menu of a case in Results) lists what is not
the same in two models, open or not, in either language: the section, the item, the property and both values, in the
units shown. A double click opens the model at that place.

- The items of a list are paired by their identifier or by what they hold, whichever gives fewer differences: a duct put
  in the middle of the line is one item more, not a change in every duct after it. A property written in one model only,
  with the default of the schema, is no difference.
- Under it are the results of the last runs of both, with the difference: the numbers of the steady-state summary and,
  for transient runs, the last value of each trend. It says when a model changed after its run.
- *Export CSV…* saves both tables. A model with unsaved changes is compared as it is in its tab. Rules in
  `core/model_diff.py` and `core/case_diff.py`.

### Networks

![Network view](docs/screenshots/light-network.png)

A network model (`sistema` `REDE`, or a file with `Arquivos` and `Conexao`) opens on **Network** (*Rede*), with
**Table** and **Text** beside it; the timeline, the regime and the kind of fluid belong to its branches and are
off. *File › Demos › gatheringNetwork* is one: two simple wells, each with a short 6" ID jumper to the gathering
point, and an 8" ID tieback to the platform (`resources/demos/`, the interface's own).

- **Diagram**: a card per branch (well or line, length, inner diameter) and the way the flow goes. After a run each
  card has its oil and water rates and its pressures; a branch the engine left out of the network is **red**, with
  the engine's reason in the tooltip. A line above says whether the network converged, which branches were left
  out and whether the network or a branch changed since. Double click (or Enter) opens the branch in a tab
  of its own, as any model.
- **Editing it**: drag from the circle at a branch's end to another branch to connect them; Delete removes what is
  selected (the files stay in the folder); **Add branch** (*Adicionar tramo*) takes files that exist, copies
  the branch selected or makes a new one from a template (**New branch…**, *Novo tramo…*): a well that ends where the
  branch selected starts, or a line that starts where it ends. New branches flow into the one selected. Both sides of a
  connection (`coletores`, `afluentes`) and the indices of the others are kept right, and every edit is one undo
  step. Branches can be moved by hand: their places go in `layout`, which the engine does not read; **Rearrange**
  (*Reorganizar diagrama*) removes them.
- **Checks**, in the diagram and in Errors: files that are missing or are not a branch model, connections written on
  one side only or to a branch that does not exist, a flow that comes back to a branch (refused while connecting,
  too), a branch that ends where the next one does not start (the engine takes the ducts of a network from their
  coordinates), a branch nothing feeds, and `Conexao` with a different length from `Arquivos`.
- The engine reads a network's own keys **only in Portuguese** (its branches may have either): a network with
  English keys says so, with a button that converts it.
- **Running** it asks to save the open branches too and takes every branch's file to the run.
- **Results** have one case per branch, with its name, in every view; the 3D view of a branch that flows into another
  ends there, with no platform or separator. **TPL/PPL output** writes a file per branch.

The rates of a branch are those of the next to last row of its profile: in the last one, and in the steady-state
summary of the branch, the engine converts the flow to standard conditions with the fluid of the branch it flows
into. Rules in `core/network.py`, templates in `core/templates.py`.

### Errors

An error bar goes by itself once what it tells is put right: the text is valid JSON again, the next edit is
accepted, the file is saved, or opens, a path that led nowhere is changed, the settings are applied. A run that
did not start (a file the model names is missing, the engine is not where it was, the results folder is in use)
is checked again in the background after each change, saved or not, when the settings change, when another run
ends and when you come back from another program; the bar then says what is left, or goes. The message of a run
that failed goes when the model is changed and saved, or runs again.

**Check for errors** (*Verificar erros*, F7: in Run ▾, in the menu *Model*, over Problems and in the bars of
runs) checks everything again: it lists what is wrong in the model's bar, which shortens as each error is
corrected, or clears the message when nothing is. What only the engine finds needs a new run to be confirmed.
Rules in `app/blocked_runs.py` and `ui/document_parts.py` (`TabMessages`).

## Simulation

![Simulation page](docs/screenshots/light-simulation-log.png)

*Simulation: the batch, the status of the runs and the engine's log, as a report.*

One screen: the **Batch** (*Lote*: files, folders with the models in them, drag and drop), the **Execution status** (state,
elapsed time, details) and the **Logs** of the selected run (1 s tail, filter, autoscroll). The log list
offers `simulacao.log`, `stdout.log`, `stderr.log`, the engine's other `.log` files and its event logs,
`LogEvento.dat` and `EventosExternos.dat`. Without an engine, a banner offers *Set up an engine*.

The engine writes `simulacao.log` as JSON; it shows as a report, here and in the bottom panel: how the run ended,
its failures and warnings (a repeated one once, with its count) and the steps it completed. A property of the
model the engine names is a link to its place in Text. **Show the JSON** (*Mostrar o JSON*) gives the file as
written. The engine's own messages are in Portuguese. Rules in `core/run_log.py`.

That file also says whether the run succeeded; the other logs are searched for a failure, without the names of
the model and its folders (`core/results.py`, `judge`). The history keeps the last 500 finished runs; the results
stay in their folders.

A run:

1. asks to save unsaved inputs, the AP or VFP file of the model included; with *Don't ask again: always save and run*
   it saves them from then on without asking (*Preferences › Execution* turns the question back on). Results go to a folder named after the case: beside the model, inside the
   relative folder set in *Preferences › Execution* (from the model's folder), or, with an absolute one, inside
   `<folder>/<model's folder name>`, so that no model writes over another's results;
2. checks the engine once (`-h` must list `-i -d -o -p`), the JSON, the dependencies (recursively through
   auxiliary JSON) and path collisions; a case with something wrong is left out, and the bar says why; schema
   warnings never block;
3. queues one job per case × engine (at most *parallelism* at a time; several engines write to sibling
   folders `<base>_<engine id>`);
4. runs in the model's folder, so files it refers to are found, and starts the engine without a shell;
   results are written in place: the files the previous run recorded in its manifest are moved to the
   Recycle Bin (deleted where the drive has none) after a confirmation that names them, and nothing else is
   touched; in a folder without that record, only files with the engine's own names go;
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
**Profiles**, **pT profiles** (*Perfis pT*), **3D**, **Cooldown** (*Resfriamento*), **Steady-state summary**, **Parametric analysis** (*Análise
paramétrica*) and **Parametric profiles** (*Perfis paramétricos*) (views that do not fit beside the tabs fold into
a menu at the end), with **Refresh** and **Refresh automatically** (on by default: a transient run's results appear
while it writes them). Trends keeps different variables per position; Profiles has a time slider marked on the
timeline and a fixed scale over the whole run. The chart follows the slider while it moves (dragged or held with an arrow
key), and the curves only take each instant's data: the axes, the legend and any zoom stay. Profiles, pT profiles
and 3D read each profile file once and keep its numbers in memory until the file changes (1,000 instants of
100 cells and ten variables: about a second, 12 MB): moving the slider reads nothing, and going back to the
view, **Refresh** and a run writing on read only the files that are new or changed. Past 256 MB of numbers
(about 800 MB of files), the instants shown longest ago are read again when shown. Steady-state cases open on
the summary, a table of every value in `resumoPermanente.dat`. A folder of hundreds of trend files opens in a
fraction of a second (only each file's header is read). The unit beside a time slider (s, min, h or d) is the same in
Profiles, pT profiles, 3D and Cooldown, for the instants written there and the ticks of their timeline, and it is kept;
until one is chosen it is that of the units in use, with hours for seconds in Cooldown. The time axis of Trends has its own, by a right click on it. Compared cases pair a trend position by its file
name, then its label, then its length (within half a metre); a case without it is named under the chart.
`nan` values are gaps, a line cut by a run still writing is left out, and a trend point at a fractional length (whose header and data the engine
writes to two files, `TENDP-864.dat` and `TENDP-864.175.dat`) is read as one. Right-click a case for TPL/PPL output, written beside the input `.mr3`.

A row cut or with another number of columns than the header is left out, and the line above the chart says how many
were and in which file (with `correlacaoBB` in `perfilProducao` the engine writes one column more than the header:
no row fits). A refresh, by hand, by itself or after a run, keeps the cases unticked and the position chosen, and
looks at the cases in subfolders too.

A chart that draws the flow pattern (the engine's *Phase pattern indicator*, model key `arra`) has its legend
underneath, in the images of the chart too: the criterion that gave the numbers as the title (**Barnea**,
simplified or complete, for the drift model and every transient run; else the correlation of the ducts,
**Gomez**, **TUFFP**…), then what each number means beside a drawing of the pattern. The same number means
different things under different criteria, so cases and lines that mix them get one list per numbering, with
the cases and the lengths it holds for. The criterion is the run's own, kept in its manifest; without that
record the legend reads the model found, and says when it was changed after the run. For the correlations 0 to
15 engine 3.10.3 writes 1 in every cell whatever the pattern: the legend says that it is not recorded. Rules
in `core/flow_patterns.py`.

**pT profiles** draws each line's pressure against its temperature (both at the cell centres, else both at
the boundaries) at the instant of the time slider, as Profiles does, production and service on one chart
(service dotted) or stacked. The pressure axis keeps a fixed scale over the whole run (on by default, apart
from the one of Profiles). Over them, dashed: a **hydrate curve** from the library (Library › Hydrate,
converted to the profiles' units) and a **constant temperature line** at the temperature typed, named as you
like (by default WAT in English, TCD in Portuguese). The choices are remembered.

**Measured data…** (*Dados medidos…*, over the charts of Trends and Profiles) compares the simulation with the field:

![Measured data on the trends](docs/screenshots/light-measured.png)

- The window takes a table pasted from a spreadsheet, typed, or of a CSV file: tabs, semicolons or commas, decimals
  with a dot or a comma, units in the header. The first column is the time or **dates** (with the one that is the
  instant 0 of the simulation), or, in Profiles, the length from the start of the line. Each other column is a
  measurement: its variable, unit and trend point are proposed from its title. A column of a profile may have an
  instant; with none, it is compared at the one shown (a steady state).
- The points go on the chart in the colour of the curve they are compared with, and a table under it gives, for each
  case, the **mean error** (simulated less measured), the absolute, RMS, largest and relative errors, and how many
  points were within what was simulated. The check box hides the points; a double click draws the curve they belong to.
- They are kept beside the model, in `<model>.measured.json`, so every run of it is compared with them: change a
  `correction` factor, run, and read the new errors. A model that goes on from a saved state uses the data of the
  first one, on the clock of the whole simulation. With several cases checked, each is compared with all the data.
  Rules in `core/measured.py`.

**Calculated variables** are in the variable lists of Trends and Profiles, marked with **ƒ**: they are drawn, put in
the data table and saved to CSV as the ones the engine wrote.

- **Hydrate subcooling** (*Subresfriamento de hidrato*) comes with the interface: the temperature of the hydrate
  envelope at the pressure of the point, less the temperature of the point. In a pT profile it is the horizontal
  distance to the envelope: positive inside it, where hydrates can form. It uses the hydrate curve chosen in
  *Options*, the same one pT profiles draws. At a pressure outside the curve the temperature of its nearest end is used,
  and the view says so. **Lowest subcooling** (*Menor subresfriamento*, −50 °C at first), below the curve in *Options*, is
  the least it shows, so that places far from the envelope do not flatten the chart. The engine's own `subResfria` has
  the opposite sign and the envelope of the model.
- **Mixture density** (*Massa específica da mistura*) comes with it too: the densities of the liquid and of the gas, each
  by the volume it takes in the pipe (`hol`, `rhol` and `rhog` have to be recorded). It is the engine's own `rhoMix`, for the
  runs and the trends that did not record that one.
- The others that come with it, each in the lists of the results that have its outputs:

  | | |
  |---|---|
  | **Mixture velocity** | `usg + usl`, m/s |
  | **Gas-liquid slip velocity** | `ug − ul`, m/s; blank where one of the phases is not there (the engine writes 0 for its velocity) |
  | **Erosional velocity ratio** | The velocity of the mixture over the erosional velocity of API RP 14E, `C / √ρ` in ft/s and lb/ft³, with the no-slip density: over 1 is over the limit. **Erosional constant C** is in *Options*, 100 at first |
  | **Total pressure gradient** | The hydrostatic and the friction terms (`hidro`, `fric`), kgf/cm²/km; the acceleration is not in them |
  | **Friction share of the gradient** | The friction term over the two, in absolute values, % |
  | **Fluid-ambient temperature difference** | The profiles only: the trends do not have the ambient temperature |
  | **Temperature margin to WAT** | The temperature less the **Wax appearance temperature** of *Options*, 30 °C at first: negative where wax can form. It is apart from the constant line of pT profiles |
  | **Gas-liquid ratio, standard** | Free and dissolved gas over dead oil and water, Sm³/Sm³ |

  The line above the chart says the C and the wax appearance temperature in use.
- **Calculated variables…** (*Variáveis calculadas…*, in *Options*) opens the window to write others: a name, a unit and an
  expression over the variables of the results, between brackets, such as
  `([Gas superficial velocity] + [Liquid superficial velocity]) * 3.6`. A double click on a variable of the open results
  inserts it; the names work in Portuguese and English, whatever the language of the run. There are `+ - * / ^`,
  comparisons, and `abs`, `sqrt`, `exp`, `ln`, `log10`, `sin`, `cos`, `tan`, `min`, `max`, `where(condition, a, b)` and
  `hydrate_temperature(pressure)`, and the numbers of *Options* are `wax_temperature` and `erosional_c`. Pressures are taken in kgf/cm² and temperatures in °C, the others in the units of
  the file, whatever units are shown. A variable at the boundaries used with one at the cell centres is averaged to
  the centres. A calculation is in the lists only of results with all its variables.

They are kept in `calculos.json`, in the library folder, so a library shared by a team shares them. Rules in
`core/calculated.py`.

![3D view of a subsea well, its flowline and its riser](docs/screenshots/dark-results-3d.png)

*3D: the production line at an instant, with the flow pattern of each stretch drawn inside the pipe.*

**3D** draws the production line through the ground and the sea, and inside it the flow pattern of each stretch as
its shape: the long bubbles of a slug flow, small bubbles, gas over the liquid (stratified), a film of liquid on the
wall (annular or churn), one colour where a single phase flows. The liquid holdup shapes them (the length of the long
bubbles, the level of the liquid). Where the run did not record the pattern, or its profile does not have it (`arra`
of `perfilProducao`), the pipe is hatched, in the tint of its holdup. The legend of the charts is under the picture.

- Two sliders set the scales. **Diameter : length** (*Diâmetro : comprimento*) is how many times larger the diameter
  is drawn than the lengths are: at 1×, the true proportion, a line kilometres long would be a hair. **X : Y** is how
  many times taller the line is drawn than it is wide: 1:1 is its true shape. Both start with a ratio that suits the
  line, and the button beside each goes back to it; a ratio chosen stays for the next cases. The picture says both.
- **Overview**, **Well**, **Flowline** and **Riser** go there. Drag to turn, with the right button (or Shift) to
  move; the wheel comes closer to the pointer; a double click on the pipe goes there, and off it back to everything.
  With the keyboard: arrows, Shift and arrows, + and −, Home, Space (plays).
- The labels give the pressure and the temperature at the ends of the line, at the wellhead, at the choke and at the
  trend positions with a label; the pointer over the pipe reads the length, the pattern, the holdup, the pressure,
  the temperature, the inner diameter and the superficial velocities there. All in the units shown.
- A transient run has a time slider and a button that plays it, at a chosen speed or the whole run in 20 seconds. Only
  recorded instants are shown, nothing in between.
- **Show** (*Mostrar*) has a box for each thing around the line: the **production unit** (*Unidade de produção*,
  hidden at first), the **water** (*Água*), the **formation** (*Formação*) and the **equipment** (*Equipamentos*).
- **Active equipment** (*Equipamentos ativos*) lists each piece of equipment of the model with what it does at the
  instant shown and a dot in its colour; a click goes there. The pointer over it says the same.
- **Rock of the formation** (*Rocha da formação*) starts with *Automatic*: each formation of the well is a layer at its
  depth, drawn as the rock (sandstone, carbonate, salt or shale) whose usual thermal conductivity and density are the
  nearest to its `condutividade` and `massaEspecifica` (rules in `core/lithology.py`); sandstone where the model gives
  none. Under the list are the properties read. Any of the four rocks can be chosen instead, for the whole
  ground.
- **Save image** (*Salvar imagem*) writes the view with its labels and legend, in twice the size of the screen.

The whole line is drawn in one plane, that of the model, through the ducts as they are; a corner only has a short
bend, inside it. A change of diameter is a cone with a steel collar. With `linhaGas`, the annulus is drawn around the
tubing, from the wellhead down to where the service line ends, with the diameters of its section; the gas line on the
sea bed is not drawn. The line, its diameters, the well (the ducts in the
formation, or up to `master1` when no duct tells) and the sea (ducts with `ambienteExterno` 1) come from the model of the results; without
the model, or when its line no longer has the length of the profile, the lengths and elevations of the profile give
the line, and the view says so.

What the equipment and the gas of the annulus do at an instant:

| Drawn | What it says |
|---|---|
| Blue arrow heads in the annulus | The gas, from the velocity (else the rate) of the service profile: the way it goes, and farther apart and faster where it is faster. None where it stands still, as below the last gas-lift valve that takes it. |
| **Pressure-calibrated gas-lift valve** (`tipoValvula` 1): a pocket on the side of the tubing, cut open | **Open**: blue, its plug lifted, with the gas going in through the port and up the tubing as bubbles. **Closed**: dark, its plug across the port, and no gas. Grey: not known. |
| **Orifice** (`tipoValvula` 0) and **Venturi** (2): a small block on the wall of the tubing with a passage, straight in an orifice and with a throat in a Venturi; it has no plug, as nothing in it moves | The same colours: **blue**, with the gas going through; **dark**, with a bar across the passage, when no gas passes. |
| Other valves and chokes: two cones that meet | **Green**: open. **Red**: closed. **Orange**: partly open, with the opening in its label. |
| Pump, heater, source | Blue (red-orange for heat, the colour of its fluid for a source) when on, grey when off. |
| Reservoir, separator, pig traps | Where they are. |
| **Pig**: a pink body with two cups, that points to where it goes | Where it is, while it travels. Its label and the list give the length (≈); before the launch and after the arrival only the list has it. |

![The three types of gas-lift valve in the 3D view, open and closed](docs/screenshots/dark-results-3d-valves.png)

*The three types of gas-lift valve: open (above) and closed (below).*

The engine writes no state for a gas-lift valve. It passes no gas through one while the pressure of the tubing is not
below that of the annulus, so the state comes from the two profiles: an orifice or a Venturi is open when the annulus
has the higher pressure; a calibrated valve (`tipoValvula` 1) must also show gas leaving the annulus there, since its
bellows can keep it closed. This needs `perfilServico`; without it the state is not known, and the view says so. The
instants of the two profiles can differ: the nearest one of the service line is used, and the picture says its time.
The engine moves a pig and does not write its position either (`docs/pig-position/instruction.md` says how it could), so the position shown is an **estimate**: from the launcher,
at `tempo`, the pig goes at the velocity of the mixture (the gas and liquid superficial velocities of the profiles,
interpolated in time) to the receiver. The view says so, with the longest time between two profiles during the trip:
it is as good as the profiles are frequent. In a shutdown with a 4.9 km trip, against the position inside the engine,
profiles 1,000 s apart gave an error of 100 m on average and 260 m at most; 6,000 s apart, kilometres. With a gap (`folgaArea`)
the pig goes slower than shown. Rules in `core/pigs.py`.
The other equipment follows its schedule in the model (`abertura`, `frequencia`, `vazaoGas`…), in straight lines between
its rows, as in the engine. Equipment is drawn larger than it is, and a few diameters aside when it would cover
another. What is on the gas line outside the well (`chokeInj`, `gasInj`) is in the list only.

The look of the rocks, the relief of the sea bed, the platform and the movement of the flow are illustrative: the
movement follows the direction of the flow and how fast an instant is beside the fastest one of the run, not the real
velocity, and it can be left out. The scene is drawn with OpenGL 3.3, off the screen; without it, after the program
closed while it used it, or with **Simple drawing** (*Desenho simples*), it is drawn in plain shapes. Rules in
`core/flow_scene.py` and `core/fittings.py`; the drawing is in `ui/scene3d/`.

![Cooldown time of a shutdown](docs/screenshots/light-cooldown.png)

*Cooldown: when the line enters the hydrate envelope after the choke closes, and where.*

**Cooldown** (*Resfriamento*) gives the cooldown time of a shutdown: the time from the well shut in until hydrates can
form in the production line. It works with the profiles of a transient run and with the hydrate curve of the library
chosen beside the map (the same one of pT profiles and of the subcooling).

- It starts when the last valve of the line, the surface choke (`chokeSup`), is **fully closed**. When the choke never
  closes, the valve before it is used (`valvula`, `master1`). **Start** lists the closings found, and *Another
  instant…* takes one typed.
- It ends when the first section **that counts** is inside the envelope. A section counts when its liquid holdup is at least
  the **Liquid fraction limit** (*Limite da fração de líquido*, 0.1 at first), and also when it is dry with liquid downstream, a pocket of gas
  closed in. A dry section with only gas ahead of it, such as a drained riser, does not count. The two conditions are
  looked at together, at each instant. The time with the wet sections only is given too when it is another.
- **Margin** (*Margem*) keeps a distance from the envelope: with 3 °C, a section is taken as inside while it is still
  3 °C hotter than it.
- The map has the length across and the time up. Its colours tell what each section is: in the envelope,
  red with the liquid fraction above the limit, orange with it above the limit downstream only, and yellow with it
  below the limit there too; outside the envelope, avocado green above the limit and green below it. The pointer
  reads the conditions of each point.
- **Add profiles** (*Adicionar perfis*) opens the model and asks it for a profile every half an hour, or less, from the
  shut-in on, with pressure, temperature, holdup and BSW, beside those it already asks for. It is one step to undo; run
  the model again to use them. Between two profiles the line is taken to change in a straight line, and the view says
  so when those around the answer are more than an hour apart.

What to keep in mind: the engine keeps the first section of the line at the temperature of its inlet, so that one never
cools; and hydrates need water, so the view says when the liquid has none (zero BSW). In a network, each branch is seen
on its own: a branch whose valves are all in the others takes a typed instant. Rules in `core/cooldown.py`.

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
with save image, CSV export, grid, legend, crosshair, log scale and axis units. Every CSV file, of charts and of
tables, has `;` between cells and points as decimals, as the engine's files, in UTF-8 with the mark that Excel needs
for accents.

**Look of the charts** (*Preferences › Charts*, *Preferências › Gráficos*). The palette of the curves, their width and the
grid, for every chart at once, with an example beside:

| | |
|---|---|
| **Marlim 3** | The default: six colours that stay apart for people with a colour-vision deficiency |
| **Petrobras** | The colours of the company: greens, yellows, blues and neutrals |
| **Vivid** (*Viva*) | Strong colours, for slides |
| **Muted** (*Suave*) | Soft colours, for reports |
| **Greyscale** (*Tons de cinza*) | For printing without colour: three shades, then the dashes tell the curves apart |
| **Custom** (*Personalizada*) | Six colours of your own, starting from the palette in use; the ones hard to see on the background are named |

Each palette has a set for the light and another for the dark theme. Where a colour would be hard to see on the
background, such as the yellow of Petrobras on white, the set has it darker or lighter. Past the last colour the
curves change dash and marker. The flow patterns, the 3D view and the cooldown map keep their colours, which have a meaning.

![Look of the charts in Preferences](docs/screenshots/light-preferences-charts.png)

Right-click an axis to show it in another unit of the same quantity (length, pressure, temperature, time,
flows, density, viscosity, gradients, power); only tick labels change. Without a unit chosen there, an
axis follows *Preferences › Units*; copies and CSV of the chart are in the units its axes show.

## Parametrization/VFP

![VFP editor](docs/screenshots/light-vfp.png)

*VFP: the options, the table of values and the check of the file.*

Three tabs:

- **Case generator** (*Gerador de casos*): input, options and output sections, a value grid with a column
  inspector (each column a model *Parameter*), a preview and a run row. Values are shown and typed in the
  units chosen (each column's header says which, and `10 bar` names its own), searched for in the model as its
  tables show them, and named so in the cases (`%v1`) and the preview; the cases written and the saved
  configuration (`estudo_*.json`) are in the engine's units. A column that sets keys of different quantities
  has no unit: its values are the engine's. The files that the base names (PVT table, snapshot, mesh, AP
  file, `leituraAP.json` when none is named) aren't copied: each case names them from its own folder
  (`core/file_refs.py`). All names and the files of the folder are checked before anything is written: when
  the folder has some of the cases, the program offers another folder, or to replace the earlier study (only the
  files that its `study-manifest.json` lists, which go to the Recycle Bin). Above 500 cases it asks first, with the
  number of files and their size.
- **AP**: a parametric-analysis file (`leituraAP.json`) in five panes: **General** (`tipoAP`, `vfp`,
  `combinacao`, `imprimePerfil`, `nthread`), **Sections** (unticking one takes it out of the file, ticking it
  again brings its values back), **Edit** (the section chosen), a **Table** of every sweep side by side, and
  **Check** (case count, problems, the file as it will be written).
- **VFP**: the same file for VFP tables, always with `tipoAP` 1 and every combination: **Options** (`vfp`, the
  format, with the files the engine writes for it; `nthread`; the artificial lift quantity, one of gas rate and
  ESP frequency; the sources), the **Table** (liquid rate, separator pressure, GOR, BSW and the lift, one
  column each) and **Check**.

A model's file opens in the tab of its kind (`tipoAP` 1 in VFP, 0 in AP), and the other tab says where it is.
*Use in model* sets `AP` and `arquivoAP`, and `paralelizaAP` when `nthread` is above 1 (the engine counts it
only then), in one undo step. Steady state only; a banner offers to switch a transient model.

A cell of these tabs takes a series as well as a value: `10, 20, 30`, `start:end:step` (`10:30:10` is 10, 20,
30) or `start::end::multiplier` (`1::1000::10` is 1, 10, 100, 1000), mixed as needed and with a unit of their
own at the end (`10:50:10 psi`). In the generator a series fills the rows down. Rules in
`app/viewmodels/generator.py` and `core/ap_input.py`.

## Library

![Library page](docs/screenshots/dark-library.png)

*Library: saved profiles, the profile table with the apply buttons, and the chart against the open model.*

Profiles saved as JSON files in a library folder (default `Documents/Marlim3/Biblioteca`; *Change
folder…* and the folder icon), one tab per kind: **Temperature** (ambient temperature, °C, in
`temperatura/`), **Speed** (ambient current speed, m/s, in `velocidade/`) and **Hydrate** (hydrate curves,
in `hidrato/`). Three panes:

- **Library**: the saved profiles (a click opens one), New, Delete. A profile typed and not saved is asked about
  before another takes its place and when the window closes;
- **Profile**: a name, the table Y (m) × value (Ctrl+V or *Paste* takes two columns from a spreadsheet, or one,
  into the column of the cell selected, or the one still empty; all of their rows or none), Save (a cell that is no number is marked in red and has to be corrected first), and the apply buttons: **Apply to the current model**, **Apply to several models…** (open models
  get an unsaved edit, other files are written in place, with a result per file) and, for temperature,
  **Apply as initial condition** (`temp`, used when `condicaoInicial` is 0). **Apply to** chooses the whole line, the
  well only (with the annulus) or the subsea part only, parted where Summary parts the lines, each duct by its middle; a
  line where nothing tells the well is left out, and the page says so;
- **Chart**: the profile and the values the open model's production and service lines would get.

The ducts' Y comes from the geometry: with XY (`modoXY`) the model's own coordinates, otherwise from the
angles with the surface at 0, as the XY chart draws it (*Y reference* switches). Each active duct gets a
value at both ends and at every profile point inside it, merged with its `compInter`, the other series of
`condicoesIniciais` re-interpolated onto the merged positions. Outside the table the end values hold.
Rules in `core/library.py`.

**Hydrate** keeps hydrate envelopes the same way: the saved curves, a name and the table temperature (°C) ×
pressure (kgf/cm²), with the envelope drawn on the right (pressure against temperature). They are not
applied to models: Results › pT profiles draws one over a run's profiles, and the hydrate subcooling of Trends and
Profiles is worked out from it.

## Tools and Preferences

![Preferences](docs/screenshots/light-preferences.png)

*Preferences: sections with cards; engines with a test button.*

**Tools** has one card per tool: the Marlim2 → Marlim3 and FLOWedit → Marlim3 converters (through the
configured Python and `marlim3` package) and TPL/PPL output for one or several cases.

**Preferences** has sections for General (language, theme, font size, density: changes may take a few
seconds to reach every window, as the dialog notes; the `.mr3` association, never offered
  and with a warning: it may not work, on Windows 11 above all), Engines (up to 10, native or
WSL, each checked as it is typed and with *Test engine*; *Add engines from the engine folder*),
Execution (output folder, parallelism, confirm before replacing results), Python and converters, Legacy
Marlim2 and Saved data. Export and import as JSON from the footer.

**Units** (*Preferences › Units*). The engine reads and writes fixed units (kgf/cm², °C, m, Sm³/d…);
the interface shows them in a unit system: *As the engine* (the default), *SI* (bar, °C, m, m³/d, Sm³/d…)
or *Field* (psi, °F, ft, bbl/d, STB/d, Mscf/d…), and any quantity can take another unit of its own. The
choice reaches every open window at once: the model's tables, the steady-state form, the fluids, the
cross-sections, the output, the transient charts, the case generator and the AP and VFP tables, the
Library's tables, the results' charts and data tables, the parametric views and the pT tab's constant
temperature. Models, AP files, study configurations and library files stay in the engine's units: what is
typed is converted when it is written, and a value can be typed with its own unit (`10 bar`, `50 °F`, `1.5 psi`),
which wins over the one shown; a unit of another quantity is refused with a message. Numbers always take a
dot for decimals and a comma or a space between list items (`1.5`, `1, 2`); a typed `1,5` is refused with the
reason, since it could be one value or two. A cell pasted from a spreadsheet into the AP and VFP tables or the
Library is one value, so there `10,5` and `1.234,5` are read as 10.5 and 1234.5; `1.234` alone is 1.234, unless
another cell of its column shows that the dot groups thousands. Number boxes (*Xref*, the angle, the constant
temperature) take both marks (`core/numbers.py`). Pressures are
absolute (no gauge units), apart from the gas-lift calibration (`pressaoCalibracao`, kgf/cm² gauge). Diameters,
thicknesses and roughness have a unit of their own (inches in *Field*, where lengths are in feet), and an
efficiency stays in %. The interface corrects the units the engine's schemas have wrong (the gas-lift
calibration's) or leave out (the diameters of `secaoTransversal`, `tendS`, `master2.tempo`…): the list is
`UNIT_FIXES` in `core/schema.py`. A value whose shown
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
| Ctrl+N / Ctrl+O / Ctrl+Shift+T | New model / Open / Reopen closed tab |
| Ctrl+Shift+N | New window |
| Ctrl+Shift+A | Add equipment |
| Ctrl+S / Ctrl+Shift+S / Ctrl+Alt+S / Ctrl+Shift+R | Save / Save as / Save all / Reload |
| Ctrl+W / Ctrl+Shift+M | Close tab / Move to new window |
| Ctrl+Tab, Ctrl+PgDown / Ctrl+Shift+Tab, Ctrl+PgUp | Next / previous tab |
| Ctrl+1 … Ctrl+6 / Ctrl+, | Models, Simulation, Results, Parametrization/VFP, Library, Tools / Preferences |
| Alt+Left | Back to the tab shown before |
| F5 / Shift+F5 / Ctrl+Shift+F5 | Run / Stop the current model / Stop all |
| F7 | Check for errors |
| Ctrl+Shift+B / Ctrl+Shift+E | Add to batch / Open results |
| Ctrl+Z / Ctrl+Y (Ctrl+Shift+Z) / Ctrl+Alt+O | Undo / Redo / Sort by the schema |

While the AP or VFP tab is shown, Undo, Redo, Save and Save as act on its file; elsewhere, on the open model.
| Ctrl+B / Ctrl+Alt+B / Ctrl+J | Tree / Contextual help / bottom panel |
| F11 / Ctrl+Q | Full screen / Quit |

F6 and Shift+F6 move the focus between the window's regions; Esc closes the palette, drawers and the
find bar. Every focusable control shows a focus ring and every icon-only button has an accessible name and
a tooltip. A high-contrast theme is used when the system asks for it (*View › Theme › High contrast*).

## Tables

Every table shares the same behaviour (`ui/table_tools.py`): header titles wrap over up to three lines;
right-click the header to show or hide columns, fit them to the width or to the content; read-only tables
copy the selection as TSV with Ctrl+C (and with headers from the header menu). Every table that is edited pastes
with Ctrl+V, from another cell or from Excel or LibreOffice (`ui/cell_paste.py`): **one value goes into every cell
selected**, after a confirmation with the count; a block that fits the cells selected a whole number of times is
repeated over them, else it goes in once, from the first of them on. In a table whose rows are selected whole, the
value goes into the column of the last cell clicked. Choices are remembered per table.

## Logs and unexpected errors

The interface logs to `marlim3-ui.log` in its data folder (Windows `%APPDATA%\Marlim3\Marlim 3\logs`, Linux
`~/.local/share/Marlim3/Marlim 3/logs`, macOS `~/Library/Application Support/Marlim3/Marlim 3/logs`),
rotating at 2 MB with four older copies; `MARLIM3_UI_LOG=DEBUG` gives more detail. An unhandled exception
opens the *Unexpected error* dialog with the traceback, *Copy details* and *Open logs folder*; an error that
repeats is counted there, and does not open the dialog again after it is closed. *Help › Copy diagnostic
information* gives versions, platform, screen, engines and the log file.

A crash that Python can't catch (in Qt or in a graphics driver) leaves a `marlim3-ui-crash-*.txt` in the same
folder, with what each thread was doing; the next start says so. The last five are kept.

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
| `app/` | Qt without widgets: the `AppContext` composition root, `TaskManager` (background work with progress, cancel and locks), `Workspace` (windows, open documents, recent files), typed `Preferences` with migrations, the command table, services (settings, jobs, batch, the runs that did not start) and page view-models. |
| `core/` | Pure Python, no Qt: strict JSON parser with spans, revisioned `Document`, editing, schema help, geometry, thermal, ambient, equipment, DAT reader and results service, parametric-analysis results, VFP and standard (`parametric.py`), jobs (queue, staging, WSL), the engine's log as a report (`run_log.py`), case generator, converters, TPL/PPL, steady-state form rules (`steady.py`), networks (`network.py`), models from templates (`templates.py`), the forms of equipment (`equipment_forms.py`), library profiles (`library.py`), flow pattern numbers and their criteria (`flow_patterns.py`), the model behind a case of results (`case_model.py`), the line and its flow as the 3D view draws them (`flow_scene.py`), what the equipment on it does at an instant (`fittings.py`), the rock that stands for a formation (`lithology.py`). |
| `ui/` | Widgets: main window, document tabs, panes (`PaneSplitter`), charts (`PlotView` and its toolbar), one module per page; language and theme changes travel as events (`Retranslatable`, `Themed`); a text that only follows the language is set with `say(widget, setText="key")` (`ui/live.py`), and `tests/test_ui_language_all.py` looks for texts left in the other language. A label or tooltip with a text of a file or of the model goes through `plain()` or `plain_tip()` (`ui/widgets.py`): Qt would read `<…>` in it as HTML. No module keeps mutable state. |
| `ui/shell/` | The window's frame: command bar, status bar, activity, palette, start page, activity bar, case tabs, and the `MainWindow` mixins. |
| `ui/scene3d/` | The 3D view of Results: the camera, the scenery, the drawing with OpenGL and the simple one, the labels, the widget with the picture and its controls. |
| `ui/design/`, `ui/components/` | The design system (tokens, chart palette) and reusable widgets; `python -m marlim3_ui.gallery` shows them. |
| `resources/` | The demo network, equipment SVGs, interface icons (Lucide, ISC licence), app icon, WSL launcher, converter adapter, translations. |
| `devtools/` | Developer tools (screenshots, mypy ratchet), not bundled. |

## Tests

From this folder (`tools/marlim3_ui`):

```bash
uv sync --group dev
QT_QPA_PLATFORM=offscreen uv run pytest            # all tests (about five minutes); or name files
uvx ruff@0.17.6 check                              # lint
PYTHONPATH=.. uv run --with mypy==2.4.1 mypy --strict -p marlim3_ui.core -p marlim3_ui.app
PYTHONPATH=.. uv run --with mypy==2.4.1 python -m marlim3_ui.devtools.mypy_ratchet
PYTHONPATH=.. uv run --with import-linter==2.17 lint-imports
```

On Linux without a display Qt also needs `libegl1`, `libgl1`, `libxkbcommon0`, `libfontconfig1` and
`libdbus-1-3`. The tests of the drawing with OpenGL are left out where there is none: `xvfb-run -a uv run pytest`
(with `xvfb`, `xauth` and `libgl1-mesa-dri`) runs them too. With `MARLIM3_TEST_ENGINE=<path of an engine built from
this repository>`, `tests/test_ui_real_engine.py` runs three demos as the interface does and compares them with their
`reference/`. Besides behaviour, the tests check theme contrast (WCAG AA), the chart palette for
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
(`.github/workflows/ui-installer.yml`, whose jobs are in `ui-build.yml`) builds the Windows zip and the Linux tar.gz **on demand only** (*Actions ›
Desktop UI portable › Run workflow*, choosing the branch and Windows, Linux or both); no pull request, push, tag or
schedule starts it. The executable is signed when
the repository has `WINDOWS_CERT_PFX` and `WINDOWS_CERT_PASSWORD`; otherwise SmartScreen asks once.

A build has a `licenses` folder beside the executable: this repository's licence, those of the packages in the build
(taken from the installed ones, listed in `THIRD-PARTY.txt`), Python's, the icons', and the LGPL and GPL texts for Qt
and PySide6, whose packages bring none (`packaging/licenses`). *Ajuda › Sobre* names them and opens the folder. A
dependency without a licence text stops the build (`devtools/licenses.py`).

The interface has its own version (`version` in this folder's `pyproject.toml`, released as `ui-v*`
tags), shown in About with the repository's version. Its CI stays apart from the engine's: the *Desktop UI*
workflow (`ui.yml`) runs the checks, the tests on Linux and Windows, and three demos with the real engine **for a
release** (a `ui-v*` tag) and by hand on any branch, not on pull requests: run it by hand before merging a change to
the interface or to an engine file it reads. The actions of these workflows are pinned by commit, and the engine's
*Build, Test & Release* skips changes made only to the interface.

An engine release (a `v*` tag, *Build, Test & Release*) also builds both archives, **with the engine it has just
tested** in the `engine` folder, and publishes them as `Marlim3-xGUI-v<engine version>-windows-x64.zip` and
`Marlim3-xGUI-v<engine version>-linux-x64.tar.gz`: a failed build of the interface stops that release. Run by hand on a
branch, the same workflow makes both archives and publishes nothing, which checks a release before its tag.

To release the interface:

1. set `version` in `pyproject.toml` and push the tag `ui-v<version>`, which starts *Desktop UI*;
2. when it passes, run *Desktop UI portable* on that tag with both platforms: it puts the two archives, with their
   SHA-256, in a GitHub release, which is what the update check looks for (never marked *Latest*: that one is the
   engine's).

*Help › Check for updates at startup* is off by
default; when on, it asks the GitHub releases API once per start and downloads nothing.
