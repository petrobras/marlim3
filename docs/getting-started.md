# Getting Started

Installation, usage, and building Marlim3 from source.

- [Installation](#installation)
- [Usage](#usage)
- [Building from source](#building-from-source)

---

## Installation

Choose the option that matches how you intend to use Marlim3.

| You want to… | Use |
|---|---|
| script simulations in Python | [pip package](#install-via-pip) |
| a graphical interface, no Python setup | [desktop application](#desktop-application) |
| run simulations from a terminal | [command-line executable](#command-line-executable) |
| modify Marlim3 itself | [developer setup](#developer-setup) |

### Install via pip

```bash
pip install marlim3
```

On supported platforms, the first package import downloads the matching native
executable from the GitHub Release when it is not already present. No compiler
is required for the published Linux x64, Windows x64, and macOS Apple Silicon
executables.

### Desktop application

Each tagged release provides the desktop application, a graphical interface to
build models, run them and see the results, with the native Marlim3 simulation
engine included:

| Platform | Release asset |
|----------|---------------|
| Windows x64 | `Marlim3-xGUI-vX.Y.Z-windows-x64.zip` |
| Linux x64 | `Marlim3-xGUI-vX.Y.Z-linux-x64.tar.gz` |

Download the matching asset from the GitHub Releases page, where `vX.Y.Z` is
the release tag and `xGUI` stands for external GUI, unpack it and run it. No
Python installation or compiler is required, and nothing is installed. The Linux
application needs glibc 2.35 or newer (Ubuntu 22.04, Debian 12 or later). There
is no macOS build: on macOS, run it from source (see [Usage](#usage)).

See [tools/marlim3_ui/README.md](tools/desktop-app.md) for what the application
does and for its logs.

### Command-line executable

You can also download the native `Marlim3` executable for Linux, Windows, or
macOS from the GitHub Releases page (`Marlim3-vX.Y.Z-linux-x64`,
`Marlim3-vX.Y.Z-windows-x64.exe` or `Marlim3-vX.Y.Z-macos-arm64`). This
smaller standalone executable runs simulations directly from a terminal without
installing the Python package.

### Developer setup

For development, use [uv](https://docs.astral.sh/uv/) to manage the Python
environment and dependencies.

Use uv **0.13.1** and Python **3.12+**. For dependency additions/upgrades or
development inside Petrobras, see [Dependency maintenance](dev-guide/dependencies.md).
That guide explains public lock generation in Actions and installation through a
locally configured JFrog mirror. The commands below use the public PyPI flow.

**Step 1 — Install dependencies and the Python package:**

```bash
uv sync --locked --group dev
```

This creates a `.venv` with Python 3.12+, installs all dev tools (pytest,
flake8, jupyter, etc.), and installs `marlim3` in editable mode. After this step
you can already use `import marlim3` in your scripts:

```bash
uv run --locked python -c "import marlim3; print(marlim3.__version__)"
```

**Step 2 — Build and register the C++/Fortran executable** (required to run
simulations):

See [Building from source](#building-from-source) below. The CMake build
automatically copies the executable into `tools/marlim3/` after each successful build
(via a `POST_BUILD` step), so no manual copy is needed. Then run:

```bash
MARLIM3_SKIP_BUILD=1 uv sync --locked
```

`MARLIM3_SKIP_BUILD=1` skips local CMake compilation. Set
`MARLIM3_SKIP_EXECUTABLE_RESOLUTION=1` only when an import must not resolve or
download the executable.

---

## Usage

### Desktop application

Unpack the archive in a folder of your own and run it from there. Models, results
and simulations stay on the local machine.

**Windows** — unzip `Marlim3-xGUI-vX.Y.Z-windows-x64.zip` and double-click
`Marlim3-UI.exe` in the `Marlim3-UI` folder. If Windows SmartScreen asks, choose
**More info** → **Run anyway**.

**Linux**

```bash
tar -xzf Marlim3-xGUI-vX.Y.Z-linux-x64.tar.gz
./Marlim3-UI/Marlim3-UI
```

At the first start the engine in the `engine` folder becomes the default one.
Others are added in *Preferences › Engines*.

SHA-256 checksum files are published alongside every release asset.

**From source** (any platform, macOS included) — the interface is a separate uv
project. From a local clone:

```bash
cd tools
uv run --project marlim3_ui python -m marlim3_ui
```

### Python package

Use Marlim3 as a Python library in your scripts or notebooks. See
[tools/marlim3/README.md](tools/python-package.md) for the API guide, including the
bilingual interface and a worked example.

**Regression tool.** Marlim3 also includes a regression and native coverage tool
for registering models, running them against the instrumented engine, and
inspecting the execution flow graph and LLVM coverage:

```bash
uv sync --group regression_tool
uv run tools/regression_tool/run.py
```

See [tools/regression_tool/README.md](tools/regression-tool.md) for the toolchain
requirements, local data locations, and the full workflow.

### Command-line executable

Run Marlim3 directly from the terminal using the compiled executable available
in the Releases section on GitHub.

There are four simulation types:

```bash
# 1. Simple production system
./Marlim3 -d output_directory -i input_file

# 2. Simple injection system
./Marlim3 -d output_directory -i input_file -s INJETOR

# 3. Flow network
./Marlim3 -d output_directory -i input_file -s REDE

# 4. Natural convection in cross-section
./Marlim3 -d output_directory -i input_file -s CONVECNAT
```

**Arguments**

| Flag | Meaning |
|---|---|
| `-d directory` | **Output** directory for simulation results |
| `-i file` | Input file name (JSON format) |
| `-s TYPE` | Simulation type: `INJETOR`, `REDE`, or `CONVECNAT` |

> `-d` sets where results are *written*. The input file given with `-i` is
> resolved relative to the current working directory, not to `-d`.

**Platform-specific**

```bash
# Linux/macOS
./Marlim3 -d ./output -i simulation.json -s REDE
```

```powershell
# Windows
Marlim3.exe -d .\output -i simulation.json -s REDE
```

> **Tip:** To export results to the current working directory, use `./`
> (Linux/macOS) or `.\` (Windows) as the directory name.

---

## Building from source

Compilation is only necessary if you need to rebuild the executable from source.

### Requirements

- GCC/G++ >= 10.0 (the sources are built as C++20)
- GFortran >= 10.0
- CMake >= 3.16

### Presets

The project uses [CMake presets](https://github.com/petrobras/marlim3/blob/main/CMakePresets.json):

| Preset | Platform | Description |
|--------|----------|-------------|
| `gcc-release` / `gcc-debug` | Linux / macOS | GCC portable build with GNU runtime linking configured by CMake |
| `mingw-release` / `mingw-debug` | Windows | MinGW portable build with full static linking |
| `clang-release` / `clang-debug` | Linux / macOS | Clang 20 + GFortran portable build |

Release assets are built and tested for Linux x64, Windows x64, and macOS ARM64,
so end users do not need GCC runtime libraries installed.

### Linux

```bash
cmake --preset gcc-release
cmake --build --preset gcc-release -j$(nproc)
```

### macOS (Apple Silicon)

Install Homebrew GCC and CMake before building locally:

```bash
brew install gcc cmake
cmake --preset gcc-release
cmake --build --preset gcc-release -j$(sysctl -n hw.ncpu)
```

### Windows (MSYS2 / UCRT64)

Ensure `g++` and `gfortran` are in your PATH (e.g., via
[MSYS2](https://www.msys2.org/) with the `mingw-w64-ucrt-x86_64-gcc` and
`mingw-w64-ucrt-x86_64-gcc-fortran` packages, built from the UCRT64 shell).
MSYS2 no longer provides `gfortran` for its MINGW64 environment.

```bash
cmake --preset mingw-release
cmake --build --preset mingw-release -j%NUMBER_OF_PROCESSORS%
```

The resulting `build/Marlim3.exe` is fully statically linked and does not
require external DLLs.

### After building

The compiled executable is placed at `build/Marlim3` on Linux and macOS, or
`build/Marlim3.exe` on Windows.

A CMake `POST_BUILD` step automatically copies the executable to `tools/marlim3/`
after each successful build, so the Python package always picks up the latest
binary. No manual copy is needed.

Then activate the package locally, skipping recompilation:

```bash
MARLIM3_SKIP_BUILD=1 uv sync --locked
```

### Optional C++ unit tests

Verification tests for the numerical core are opt-in, so they do not affect the
default build:

```bash
cmake -S . -B build -DMARLIM_BUILD_TESTS=ON
cmake --build build --target test_friction_factor
ctest --test-dir build --output-on-failure
```

### Run the Python test suite

```bash
uv run pytest tools/tests/ -v
```

See [tools/tests/README.md](tools/tests.md) for markers, regression references,
and how to update them.
