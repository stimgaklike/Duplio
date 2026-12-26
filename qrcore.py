"""QR-код с адресом для телефона — без сторонних библиотек.

Версия 3, уровень L: 29×29 точек, до 53 байт — адрес в домашней сети с кодом занимает не больше 45.
"""

import re

N = 29
DATA, ECC = 55, 15            # слов данных и слов исправления ошибок у 3-L (один блок)
MASKS = [lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3,
         lambda x, y: (x // 3 + y // 2) % 2, lambda x, y: x * y % 2 + x * y % 3,
         lambda x, y: (x * y % 2 + x * y % 3) % 2, lambda x, y: ((x + y) % 2 + x * y % 3) % 2]


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = (a << 1) ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return r


def codewords(data):
    """Байты → слова данных и исправления ошибок (Рид — Соломон)."""
    if len(data) > 53:
        raise ValueError("для этого QR-кода текст слишком длинный")
    bits = "0100" + f"{len(data):08b}" + "".join(f"{b:08b}" for b in data)
    bits += "0" * min(4, DATA * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    cw = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    cw += [(0xEC, 0x11)[i % 2] for i in range(DATA - len(cw))]
    gen, root = [1], 1
    for _ in range(ECC):
        gen = [a ^ _mul(b, root) for a, b in zip(gen + [0], [0] + gen)]
        root = _mul(root, 2)
    rem = cw + [0] * ECC
    for i in range(DATA):
        lead = rem[i]
        for j, c in enumerate(gen):
            rem[i + j] ^= _mul(c, lead)
    return cw + rem[DATA:]


def format_bits(mask):
    d = (1 << 3) | mask
    r = d
    for _ in range(10):
        r = (r << 1) ^ ((r >> 9) * 0x537)
    return (d << 10 | r) ^ 0x5412


def _draw(cw, mask):
    m = {}
    for cx, cy in ((3, 3), (N - 4, 3), (3, N - 4)):                 # три больших квадрата по углам
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                if 0 <= cx + dx < N and 0 <= cy + dy < N:
                    m[cx + dx, cy + dy] = max(abs(dx), abs(dy)) not in (2, 4)
    for i in range(8, N - 8):
        m[i, 6] = m[6, i] = i % 2 == 0
    for dx in range(-2, 3):
        for dy in range(-2, 3):
            m[22 + dx, 22 + dy] = max(abs(dx), abs(dy)) != 1
    f = format_bits(mask)
    for i in range(15):
        bit = bool(f >> i & 1)
        m[(8, i) if i < 6 else (8, i + 1) if i < 8 else (7, 8) if i == 8 else (14 - i, 8)] = bit
        m[(N - 1 - i, 8) if i < 8 else (8, N - 15 + i)] = bit
    m[8, N - 8] = True
    bits = [c >> (7 - k) & 1 for c in cw for k in range(8)] + [0] * 7
    i = 0
    for right in (28, 26, 24, 22, 20, 18, 16, 14, 12, 10, 8, 5, 3, 1):
        for v in range(N):
            y = v if (right + 1) & 2 else N - 1 - v
            for x in (right, right - 1):
                if (x, y) not in m:
                    m[x, y] = bool(bits[i]) ^ (MASKS[mask](x, y) == 0)
                    i += 1
    return ["".join("1" if m[x, y] else "0" for x in range(N)) for y in range(N)]


def _penalty(rows):
    lines = rows + ["".join(c) for c in zip(*rows)]
    p = sum(len(r.group()) - 2 for ln in lines for r in re.finditer("0{5,}|1{5,}", ln))
    p += 40 * sum(ln.count(s) for ln in lines for s in ("00001011101", "10111010000"))
    return p + 3 * sum(rows[y][x] == rows[y][x + 1] == rows[y + 1][x] == rows[y + 1][x + 1]
                       for y in range(N - 1) for x in range(N - 1))


def matrix(text):
    """Строки из «0» и «1», 29 на 29; светлое поле вокруг (4 точки) рисует тот, кто показывает."""
    cw = codewords(text.encode())
    return min((_draw(cw, m) for m in range(8)), key=_penalty)
