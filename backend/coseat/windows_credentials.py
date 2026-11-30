"""Windows CurrentUser DPAPI storage. No plaintext fallback."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _transform(data, protect):
    if os.name != "nt":
        raise RuntimeError("当前仅支持 Windows DPAPI；没有明文凭证回退")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    source = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    inp = DATA_BLOB(len(data), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    out = DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN; CurrentUser, not LOCAL_MACHINE.
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        if out.pbData:
            if not protect:
                ctypes.memset(out.pbData, 0, out.cbData)
            kernel.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(data):
    return _transform(data, True)


def unprotect(data):
    return _transform(data, False)


def save_new(path, token):
    path = Path(path)
    protected = protect(token.encode("ascii"))
    # Exclusive creation; never replace a previously established owner identity.
    with path.open("xb") as output:
        output.write(protected)
        output.flush()
        os.fsync(output.fileno())


def load(path):
    return unprotect(Path(path).read_bytes()).decode("ascii")
