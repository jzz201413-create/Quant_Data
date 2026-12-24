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

## 7. Create a One-Click Desktop Shortcut (No CMD Window)

This setup leaves the original `run_dashboard.py` unchanged. PowerShell
creates a separate `launch_quant_data.pyw` launcher and a desktop
shortcut. The launcher starts the original script as a child process,
waits for the local service, and then opens the browser. Service output
is written to `logs/desktop_launcher.log` for troubleshooting.

### 7.1 Create the launcher and shortcut

Run the entire block below in PowerShell:

``` powershell
$Project = "$HOME\Desktop\Quant_Data\Quant_Data"
$PythonW = Join-Path $Project ".venv\Scripts\pythonw.exe"
$Launcher = Join-Path $Project "launch_quant_data.pyw"
$Icon = Join-Path $Project "assets\quant_data.ico"

if (!(Test-Path $PythonW)) { throw "pythonw.exe not found: $PythonW" }
if (!(Test-Path (Join-Path $Project "run_dashboard.py"))) { throw "run_dashboard.py not found." }
if (!(Test-Path $Icon)) { throw "Icon file not found: $Icon" }

$LauncherCode = @'
import os
import socket
import subprocess
import sys
import time
import webbrowser
import tkinter as tk
from tkinter import messagebox

PROJECT = os.path.dirname(os.path.abspath(__file__))
HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"
SCRIPT = os.path.join(PROJECT, "run_dashboard.py")
LOG_DIR = os.path.join(PROJECT, "logs")
LOG_FILE = os.path.join(LOG_DIR, "desktop_launcher.log")


def show_error(message):
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("Quant Data", message)
    root.destroy()


def is_server_ready():
    try:
        with socket.create_connection((HOST, PORT), timeout=0.5):
            return True
    except OSError:
        return False


def main():
    os.makedirs(LOG_DIR, exist_ok=True)

    # If Quant Data is already running, just open its dashboard.
    if is_server_ready():
        webbrowser.open(URL)
        return

    try:
        log = open(LOG_FILE, "a", encoding="utf-8")
        log.write("\n\n--- Quant Data launch ---\n")
        log.flush()

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.Popen(
            [
                sys.executable,
                SCRIPT,
                "--host", HOST,
                "--port", str(PORT),
            ],
            cwd=PROJECT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
    except Exception as exc:
        show_error(f"Could not launch the dashboard:\n{exc}")
        return

    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if is_server_ready():
            webbrowser.open(URL)
            return

        exit_code = process.poll()
        if exit_code is not None:
            break

        time.sleep(0.3)

    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            log_text = f.read()[-5000:]
    except OSError:
        log_text = "No launcher log is available."

    show_error(
        "Dashboard did not start.\n\n"
        f"Log file:\n{LOG_FILE}\n\n"
        f"Recent log output:\n{log_text[-2500:]}"
    )


if __name__ == "__main__":
    main()
'@

Set-Content -Path $Launcher -Value $LauncherCode -Encoding UTF8

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut("$HOME\Desktop\Quant Data.lnk")
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = "`"$Launcher`""
$Shortcut.WorkingDirectory = $Project
$Shortcut.IconLocation = "$Icon,0"
$Shortcut.Description = "Launch Quant Data Dashboard"
$Shortcut.Save()

Write-Host "Created: $HOME\Desktop\Quant Data.lnk"
Write-Host "Launcher: $Launcher"
Write-Host "Original run_dashboard.py was not modified."
```

### 7.2 Launch and troubleshoot

Double-click the **Quant Data** desktop icon. The launcher runs the
original `run_dashboard.py` in the background and opens
`http://127.0.0.1:8765` when the service is ready. No CMD window or
manual IP entry is required.

If the service fails to start, an error dialog displays the log
location:

``` text
Quant_Data/Quant_Data/logs/desktop_launcher.log
```

If the Dashboard is already running, double-clicking the shortcut opens
the existing page instead of starting another instance.

This setup does not modify `run_dashboard.py`. If you move the project
directory, rerun the PowerShell block to update the shortcut.

## 8. Troubleshooting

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
