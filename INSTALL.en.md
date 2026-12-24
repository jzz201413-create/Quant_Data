# Quant_Data Installation Guide (Windows)

This guide explains how to install Quant_Data on Windows and build its
Rust/PyO3 extension. **Compared with a Python-only setup, the Rust
extension requires an additional toolchain setup and a native build.**
Follow the steps in order.

## 1. Requirements

-   Windows 10/11, 64-bit
-   Python **3.12**
-   Rust stable toolchain (installed with rustup)
-   Git
-   Visual Studio Build Tools with the **Desktop development with C++**
    workload. Skip this if a working MSVC C++ build environment is
    already installed.

Check Git and Python:

``` powershell
git --version
py -3.12 --version
```

Install Rust from <https://rustup.rs/>. Download and run
`rustup-init.exe`, then accept the default stable-toolchain
installation. **Reopen PowerShell** and verify:

``` powershell
rustc --version
cargo --version
```

If either command is not recognized, make sure
`%USERPROFILE%\.cargo\bin` is on your PATH, then reopen the terminal.

## 2. Clone the repository

``` powershell
git clone https://github.com/jzz201413-create/Quant_Data.git
cd Quant_Data
```

The repository uses this directory layout:

``` text
Quant_Data/
├── quant_engine/       # Rust crate (Cargo.toml, src/)
└── Quant_Data/         # Python application (requirements.txt, dashboard, etc.)
```

Unless a command explicitly changes directory, run the following
commands from the repository root.

## 3. Create the Python environment and install dependencies

From the repository root:

``` powershell
py -3.12 -m venv .\Quant_Data\.venv
.\Quant_Data\.venv\Scripts\Activate.ps1
python --version
python -m pip install --upgrade pip
python -m pip install -r .\Quant_Data\requirements.txt
```

If PowerShell blocks script execution, allow it for the current terminal
session only:

``` powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\Quant_Data\.venv\Scripts\Activate.ps1
```

The `(.venv)` prefix indicates that the environment is active. The Rust
extension must be installed into this environment; do not accidentally
use system Python or a different virtual environment.

## 4. Install maturin and build the Rust extension

Keep the Python virtual environment activated. From the repository root,
run:

``` powershell
python -m pip install maturin
cd .\quant_engine
maturin develop --release
```

`maturin develop --release` invokes Cargo to compile the Rust extension
and installs the resulting Python module into the currently active
virtual environment. The first build may take longer because Rust crates
need to be downloaded.

### Windows encoding issues

If maturin cannot find pip, reports non-UTF-8 pip output, or raises an
`invalid utf-8 sequence` error, return to the repository root and make
sure the project virtual environment is still active. Set these
variables in the current PowerShell session:

``` powershell
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONLEGACYWINDOWSSTDIO = "0"
```

Then retry:

``` powershell
cd .\quant_engine
maturin develop --release
```

Such errors can be caused by Windows console or path encoding and do not
necessarily indicate a Rust compilation failure.

## 5. Verify the Rust extension

With the virtual environment still active, run:

``` powershell
python -c "import quant_engine; print(quant_engine.__file__)"
```

Then verify the Python bridge:

``` powershell
cd ..\Quant_Data
python -c "import quant_engine_bridge as q; print('RUST_ENGINE_AVAILABLE:', q.RUST_ENGINE_AVAILABLE)"
```

A successful setup should report:

``` text
RUST_ENGINE_AVAILABLE: True
```

If it reports `False`, the Python bridge could not import the Rust
extension. Check that the correct `.venv` is active and that
`maturin develop --release` completed successfully.

## 6. Run the application

From the Python application directory `Quant_Data/Quant_Data/`, run:

``` powershell
python run_dashboard.py
```

If a particular release documents a different entry point, follow that
release's README.

## 7. Troubleshooting

**`py -3.12` cannot find Python**

Make sure Python 3.12 is installed. Run `py --list` to see the versions
detected by the Python Launcher.

**`cargo` or `rustc` is not recognized**

Reopen PowerShell. Check that Rust was installed and
`%USERPROFILE%\.cargo\bin` is on PATH.

**The build reports an MSVC or linker error**

Install the **Desktop development with C++** workload through Visual
Studio Build Tools. Reopen the terminal and retry the build.

**`maturin develop` cannot find pip or the Python environment**

Activate the project's virtual environment first, then install maturin
with `python -m pip install maturin`. Verify the interpreter:

``` powershell
python -c "import sys; print(sys.executable)"
```

It should point to the project's `Quant_Data\.venv\Scripts\python.exe`.

**You changed Rust source code**

Enter `quant_engine/` and rebuild while the project virtual environment
is active:

``` powershell
maturin develop --release
```

## 8. Development environment notes

-   Python dependencies are managed in `Quant_Data/requirements.txt`.
-   Rust dependencies are managed by `quant_engine/Cargo.toml` and
    `Cargo.lock`.
-   Do not commit `.venv/`, Rust `target/`, or other build artifacts.
-   Activate `Quant_Data/.venv` before running Python commands.
-   After changing Rust source code, rebuild and reinstall the extension
    before Python can use the updated code.
