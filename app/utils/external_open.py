# -*- coding: utf-8 -*-
"""ファイルやフォルダを、外部のアプリ（Acrobatなど）で開く。

配布版（PyInstaller）は、自分のDLLを探す場所として `_internal` を
SetDllDirectory と PATH に登録しており、起動した外部アプリにも引き継がれる。
そのままだと外部アプリが `_internal` のDLLを読み込んで掴み続け、
インストーラーがファイルを置き換えられなくなる。起動する間だけ登録を外す。
"""
import contextlib
import os
import sys


def _set_dll_directory(path: str | None) -> None:
    import ctypes
    ctypes.windll.kernel32.SetDllDirectoryW(path)


@contextlib.contextmanager
def clean_dll_search():
    """この中で起動したプロセスに、アプリのDLLの場所を引き継がせない。"""
    bundle = getattr(sys, "_MEIPASS", None)
    if sys.platform != "win32" or not bundle:
        yield
        return
    original_path = os.environ.get("PATH", "")
    root = os.path.normcase(os.path.abspath(bundle))

    def _outside_bundle(entry: str) -> bool:
        full = os.path.normcase(os.path.abspath(entry))
        return full != root and not full.startswith(root + os.sep)

    os.environ["PATH"] = os.pathsep.join(
        e for e in original_path.split(os.pathsep) if e and _outside_bundle(e))
    _set_dll_directory(None)
    try:
        yield
    finally:
        _set_dll_directory(bundle)
        os.environ["PATH"] = original_path


def open_external(path: str) -> None:
    """既定のアプリで開く（Windows）。失敗したら OSError。"""
    target = os.path.abspath(path)
    # 作業フォルダも引き継がれるため、インストール先ではなく開く対象の場所にする
    with clean_dll_search():
        os.startfile(target, cwd=os.path.dirname(target))
