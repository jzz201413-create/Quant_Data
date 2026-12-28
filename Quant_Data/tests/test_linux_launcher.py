"""Cross-platform launcher contracts; POSIX process cleanup is exercised on Linux."""
from pathlib import Path
import os
import subprocess
import sys

import pytest

import launcher


def test_project_python_uses_native_venv_layout(tmp_path):
    executable = tmp_path / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    executable.parent.mkdir(parents=True)
    executable.touch()
    assert launcher.project_python(tmp_path) == executable


def test_project_python_rejects_missing_environment(tmp_path):
    with pytest.raises(FileNotFoundError, match="虚拟环境"):
        launcher.project_python(tmp_path)


@pytest.mark.skipif(os.name == "nt" or sys.platform == "darwin", reason="Linux desktop detection")
def test_linux_headless_without_display(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert not launcher.display_available()
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert launcher.display_available()


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable lookup")
def test_linux_browser_uses_path(monkeypatch):
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/usr/bin/chromium" if name == "chromium" else None)
    assert launcher.find_browser() == Path("/usr/bin/chromium")
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    assert launcher.find_browser() is None


def test_error_reporting_without_display(monkeypatch, capsys):
    monkeypatch.setattr(launcher, "display_available", lambda: False)
    launcher.show_error("startup", "original problem")
    assert "startup: original problem" in capsys.readouterr().err


@pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")
def test_owned_server_cleanup_terminates_its_group(tmp_path):
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        start_new_session=True,
    )
    try:
        launcher.stop_process_tree(process, tmp_path / "launcher.log")
        assert process.poll() is not None
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)


def test_explicit_headless_launch_execs_dashboard(monkeypatch, tmp_path):
    interpreter = tmp_path / ".venv" / "bin/python"
    observed = {}
    monkeypatch.setattr(sys, "argv", ["launcher.py", "--headless"])
    monkeypatch.setattr(launcher, "project_root", lambda: tmp_path)
    monkeypatch.setattr(launcher, "project_python", lambda root: interpreter)
    monkeypatch.setattr(launcher, "display_available", lambda: True)
    monkeypatch.setattr(launcher.os, "chdir", lambda path: observed.update(cwd=path))

    def fake_execv(path, args):
        observed.update(executable=path, args=args)
        raise SystemExit(0)

    monkeypatch.setattr(launcher.os, "execv", fake_execv)
    with pytest.raises(SystemExit) as exc:
        launcher.main()
    assert exc.value.code == 0
    assert observed == {
        "cwd": tmp_path,
        "executable": str(interpreter),
        "args": [str(interpreter), str(tmp_path / "run_dashboard.py")],
    }
