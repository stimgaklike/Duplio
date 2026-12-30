"""Шифрование связи с телефоном — без окна.

Файлы идут по TLS (модуль ssl из Python). Сертификат у компьютера свой: он делается один раз и лежит рядом
с настройками, подписывать его некому — и не нужно. Телефон узнаёт его при подключении: в QR-коде одноразовый ключ,
и обе стороны доказывают друг другу, что знают его, подписью (HMAC) вместе с отпечатком сертификата. Подменивший
компьютер посередине покажет другой сертификат — подпись не сойдётся. Дальше телефон принимает только этот
сертификат, а компьютер — только ключ, который выдал этому телефону.

Своего шифра здесь нет: арифметика P-256 ниже нужна один раз, чтобы сделать ключ и подписать сертификат им же, —
в стандартной библиотеке этого нет.
"""

import base64
import ctypes
import hashlib
import hmac
import os
import secrets
import ssl

P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
ORDER = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
     0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _add(a, b):
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if (a[1] + b[1]) % P == 0:
            return None
        k = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, P) % P
    else:
        k = (b[1] - a[1]) * pow(b[0] - a[0], -1, P) % P
    x = (k * k - a[0] - b[0]) % P
    return x, (k * (a[0] - x) - a[1]) % P


def _times(n):
    r, a = None, G
    while n:
        if n & 1:
            r = _add(r, a)
        a, n = _add(a, a), n >> 1
    return r


def _der(tag, *parts):
    body = b"".join(parts)
    n = len(body)
    size = bytes([n]) if n < 128 else (lambda b: bytes([128 + len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + size + body


def _int(n):
    return _der(2, n.to_bytes(n.bit_length() // 8 + 1, "big"))


def _pem(kind, der):
    text = base64.encodebytes(der).decode()
    return f"-----BEGIN {kind}-----\n{text}-----END {kind}-----\n"


def new_identity():
    """Новый ключ и сертификат, подписанный им же, — одним текстом PEM."""
    key = secrets.randbelow(ORDER - 1) + 1
    point = b"\0\4" + b"".join(c.to_bytes(32, "big") for c in _times(key))
    curve = _der(6, bytes.fromhex("2a8648ce3d030107"))                       # prime256v1
    ecdsa = _der(0x30, _der(6, bytes.fromhex("2a8648ce3d040302")))           # ecdsa-with-SHA256
    name = _der(0x30, _der(0x31, _der(0x30, _der(6, b"\x55\4\3"), _der(12, b"Duplio"))))
    body = _der(0x30, _der(0xA0, _int(2)), _int(secrets.randbits(120) + 1), ecdsa, name,
                _der(0x30, _der(23, b"200101000000Z"), _der(23, b"491231235959Z")), name,
                _der(0x30, _der(0x30, _der(6, bytes.fromhex("2a8648ce3d0201")), curve), _der(3, point)))
    digest = int.from_bytes(hashlib.sha256(body).digest(), "big")
    r = s = 0
    while not r or not s:
        k = secrets.randbelow(ORDER - 1) + 1
        r = _times(k)[0] % ORDER
        s = pow(k, -1, ORDER) * (digest + r * key) % ORDER
    cert = _der(0x30, body, ecdsa, _der(3, b"\0" + _der(0x30, _int(r), _int(s))))
    private = _der(0x30, _int(1), _der(4, key.to_bytes(32, "big")), _der(0xA0, curve), _der(0xA1, _der(3, point)))
    return _pem("EC PRIVATE KEY", private) + _pem("CERTIFICATE", cert)


class _Blob(ctypes.Structure):
    _fields_ = [("n", ctypes.c_ulong), ("p", ctypes.c_void_p)]


def _dpapi(data, lock):
    dll = ctypes.WinDLL("crypt32", use_last_error=True)
    buf, out = ctypes.create_string_buffer(data, len(data)), _Blob()
    src = _Blob(len(data), ctypes.cast(buf, ctypes.c_void_p))
    call = dll.CryptProtectData if lock else dll.CryptUnprotectData
    if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):      # 1 — без окон
        raise OSError(ctypes.get_last_error(), "DPAPI")
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.p))


def lock(data):
    """Зашифровать ключом этой учётной записи Windows: скопированный файл на другом компьютере не откроется."""
    return _dpapi(data, True)


def unlock(data):
    return _dpapi(data, False)


def _load(text, path):
    """PEM → (настройки TLS, отпечаток). Модуль ssl читает ключ только из файла, поэтому открытым он на миг ложится рядом."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="ascii") as f:
            f.write(text)
        return _open(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _keep(text, path):
    """На диск — зашифрованным. Через временный файл: оборвётся запись — прежний ключ цел."""
    new = path + ".new"
    with open(new, "wb") as f:
        f.write(lock(text.encode("ascii")))
    os.replace(new, path)


def _open(path):
    with open(path, encoding="ascii") as f:
        text = f.read()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(path)
    der = ssl.PEM_cert_to_DER_cert(text[text.index("-----BEGIN CERTIFICATE-----"):])
    return ctx, hashlib.sha256(der).hexdigest()


def identity(path):
    """(настройки TLS, отпечаток сертификата). Файла нет или испорчен — новый: телефоны придётся подключить заново."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        plain = data.startswith(b"-----BEGIN")   # до 1.4.1 ключ лежал открытым — зашифровать, телефоны останутся подключены
        text = (data if plain else unlock(data)).decode("ascii")
        got = _load(text, path)
        if plain:
            _keep(text, path)
        return got
    except (OSError, ValueError):                # ssl.SSLError — тоже OSError
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = new_identity()
    got = _load(text, path)
    _keep(text, path)
    return got


def seal(key, text):
    return hmac.new(key.encode(), text.encode(), hashlib.sha256).hexdigest()


def sealed(key, text, mark):
    return bool(key) and hmac.compare_digest(seal(key, text).encode(), str(mark).encode("utf-8", "replace"))
