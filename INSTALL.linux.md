# Quant_Data Linux 安装与运行指南 / Linux installation and operation

适用于 Ubuntu 24.04 LTS、具备等价依赖的 Debian/其他 Linux 发行版及远程虚拟机。Linux x86-64 + CPython 3.12 + Rust stable 为本分支的验证目标。
The target of this branch is Linux x86-64 with CPython 3.12 and stable Rust. Other distributions/architectures may work, but have not been established by the current local validation.

## 1. System requirements / 系统依赖

Install Git, Python 3.12 (including venv), a C toolchain, and Rust (stable).
On Ubuntu 24.04, for example:

```bash
sudo apt update
sudo apt install git python3.12 python3.12-venv python3.12-dev build-essential pkg-config curl
```

Rust: install the stable toolchain using the official [Rust installation instructions](https://rustup.rs/). Verify `rustc --version` and `cargo --version` are available in the same shell.
Tkinter is **not required for headless operation**. For the optional desktop launcher on Ubuntu, install `python3-tk` (the package matching your Python installation) and Chrome, Chromium, or Edge. Keep Windows and Linux virtual environments separate; don't copy a Windows `.venv` or Rust `target/` directory into Linux.

## 2. Clone and set up / 克隆与安装

```bash
git clone https://github.com/jzz201413-create/Quant_Data.git
cd Quant_Data
git switch linux
./scripts/setup_linux.sh
```

The setup script creates or reuses `Quant_Data/.venv`, installs the existing Python dependencies and Maturin, builds the Rust bridge in release mode with `Cargo.lock`, verifies the bridge is loaded, and checks installed dependency consistency. It does not need sudo, touch global Python packages or recreate an existing non-Linux environment. If your Python 3.12 binary is named differently, set `PYTHON=python3 ./scripts/setup_linux.sh`.

For NumPy-only installation (e.g. without Rust tooling):

```bash
./scripts/setup_linux.sh --python-only
```

This option skips building the extension. In a fresh environment without `quant_engine` the application uses its NumPy fallback. The Rust-enabled setup is recommended for performance and parity testing.

## 3. Start the dashboard / 启动 Web Dashboard

```bash
./scripts/run_linux.sh
```

This foreground runner does not depend on a desktop, Chromium or Tkinter. To open a graphical app window on a local Linux desktop:

```bash
cd Quant_Data
.venv/bin/python launcher.py
```

On Linux without a display, `launcher.py` also falls back to foreground mode; `launcher.py --headless` explicitly requests that behavior.

By default, the dashboard binds only to `127.0.0.1:8765`. From another computer, use SSH port forwarding:

```bash
ssh -N -L 8765:127.0.0.1:8765 user@your-linux-host
```

Open `http://127.0.0.1:8765/` in your local browser. Do not directly expose this unauthenticated dashboard to the Internet. Ctrl+C (or a service manager's normal stop signal) shuts down the foreground service; no persistent service is installed automatically.
You can pass `--port 8766` to the runner if needed.

## 4. Separate durable data from source code / 数据与代码分离

All default configured storage paths are relative to the application root. On a Linux VM with a durable disk, the existing configuration mechanism supports a separate runtime directory:

```bash
mkdir -p "$HOME/quant-runtime"
cp -n Quant_Data/config.toml "$HOME/quant-runtime/config.toml"
QUANT_DATA_ROOT="$HOME/quant-runtime" ./scripts/run_linux.sh
```

Use the same environment variable for pipeline and CLI jobs. The configuration file must exist in the chosen root (or provide `QUANT_DATA_CONFIG` explicitly); review its data locations and provider before collection. Keep the runtime directory outside the Git tree for large data. Avoid running concurrent writers against a DuckDB database on Windows-shared/network folders. Back up Parquet, database, and registry/run metadata independently of the Git repository.

## 5. Verification / 验证

From the repository root:

```bash
(cd quant_engine && cargo test --locked --all-targets)
(cd Quant_Data && .venv/bin/python -c 'import quant_engine_bridge as b; assert b.RUST_ENGINE_AVAILABLE')
(cd Quant_Data && .venv/bin/python -m pytest -q)
./scripts/smoke_linux.sh
```

The last test launches the actual unmodified dashboard entry point with an isolated runtime directory and verifies its health endpoint. The automated tests use fixtures/synthetic data; they do not establish live third-party market-provider availability or completeness of a user's datasets. For real-data verification, start with a small selected universe and date window and independently audit source coverage before a full-market job.

Windows installation instructions remain in [INSTALL.en.md](INSTALL.en.md) / [INSTALL.zh-CN.md](INSTALL.zh-CN.md).
