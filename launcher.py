from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

URL = "http://127.0.0.1:8765"
STARTUP_TIMEOUT_SECONDS = 45
POLL_INTERVAL_SECONDS = 0.5


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).resolve().parent
    else:
        folder = Path(__file__).resolve().parent
    if (folder / "run_dashboard.py").is_file():
        return folder
    raise FileNotFoundError(
        "未找到 run_dashboard.py。请确认 Quant_Data.exe 位于项目根目录，"
        "且旁边保留 run_dashboard.py。"
    )


def healthy() -> bool:
    try:
        request = urllib.request.Request(
            URL + "/api/health",
            headers={"User-Agent": "Quant_Data-Launcher"},
        )
        with urllib.request.urlopen(request, timeout=1.5) as response:
            return response.status == 200
    except Exception:
        return False


def read_log_tail(log_path: Path, max_chars: int = 6000) -> str:
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace")
        return content[-max_chars:].strip() or "（日志文件为空）"
    except Exception as exc:
        return f"无法读取启动日志：{exc}"


def find_browser() -> Path | None:
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for candidate in candidates:
        path = Path(candidate)
        if candidate and path.is_file():
            return path
    return None


def launch_and_monitor_window(root: Path) -> None:
    browser = find_browser()
    if browser is None:
        raise RuntimeError(
            "没有找到 Microsoft Edge 或 Google Chrome，无法创建可跟踪的独立应用窗口。"
            "请安装其中一个浏览器后重试。"
        )

    # 独立用户数据目录确保此窗口拥有独立的 Chromium 主进程，
    # 避免命令被已有浏览器实例接管，导致无法判断窗口何时关闭。
    profile = root / "Logs" / "Quant_Data_Browser_Profile"
    profile.mkdir(parents=True, exist_ok=True)

    command = [
        str(browser),
        f"--app={URL}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
    ]

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    browser_process = subprocess.Popen(
        command,
        cwd=str(root),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )

    # 独立 Chromium 实例正常情况下会一直存活到应用窗口关闭。
    # 等待它退出，才能准确触发本次启动的 Dashboard 服务清理。
    while browser_process.poll() is None:
        time.sleep(POLL_INTERVAL_SECONDS)


def stop_process_tree(process: subprocess.Popen | None, log_path: Path) -> None:
    """Terminate the server process and all descendants started by this launcher."""
    if process is None or process.poll() is not None:
        return

    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        with log_path.open("a", encoding="utf-8") as log:
            log.write(
                f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] "
                f"taskkill server tree PID={process.pid}, "
                f"exit={result.returncode}\n"
            )
            if result.stdout:
                log.write(result.stdout)
            if result.stderr:
                log.write(result.stderr)
    except Exception as exc:
        try:
            with log_path.open("a", encoding="utf-8") as log:
                log.write(f"\nFailed to stop server process tree: {exc}\n")
        except Exception:
            pass


def show_error(title: str, message: str) -> None:
    ui = tk.Tk()
    ui.withdraw()
    messagebox.showerror(title, message)
    ui.destroy()


def main() -> None:
    server_process: subprocess.Popen | None = None
    log_file = None
    root: Path | None = None
    log_path: Path | None = None
    owns_server = False
    error_message: str | None = None

    try:
        root = project_root()
        logs_dir = root / "Logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_path = logs_dir / "launcher_server.log"

        if not healthy():
            python = root / ".venv" / "Scripts" / "python.exe"
            if not python.is_file():
                raise FileNotFoundError(
                    "项目虚拟环境不存在：.venv\\Scripts\\python.exe。"
                    "请先创建环境并安装 requirements.txt。"
                )

            log_file = log_path.open("a", encoding="utf-8", buffering=1)
            log_file.write(
                "\n\n========== Quant_Data launcher start =========="
                f"\nTime: {time.strftime('%Y-%m-%d %H:%M:%S')}"
                f"\nPython: {python}\nProject: {root}\n"
            )
            log_file.flush()

            server_process = subprocess.Popen(
                [
                    str(python),
                    str(root / "run_dashboard.py"),
                    "--host", "127.0.0.1",
                    "--port", "8765",
                ],
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                close_fds=True,
            )
            owns_server = True

            deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
            while time.monotonic() < deadline:
                if healthy():
                    break
                exit_code = server_process.poll()
                if exit_code is not None:
                    raise RuntimeError(
                        f"Dashboard 后台进程提前退出，退出代码：{exit_code}\n\n"
                        f"启动日志：\n{read_log_tail(log_path)}"
                    )
                time.sleep(POLL_INTERVAL_SECONDS)

            if not healthy():
                raise RuntimeError(
                    f"等待 {STARTUP_TIMEOUT_SECONDS} 秒后仍未检测到本地服务。\n"
                    f"后台进程状态："
                    f"{'仍在运行' if server_process.poll() is None else '已退出'}\n\n"
                    f"启动日志：\n{read_log_tail(log_path)}"
                )

        launch_and_monitor_window(root)

    except Exception as exc:
        error_message = str(exc)
    finally:
        # 只清理由本次启动器创建的服务；如果启动前服务已存在，
        # 不擅自关闭用户原有服务。
        if owns_server and server_process is not None and log_path is not None:
            stop_process_tree(server_process, log_path)
        if log_file is not None:
            log_file.close()

    if error_message:
        show_error("Quant_Data 启动失败", error_message)


if __name__ == "__main__":
    main()
