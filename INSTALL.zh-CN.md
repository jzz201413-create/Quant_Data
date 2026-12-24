# Quant_Data 安装指南（Windows）

本文介绍如何在 Windows 上安装 Quant_Data，并编译其 Rust/PyO3
扩展。**Rust 部分比纯 Python
安装多一步工具链配置和本地编译**；请按顺序执行。

## 1. 环境要求

-   Windows 10/11 64-bit
-   Python **3.12**（建议使用官方安装包，并勾选 Add Python to PATH）
-   Rust stable toolchain（通过 rustup 安装）
-   Git
-   Visual Studio Build Tools：安装 **Desktop development with C++**
    工作负载。若本机已有可用的 MSVC C++ 编译环境，可跳过。

检查 Git 和 Python：

``` powershell
git --version
py -3.12 --version
```

安装 Rust：访问 <https://rustup.rs/>，下载并运行
`rustup-init.exe`，按默认选项安装 stable
toolchain。安装完成后，**重新打开 PowerShell**，检查：

``` powershell
rustc --version
cargo --version
```

如果命令无法识别，确认 `%USERPROFILE%\.cargo\bin` 已加入
PATH，然后重新打开终端。

## 2. 获取项目

``` powershell
git clone https://github.com/jzz201413-create/Quant_Data.git
cd Quant_Data
```

项目目录采用以下结构：

``` text
Quant_Data/
├── quant_engine/       # Rust crate（Cargo.toml、src/）
└── Quant_Data/         # Python 应用（requirements.txt、dashboard 等）
```

以下命令默认都从仓库根目录 `Quant_Data/` 开始，除非命令中明确执行了
`cd`。

## 3. 创建 Python 虚拟环境并安装依赖

在仓库根目录执行：

``` powershell
py -3.12 -m venv .\Quant_Data\.venv
.\Quant_Data\.venv\Scripts\Activate.ps1
python --version
python -m pip install --upgrade pip
python -m pip install -r .\Quant_Data\requirements.txt
```

如果 PowerShell 阻止激活脚本，可在当前终端临时执行：

``` powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\Quant_Data\.venv\Scripts\Activate.ps1
```

看到命令行前出现 `(.venv)`，表示虚拟环境已激活。后续 Rust
扩展必须安装到这个 Python 环境中，不要误用系统 Python 或其他虚拟环境。

## 4. 安装 maturin 并编译 Rust 扩展

保持 `(.venv)` 已激活，在仓库根目录执行：

``` powershell
python -m pip install maturin
cd .\quant_engine
maturin develop --release
```

`maturin develop --release` 会调用 Cargo 编译 Rust 扩展，并将生成的
Python 模块安装到当前激活的虚拟环境中。首次编译需要下载 Rust
crates，耗时可能较长。

### Windows 中文路径或编码报错

如果 maturin 报告无法找到 pip、pip 输出不是 UTF-8，或出现
`invalid utf-8 sequence`，先回到仓库根目录并确认虚拟环境仍处于激活状态，然后在当前
PowerShell 会话设置：

``` powershell
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONLEGACYWINDOWSSTDIO = "0"
```

再重新执行：

``` powershell
cd .\quant_engine
maturin develop --release
```

这类报错通常与 Windows 控制台/路径编码有关，不一定意味着 Rust
代码编译失败。

## 5. 验证 Rust 扩展

编译成功后，在虚拟环境仍激活的情况下执行：

``` powershell
python -c "import quant_engine; print(quant_engine.__file__)"
```

再验证 Python 桥接层：

``` powershell
cd ..\Quant_Data
python -c "import quant_engine_bridge as q; print('RUST_ENGINE_AVAILABLE:', q.RUST_ENGINE_AVAILABLE)"
```

正常情况下应输出：

``` text
RUST_ENGINE_AVAILABLE: True
```

如果输出 `False`，说明 Python 桥接层没有成功导入 Rust
扩展。请检查是否在正确的 `.venv` 中安装，以及是否成功运行了
`maturin develop --release`。

## 6. 启动应用

仍在 Python 项目目录 `Quant_Data/Quant_Data/`，执行：

``` powershell
python run_dashboard.py
```

如果项目版本提供其他启动入口，请以该版本 README 中的说明为准。

## 7. 常见问题

**`py -3.12` 找不到 Python**

确认已安装 Python 3.12，并在终端执行 `py --list` 查看 Python Launcher
检测到的版本。

**`cargo` 或 `rustc` 无法识别**

重新打开 PowerShell；检查 Rust 是否安装成功，以及
`%USERPROFILE%\.cargo\bin` 是否在 PATH 中。

**编译时报 MSVC / linker 错误**

安装 Visual Studio Build Tools 的 **Desktop development with C++**
工作负载，完成后重新打开终端再编译。

**`maturin develop` 找不到 pip 或 Python 环境**

先激活项目的 Python 虚拟环境，再运行
`python -m pip install maturin`。确认：

``` powershell
python -c "import sys; print(sys.executable)"
```

路径应指向项目内的 `Quant_Data\.venv\Scripts\python.exe`。

**修改了 Rust 源码**

重新进入 `quant_engine/`，并在项目虚拟环境激活的情况下执行：

``` powershell
maturin develop --release
```

## 8. 开发环境说明

-   Python 依赖由 `Quant_Data/requirements.txt` 管理。
-   Rust 依赖由 `quant_engine/Cargo.toml` 和 `Cargo.lock` 管理。
-   `.venv/`、Rust `target/` 等构建产物不应提交到 Git。
-   日常运行 Python 程序前，先激活 `Quant_Data/.venv`。
-   每次修改 Rust 代码后，需要重新编译并安装扩展，Python
    才会使用新版本。
