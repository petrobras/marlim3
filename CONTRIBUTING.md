[![Apache 2.0][apache-shield]][apache] 

[apache]: https://opensource.org/licenses/Apache-2.0
[apache-shield]: https://img.shields.io/badge/License-Apache_2.0-blue.svg

Thank you for your interest in contributing to the Marlim3 project!

We expect to receive various types of contributions from individuals, research institutions, startups and companies.

In this guide we present how the expected contributions might be proposed.

## Getting started

The recommended first step is to read the project's [README](https://github.com/petrobras/marlim3/blob/main/README.md) for an overview of what this repository contains.

## Asking questions

Please do not open issues to ask questions. Please use the Discussions section accessed through the link that appears in the top menu.

## Before contributing

Before you can contribute to this project, we require you read and agree to the following documents:

* [CODE OF CONDUCT](https://github.com/petrobras/marlim3/blob/main/CODE_OF_CONDUCT.md);
* [CONTRIBUTOR LICENSE AGREEMENT](https://github.com/petrobras/marlim3/blob/main/CONTRIBUTOR_LICENSE_AGREEMENT.md);
* This contributing guide.

It is also very important to know, participate and follow the discussions. Click on the Discussions link that appears in the top menu.

---

## Current scope of contributions

Marlim3 is undergoing a **major architectural refactoring**, and that changes
what is useful to contribute right now.

**Most welcome at the moment:**

| Contribution | Why it helps |
|---|---|
| Reference cases for the regression suite | The refactored engine has to reproduce known-correct results |
| Validation cases for limiting conditions | Analytical or experimental references catch errors regression cannot |
| Bug reports with a reproducible input file | They define what the new architecture must get right |
| Issues labelled [`help wanted`](https://github.com/petrobras/marlim3/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22) | Scoped so they do not collide with the refactoring |
| Documentation fixes | Independent of the engine internals |

**Deferred for now:** large changes to the engine architecture, and fixes to
code the refactoring will replace. A bug report may be accepted and the fix
still deferred — that is not a rejection of the report.

If you are unsure whether something fits, open a Discussion before investing
time in a pull request. Broader contributions will be accepted once the
refactoring settles.

## Ways to contribute

| Contribution | Where to start |
|---|---|
| Report a bug | [Bug report template](.github/ISSUE_TEMPLATE/bug_report.md) |
| Propose a feature | [Feature request template](.github/ISSUE_TEMPLATE/feature_request.md) |
| Improve documentation | [`docs/`](docs) — built with MkDocs |
| Add or fix a model | [`demos/`](demos) and the [model reference](docs/single-branch-model-reference/index.md) |
| Change the simulation engine | [`src/`](src) — C++ and Fortran |
| Change the Python package | [`tools/marlim3/`](tools/marlim3/README.md) |

A good bug report includes the input file, the command or script used, the
`simulacao.log` produced, and what you expected instead. Input files are usually
small enough to paste or attach directly.

## Setting up

See [Getting Started](docs/getting-started.md) for installation, and
[Building from source](docs/getting-started.md#building-from-source) for the
C++/Fortran toolchain.

The short version, for a development clone:

```bash
uv sync --locked --group dev
cmake --preset gcc-release              # or mingw-release on Windows
cmake --build --preset gcc-release -j
MARLIM3_SKIP_BUILD=1 uv sync --locked
```

Dependency changes follow the [public lock workflow](docs/dev-guide/dependencies.md).
GitHub Actions generates the accepted lock through PyPI; Petrobras developers
use a locally configured JFrog mirror through the maintenance helper. Use
`uv run --locked` for normal public development. Do not commit corporate lock URLs.

## Repository layout

| Path | Contents |
|---|---|
| `src/core/` | C++ simulation engine |
| `src/fortran/` | Fortran thermodynamics and flash routines |
| `src/include/` | headers, including generated ones |
| `tools/marlim3/` | Python package — [guide](tools/marlim3/README.md) |
| `tools/marlim3_ui/` | desktop interface, its own uv project — [guide](tools/marlim3_ui/README.md) |
| `tools/regression_tool/` | regression and coverage tooling — [guide](tools/regression_tool/README.md) |
| `tools/tests/` | test suite — [guide](tools/tests/README.md) |
| `demos/` | example models, one folder per case with the PT model, the EN model and auxiliary files |
| `docs/` | MkDocs documentation source |

## Making changes

### Style

The repository ships an [`.editorconfig`](.editorconfig) — use an editor that
honours it. In short: UTF-8, LF line endings, 4-space indentation, no trailing
whitespace, final newline. Python lines up to 127 characters
([`.flake8`](.flake8)).

Portuguese identifiers are widespread in the engine and are being translated
gradually. When you touch existing code, keep the surrounding naming consistent
rather than mixing styles within a file. New user-facing text should be in
English.

### Input keys

The JSON parser is **case-sensitive and does not warn about unrecognised keys**.
A key the parser does not know is silently ignored and the corresponding setting
keeps its default, so a typo produces a plausible-looking result for the wrong
model.

If you add or rename an input key, all of these have to agree:

1. `src/core/JSON_entrada.cpp` — the string literal the parser registers;
2. `src/core/Leitura.cpp` — where the value is read into the data structures;
3. `src/core/validaTipoJson.cpp` — type and business-rule validation;
4. `docs/schemas/branch.pt.json` and `branch.en.json` — the published schema;
5. `tools/marlim3/translations.json` — the PT ↔ EN map, shared with the C++ translator;
6. any demo that uses the key.

Renaming a key is a breaking change. Add the old spelling to the discontinued
list in `validaTipoJson.cpp` so users get an explicit error naming the
replacement, and document it in
[`docs/single-branch-model-reference/migration.md`](docs/single-branch-model-reference/migration.md).

### Tests

Run the suite before opening a pull request:

```bash
uv run pytest tools/tests/ -v
```

Tests that need the compiled engine are marked `simulacao`:

```bash
uv run pytest tools/tests/ -m "not simulacao"   # unit tests only
uv run pytest tools/tests/test_demos_steady_state.py   # demos listed in demos/manifest.json
```

See [tools/tests/README.md](tools/tests/README.md) for details, including how demos are
added to `demos/manifest.json` and how their reference files are updated.

Optional C++ unit tests, for changes to the numerical core:

```bash
cmake -S . -B build -DMARLIM_BUILD_TESTS=ON
cmake --build build --target test_friction_factor
ctest --test-dir build --output-on-failure
```

### What to add alongside a change

| Change | Expected with it |
|---|---|
| Bug fix in the engine | a test that fails before the fix |
| New or changed input key | schema, translations, migration note (see above) |
| New correlation or numerical method | a unit test against the published reference, and the citation in the code |
| New demo | an entry in `tools/tests/test_demos_steady_state.py` |
| Behaviour change in results | note in the pull request whether regression references need regenerating |

The regression suite compares results against previously stored references. It
detects *change*, not *correctness* — a reference generated from wrong output
will happily keep passing. For anything touching physics or numerics, a check
against an external reference (a published correlation, an analytical solution,
experimental data) is worth much more than a regression reference.

### Coding agents

`.github/` holds the material for AI coding agents:

- [`skills/development/`](.github/skills/development/README.md): working on the
  code base (code map, procedures, pitfalls and two scripts), plus short rules per
  folder in `instructions/`;
- [`skills/model-handling/`](.github/skills/model-handling/SKILL.md): building, running and checking
  simulation models, with one reference per topic and the `check_case.py` validator;
- [`agents/`](.github/README-agents.md): agents that plan, build and review a
  complete simulation with the model-handling skill;
- `copilot-instructions.md`: points each task to one of the two skills.

If a change moves or renames something they cite, update them in the same pull
request; `tools/tests/test_dev_skill.py` and `tools/tests/test_model_handling_skill.py`
check that the cited files, links and functions exist.

## Pull requests

Base your branch on `main` and keep pull requests focused on one concern.

**Commit messages** — the repository uses plain imperative subject lines
(`Align parser input keys with the documented schema`), no mandatory prefix. Use
the body to explain *why*, not just *what*; the reasoning is what reviewers and
future readers need.

**Before opening:**

- [ ] tests pass locally
- [ ] `uv run flake8 .` reports no new issues
- [ ] documentation updated if behaviour or input format changed
- [ ] the pull request describes what was verified, and how

CI runs build and test jobs on Linux, Windows and macOS. Draft pull requests
also trigger it, which is a convenient way to get a cross-platform build of your
branch.

**Review.** Explain in the description how you convinced yourself the change is
correct. For numerical changes, that means comparing against something
independent of the code being changed — not only that the existing suite stayed
green.

## Reporting a security issue

Do not open a public issue for a security vulnerability. Use GitHub's private
vulnerability reporting, or contact the maintainers directly.

## Git Workflow

### Basic concepts

Git tracks changes to files through commits. Each commit is a snapshot of the project at a given moment, associated with a message describing what was done.

Essential day-to-day commands:

```bash
git status                        # shows the current state of the repository
git diff                          # shows changes not yet staged
git add file.py                   # adds a file to staging
git add .                         # adds the entire directory to staging
git commit -m "message"           # creates a commit with the staged files
git push                          # sends commits to the remote repository
git pull                          # downloads and integrates commits from remote
git log --oneline                 # summarised commit history
git switch branch-name            # switches branch
git switch -c branch-name         # creates and switches to a new branch
```

### Branches

The project uses a single permanent branch:

- `main`: contains stable, tested code. All changes are integrated directly into `main` via pull requests from short-lived feature branches. **Never commit directly to `main`.**

### Workflow Diagram

```mermaid
flowchart TB
    subgraph Start[Start]
        A[Update your local repository<br/>git pull origin main]
    end

    subgraph Feature[Feature Branch]
        B[Create feature branch<br/>git switch -c feature/feature-name]
        C[Develop and commit<br/>keeping atomicity]
        D[Test locally<br/>uv run pytest tools/tests/ -v]
    end

    subgraph PR[Pull Request]
        E[git push origin feature/...]
        F[Open Pull Request<br/>to main]
        G[Code review<br/>by peers]
        H{Approved?}
        I[Resolve conflicts<br/>and address feedback]
    end

    subgraph Merge[Merge into main]
        J[Code integrated in main]
    end

    subgraph Release[Release]
        K[Release-* label on the PR<br/>bumps _version.py; merge tags vX.Y.Z]
        L[CI/CD: build + tests<br/>on all 3 operating systems]
        M[GitHub Release<br/>with published executables]
    end

    A --> B
    B --> C
    C --> D
    D --> E
    E --> F
    F --> G
    G --> H
    H -->|No| I
    I --> C
    H -->|Yes| J
    J --> K
    K --> L
    L --> M

    style Start fill:#e1f5fe,stroke:#0277bd,stroke-width:2px
    style Feature fill:#f1f8e9,stroke:#558b2f,stroke-width:2px
    style PR fill:#fff3e0,stroke:#ef6c00,stroke-width:2px
    style Merge fill:#fce4ec,stroke:#c2185b,stroke-width:2px
    style Release fill:#f3e5f5,stroke:#7b1fa2,stroke-width:2px
```

### Step-by-step workflow

1. **Update your local repository**: `git pull origin main`
2. **Create a feature branch**: `git switch -c feature/feature-name`
3. **Develop and commit** on your branch (keeping atomicity)
4. **Update documentation** if the change affects behaviour or the input format (see [Updating documentation](#updating-documentation) below)
5. **Test locally**: `uv run pytest tools/tests/ -v`
6. **When ready, push**: `git push origin feature/...`
7. **Open a Pull Request** from `feature/...` to `main`
8. **Wait for review and approval** from peers
9. **After approval**, the branch is merged into `main`

### Updating documentation

Documentation is part of the feature, not an afterthought. A pull request that adds or changes behaviour without updating the relevant docs will be asked to include those updates before merging.

#### What to update

| Change | Documentation to update |
|---|---|
| New input key | Schema files, `tools/marlim3/translations.json`, model reference page |
| Renamed or removed input key | Schema files, translations, migration guide |
| New correlation or model element | Model reference page, citation in code |
| Changed default value or unit | Model reference page, relevant demo comments |
| New command-line option or Python API | `docs/` page covering that interface |
| New demo file | A case folder in `demos/`, an entry in `demos/manifest.json` and its references (see [tools/tests/README.md](tools/tests/README.md)) |

#### Updating schemas when adding or renaming input keys

When you add, rename, or remove an input key, update **all** of the following in the same commit (or the same PR, clearly grouped):

1. **`src/core/JSON_entrada.cpp`** — the string literal registered with the parser.
2. **`src/core/Leitura.cpp`** — where the value is read into the data structures.
3. **`src/core/validaTipoJson.cpp`** — type and business-rule validation; if renaming, add the old spelling to the discontinued list so users get an explicit error message pointing to the replacement.
4. **`docs/schemas/branch.pt.json`** and **`docs/schemas/branch.en.json`** — the published JSON Schema files used by tooling and documentation.
5. **`tools/marlim3/translations.json`** — the PT ↔ EN map shared with the C++ translator.
6. **`docs/single-branch-model-reference/`** — the relevant reference page describing the key, its type, default, unit, and allowed values.
7. **`docs/single-branch-model-reference/migration.md`** — if the key is renamed or removed, document the old name, the new name (or removal), and the version in which it changed.
8. Any **demo file** (`demos/`) that uses the key.

> **Why all at once?** The schema is consumed by the documentation site, by IDE schema validation (e.g. VS Code JSON language server), and by validation scripts. Updating the C++ code without updating the schema leaves users with correct code but incorrect documentation and broken IDE hints — or vice-versa.

#### Schema format quick reference

The schema files follow [JSON Schema draft-07](https://json-schema.org/draft-07/json-schema-validation.html). A typical property entry looks like:

```json
"new_key": {
    "type": "number",
    "description": "Short description in English (branch.en.json) or Portuguese (branch.pt.json).",
    "default": 0.0,
    "minimum": 0.0
}
```

For enumerated values, use `"enum"`:

```json
"layerMeasurementType": {
    "type": "string",
    "enum": [
    "THICKNESS",
    "DIAMETER"
    ],
    "default": "DIAMETER",
    "description": "Layer added-length measurement type (by radial thickness or by diameter from pipe center to the layer outer circumference)."
}
```

#### Building the documentation locally

```bash
uv run mkdocs serve
```

Open `http://127.0.0.1:8000` and navigate to the changed pages to verify rendering before pushing.

### Note on forks

Ideally, feature branches would be created in personal fork repositories and pull requests opened from there to the Petrobras repository. However, this is only possible on personal computers, since Petrobras has blocked pushes to personal repositories. Therefore, on work computers, changes are made directly in the official repository.

### Resolving conflicts

Conflicts occur when two people modify the same lines of a file. Git marks these conflicts and requires manual resolution.

**Detecting conflicts**:
- `git status` will show conflicted files as "both modified"
- `git diff` will show conflicts marked with `<<<<<<<`, `=======`, `>>>>>>>`

**Resolving conflicts**:
1. Open the conflicted file in the editor
2. Look for the conflict markers
3. Edit manually to resolve
4. Remove the conflict markers
5. `git add resolved-file.py`
6. `git commit` (no additional message needed)

**Tips for avoiding conflicts**:
- Sync frequently with `main`: `git pull origin main`
- Break large tasks into smaller ones
- Communicate with the team about areas of code under development
- Keep feature branches short-lived

### Commit atomicity

Each commit should represent a single, cohesive logical change. Avoid commits that mix refactoring, bug fixes, and new features. Atomic commits make it easier to review, track issues, and revert specific changes with `git revert`.

**Bad**:
```
fix: fix bug X and add feature Y and refactor module Z
```

**Good**:
```
fix: fix division by zero in pressure calculation
feat: add support for radial temperature profiles
refactor: extract interpolation logic into its own module
```

### Semantic commit messages

We adopt the [Conventional Commits](https://www.conventionalcommits.org/) standard.

**Structure**:
```
<type>(<optional scope>): <short imperative description>
```

**Common types**:

| Type       | When to use                                                    |
|------------|----------------------------------------------------------------|
| `feat`     | new feature                                                    |
| `fix`      | bug fix                                                        |
| `docs`     | documentation-only changes                                     |
| `refactor` | code change that neither adds a feature nor fixes a bug        |
| `test`     | adding or fixing tests                                         |
| `chore`    | maintenance tasks (CI, dependencies, etc.)                     |
| `perf`     | performance improvement                                        |

**Examples**:
```
feat(solver): add new correlation for pressure gradient
fix(python): fix serialization of profiles with null values
docs: update installation guide with conda requirements
test(motor): add test case for satellite well with gas lift
```

### Pull Requests

All code incorporated into Marlim3 must arrive via a Pull Request to the `main` branch. The PR is the moment for collaborative review.

**Before opening a PR**:
- Make sure tests pass locally (`uv run pytest tools/tests/ -v`)
- Resolve conflicts with the target branch
- Write a clear description of what the PR does and why

**PR best practices**:
- Keep PRs small and focused (ideally fewer than 400 lines)
- Use a descriptive title following the semantic commit standard
- Reference related issues (e.g. "Closes #123")

### Code Review

Code review is an essential practice for maintaining project quality. The goal is to identify bugs, improve clarity, share knowledge, and ensure conformance with standards.

### Issues and Projects

Project planning is done through issues, organised in a Kanban board in the Projects area of the public repository. This provides visibility into planning and facilitates external contributions.

**Issue types**:
- `bug`: something is not working as expected
- `enhancement`: improvement to existing functionality
- `feature`: new functionality
- `documentation`: improvement or addition of documentation

## CI/CD Pipeline (GitHub Actions)

The `.github/workflows/build-test-release.yml` file defines the **Build, Test & Release** pipeline for `Marlim3`. It is triggered in four situations:

| Trigger | What it runs |
|---|---|
| Pull Request to `main` | Python checks + build + tests |
| Push to `main` | Python checks + build + tests |
| `v*` tag (started by `tag-release.yml`) | All of the above + desktop app + GitHub Release + PyPI |
| By hand, on a branch | Python checks + build + tests + desktop app, to check a release before its tag |

### Pipeline stages


```mermaid
flowchart TD
    subgraph Checks[1 · Python Checks]
        A[Lint with flake8<br/>Package import]
    end

    subgraph Build[2 · Native executable build]
        B1[Linux x64<br/>manylinux2014 via Docker]
        B2[Windows x64<br/>MSYS2 / MinGW64]
        B3[macOS ARM64<br/>Homebrew gcc + cmake]
    end

    subgraph Tests[3 · Tests]
        T1[pytest – Linux]
        T2[pytest – Windows]
        T3[pytest – macOS]
    end

    subgraph Desktop[4 · Desktop app<br/>v* tags and runs by hand]
        D1[Portable Linux<br/>PyInstaller]
        D2[Portable Windows<br/>PyInstaller]
    end

    subgraph Release[5 · Release<br/>only on v* tags]
        R1[GitHub Release<br/>with all executables]
        R2[PyPI publication]
        R3[Smoke test<br/>PyPI installation]
    end

    Checks --> Build
    B1 --> T1
    B2 --> T2
    B3 --> T3
    T1 & T2 --> Desktop
    D1 & D2 & T3 --> R1
    R1 --> R2
    R2 --> R3

    style Checks fill:#e3f2fd,stroke:#1565c0
    style Build fill:#f1f8e9,stroke:#558b2f
    style Tests fill:#fff3e0,stroke:#ef6c00
    style Desktop fill:#fce4ec,stroke:#c2185b
    style Release fill:#f3e5f5,stroke:#7b1fa2
```

### Details of each stage

**1. Python checks** — runs on Ubuntu and checks for syntax errors/undefined names with `flake8` and validates the package import.

**2. Native executable build** — compiles the C/Fortran engine in parallel for Linux (inside a `manylinux2014` container for maximum compatibility), Windows (MSYS2/MinGW64), and macOS ARM64 (Homebrew). Each platform produces an artifact with the executable and its SHA-256.

**3. Tests** — each test job downloads the artifact compiled by the previous stage (from the same pipeline run), validates the SHA-256, installs the executable in the Python package, and runs `pytest tools/tests/ -v`. This ensures tests always use the freshly compiled binary.

**4. Desktop app** *(on `v*` tags, and on runs started by hand)* — builds the desktop interface ([`tools/marlim3_ui`](tools/marlim3_ui/README.md)) with PyInstaller for Windows and Linux, through `.github/workflows/ui-build.yml`, and puts in it the engine that the previous stage tested. Each build is started once before it is packed. There is no macOS build: on macOS the interface runs from source. The interface has its own version (`tools/marlim3_ui/pyproject.toml`), checks (`ui.yml`) and releases (`ui-v*` tags, `ui-installer.yml`), without the engine.

**5. Release** *(only on `v*` tags)* — after all tests and both desktop builds pass, automatically creates a **GitHub Release** with the following files attached, where `vX.Y.Z` is the release tag:

| File | Platform |
|---|---|
| `Marlim3-vX.Y.Z-linux-x64` | Engine — Linux x64 |
| `Marlim3-vX.Y.Z-windows-x64.exe` | Engine — Windows x64 |
| `Marlim3-vX.Y.Z-macos-arm64` | Engine — macOS ARM64 |
| `Marlim3-xGUI-vX.Y.Z-linux-x64.tar.gz` | Desktop app with the engine — Linux x64 |
| `Marlim3-xGUI-vX.Y.Z-windows-x64.zip` | Desktop app with the engine — Windows x64 |

Each file comes with a `.sha256` file for integrity verification. `xGUI` (external GUI) marks the desktop application; since the release page sorts assets by name, the engine executables (`Marlim3-vX.Y.Z-*`) are listed before it. The Python package downloads the engine executable of its own version, so the asset names in `tools/marlim3/_download.py` and in the release job must match (checked by `tools/tests/test_download.py`). The Python package is then published to **PyPI** and a smoke test verifies the installation on clean runners.

### Releasing a new version

`_version.py` is the single source of the version: it sets the PyPI package version, the CMake project version and the release URL from which the Python package downloads the engine. A release is made by a maintainer adding **one** label to the pull request before merging it:

| Label | Example |
|---|---|
| `Release-Patch` | 3.10.0 → 3.10.1 |
| `Release-Minor` | 3.10.0 → 3.11.0 |
| `Release-Major` | 3.10.0 → 4.0.0 |

1. On every PR into `main`, `.github/workflows/release-version.yml` keeps `_version.py` in step with the label. The version is computed from `_version.py` on `main` and the existing `v*` tags, so:
   - adding the label commits `chore: set version to X.Y.Z` to the PR branch and comments the version on the PR (pull before pushing again). GitHub holds the CI runs on this bot commit until a maintainer selects **Approve workflows to run** in the merge box;
   - relabelling (e.g. Patch → Minor) replaces the bump instead of adding to it, and removing the label restores the version on `main`;
   - if `main` gets a new release before the PR is merged, the next push to the PR (or *Update branch*) moves the bump forward.
2. The same workflow then runs the **Check _version.py** step, which fails if the version does not fit the labels: a label without the bump, a bump that differs from the label, a version that goes backwards, skips a step or reuses an existing tag.
3. When the PR is merged, `.github/workflows/tag-release.yml` sees a version on `main` without a tag, creates the tag `vX.Y.Z` and starts the release pipeline above on it.

PRs without a `Release-*` label do not create a release. Any change of `_version.py` merged into `main` is released.

The release notes are generated by GitHub from the pull requests merged since the previous tag and grouped by their labels, as set in [`.github/release.yml`](.github/release.yml): a PR goes to the first section whose labels it has (`Release-Major`, `bug`, `enhancement`/`src`/`gui`, `verification`/`demos`, `doc`, `build/workflow`/`refactoring`), unlabelled PRs go to "Other changes", and `duplicate`, `wontfix` and `dev-to-main merge` are left out. Label each PR before merging it. In PRs from forks the bot cannot push, so a maintainer sets `_version.py` by hand to the next version instead of adding the label; the check still validates it.

Do not create `v*` tags by hand. If you do, the tag must match `_version.py`: the pipeline's pre-check fails otherwise, so a mismatched tag cannot publish a release with the wrong version. Never delete a published tag: the next bump would reuse its number, which PyPI rejects.

### Optimisation: skip duplicates

The pipeline uses [`skip-duplicate-actions`](https://github.com/step-security/skip-duplicate-actions) to avoid re-running a workflow when a push to `main` has identical content to a PR that already passed successfully. Tag pushes are never skipped.
