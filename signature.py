"""Подпись обновлений. Установщик и его контрольную сумму отдаёт GitHub: кто получит туда доступ, подменит и то и другое. Поэтому каждый
выпуск подписан ключом, которого на GitHub нет: он только у автора. Проверяет подпись Windows (CNG, ECDSA P-256), своей арифметики здесь нет.

Ключей два: рабочий и запасной, на случай если рабочий пропадёт. Подписаны версия, размер и SHA-256 — старый установщик за новый не выдать.
"""

import base64
import ctypes as C

# Открытые части ключей (X и Y, по 32 байта). Закрытые — у автора, в этом репозитории их нет и быть не должно.
KEYS = (
    "066784c6cb51b766b037ff0e2888ad8f0f08e918bb100a77f8cb4a934ffaa42009281bfbd49874d2c48d0bd4cb86a86cd6d80478d0291694d164c8bfd8ac8764",      # рабочий
    "28cc8d9c4145f13125f02cd1e24b9e336d62602f9a52f708311b4012f06f618a72c88f9bd0f7f49c9922959e184c5b7fccc2aadc2ea1cce141ff409077cc4074",      # запасной
)

_PUBLIC, _PRIVATE = b"ECS1", b"ECS2"


def message(version, size, sha256):
    return f"Duplio update 1\n{version}\n{size}\n{sha256.lower()}\n".encode("ascii")


def _cng():
    return C.WinDLL("bcrypt")


def _ok(status, what):
    if status:
        raise OSError(f"{what}: 0x{status & 0xffffffff:08x}")


class _Key:
    """Ключ CNG на время одной операции. blob — X, Y и, у закрытого, ещё d; None — сделать новый."""

    def __init__(self, blob=None):
        self.dll, self.alg, self.key = _cng(), C.c_void_p(), C.c_void_p()
        _ok(self.dll.BCryptOpenAlgorithmProvider(C.byref(self.alg), C.c_wchar_p("ECDSA_P256"), None, 0), "ECDSA")
        try:
            if blob is None:
                _ok(self.dll.BCryptGenerateKeyPair(self.alg, C.byref(self.key), 256, 0), "новый ключ")
                _ok(self.dll.BCryptFinalizeKeyPair(self.key, 0), "новый ключ")
            else:
                private = len(blob) == 96
                data = (_PRIVATE if private else _PUBLIC) + (32).to_bytes(4, "little") + blob
                _ok(self.dll.BCryptImportKeyPair(self.alg, None, C.c_wchar_p("ECCPRIVATEBLOB" if private else "ECCPUBLICBLOB"), C.byref(self.key),
                                                 data, len(data), 0), "ключ не читается")
        except OSError:
            self.dll.BCryptCloseAlgorithmProvider(self.alg, 0)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.dll.BCryptDestroyKey(self.key)
        self.dll.BCryptCloseAlgorithmProvider(self.alg, 0)


def _digest(data):
    import hashlib
    return hashlib.sha256(data).digest()


def new_key():
    """Закрытый ключ: X, Y, d — 96 байт. Открытый — первые 64."""
    with _Key() as k:
        out, n = C.create_string_buffer(256), C.c_ulong()
        _ok(k.dll.BCryptExportKey(k.key, None, C.c_wchar_p("ECCPRIVATEBLOB"), out, 256, C.byref(n), 0), "ключ не отдаётся")
        return out.raw[8:n.value]


def sign(private, data):
    """Подпись текстом, одной строкой."""
    with _Key(private) as k:
        h, out, n = _digest(data), C.create_string_buffer(64), C.c_ulong()
        _ok(k.dll.BCryptSignHash(k.key, None, h, len(h), out, 64, C.byref(n), 0), "подпись")
        return base64.b64encode(out.raw[:n.value]).decode()


def verify(data, text, keys=None):
    """Подписано ли одним из наших ключей. Кривая подпись — просто «нет»."""
    try:
        sig = base64.b64decode(text.strip(), validate=True)
    except ValueError:
        return False
    if len(sig) != 64:
        return False
    h = _digest(data)
    for x in KEYS if keys is None else keys:
        with _Key(bytes.fromhex(x)) as k:
            if k.dll.BCryptVerifySignature(k.key, None, h, len(h), sig, len(sig), 0) == 0:
                return True
    return False
