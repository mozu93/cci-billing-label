# tests/test_external_open.py
"""外部アプリに、アプリ内のDLLの場所を引き継がせない（更新時にファイルを掴まれないように）。"""
import os
import re
import sys
from pathlib import Path

import pytest

from app.utils import external_open


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    bundle = tmp_path / "_internal"
    calls = []
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(external_open, "_set_dll_directory", calls.append)
    path = os.pathsep.join(
        [str(bundle / "PyQt6" / "Qt6" / "bin"), str(tmp_path / "other"), str(bundle)])
    monkeypatch.setenv("PATH", path)
    return bundle, calls, path, tmp_path


def test_bundle_is_hidden_only_while_launching(frozen):
    bundle, calls, path, tmp_path = frozen
    with external_open.clean_dll_search():
        assert os.environ["PATH"] == str(tmp_path / "other")
        assert calls == [None]
    assert os.environ["PATH"] == path
    assert calls == [None, str(bundle)]


def test_settings_are_restored_when_launch_fails(frozen):
    bundle, calls, path, _ = frozen
    with pytest.raises(OSError):
        with external_open.clean_dll_search():
            raise OSError("起動できない")
    assert os.environ["PATH"] == path
    assert calls[-1] == str(bundle)


def test_open_external_starts_in_the_target_folder(frozen, monkeypatch):
    _, _, _, tmp_path = frozen
    started = []
    monkeypatch.setattr(os, "startfile",
                        lambda p, cwd: started.append((p, cwd, os.environ["PATH"])),
                        raising=False)
    pdf = tmp_path / "out" / "a.pdf"
    external_open.open_external(str(pdf))
    assert started == [(str(pdf), str(pdf.parent), str(tmp_path / "other"))]


def test_app_opens_files_only_through_external_open():
    """直接 startfile / openUrl を呼ぶと、DLLの場所が引き継がれてしまう。"""
    root = Path(__file__).parent.parent / "app"
    offenders = [
        str(f.relative_to(root)) for f in root.rglob("*.py")
        if f.name != "external_open.py"
        and re.search(r"os\.startfile|QDesktopServices", f.read_text(encoding="utf-8"))
    ]
    assert offenders == []
