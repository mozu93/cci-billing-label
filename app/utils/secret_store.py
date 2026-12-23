# app/utils/secret_store.py
"""端末に保存する秘密情報を、Windows の DPAPI で暗号化する。

暗号化したものは、同じ PC の同じ Windows ユーザーでしか復号できない。
使えない環境では None を返し、平文では保存しない。
"""
import base64
import ctypes
import sys
from ctypes import wintypes

from app.utils.applog import get_logger

_log = get_logger(__name__)


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _crypt(function_name: str, data: bytes) -> bytes | None:
    if sys.platform != "win32":
        return None
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    function = getattr(ctypes.windll.crypt32, function_name)
    if not function(ctypes.byref(source), None, None, None, None, 0,
                    ctypes.byref(result)):
        _log.warning("%s に失敗", function_name)
        return None
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(result.pbData)


def protect(text: str) -> str | None:
    data = _crypt("CryptProtectData", text.encode("utf-8"))
    return base64.b64encode(data).decode("ascii") if data else None


def unprotect(token: str) -> str | None:
    try:
        data = _crypt("CryptUnprotectData", base64.b64decode(token, validate=True))
        return data.decode("utf-8") if data else None
    except (ValueError, TypeError):
        return None
