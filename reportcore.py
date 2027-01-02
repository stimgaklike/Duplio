"""«Сообщить о проблеме» — без окна: что уйдёт, очистка журнала и отправка.

Отправляет только сам человек. Журнал — по его галочке и очищенным: имён файлов и папок, людей, телефонов и компьютера, ссылок,
адресов сети и ключей в нём не остаётся. Правило — не угадывать, где кончается путь: после него до конца строки пропускаем
только заведомо безопасное (SAFE). Каждую строку log.…() программы проверяет test_reportcore.py — новая, которая протекает, тест уронит.

URL пуст — отправлять некуда: кнопки в окне нет (on()).
"""

import ctypes
import getpass
import gzip
import json
import os
import platform
import re
import secrets
import socket
import urllib.error
import urllib.request
import winreg

import dupcore
import i18n
import logs
from version import VERSION

URL = ""                         # куда отправлять: https://…; до этого «Сообщить о проблеме» спрятано
TEXT_MAX, REPLY_MAX = 5000, 200
LOG_MAX, PHONE_MAX = 250_000, 120_000                     # сколько символов с конца журнала, программы и телефона
TIMEOUT = 20

_EXT = r"\.[A-Za-z0-9]{1,5}"
_PATH = re.compile(r"(?:\\\\\?\\)?(?:[A-Za-z]:[\\/]|\\\\[^\s\\/]+[\\/])")
_QUOTED = re.compile(r"(?P<q>['\"])(?:(?!(?P=q)).)*(?:[\\/]|" + _EXT + r"(?=(?P=q)))(?:(?!(?P=q)).)*(?P=q)")
_CODE = re.compile(r'File "(?:[^"]*[\\/])?([^"\\/]+\.pyw?|<[^">]+>)", line')
_URL = re.compile(r"\b(?:https?|ftp|file|content|duplio)://\S+", re.I)
_KNOWN = "|".join(sorted({re.escape(e) for e in dupcore.KNOWN_EXT} | {r"\.exe", r"\.dll", r"\.part", r"\.json", r"\.log", r"\.txt"}, key=len, reverse=True))
_NAME = re.compile(r"[^\\/:*?\"<>|\n«»→]*[^\\/:*?\"<>|\n«»→\s](" + _KNOWN + r")\b", re.I)
_IP = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
_IP6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*)?::[0-9a-f:]*(?:%\w+)?|\b(?:[0-9a-f]{1,4}:){5,7}[0-9a-f]{1,4}\b|\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)
_MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_KEY = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{16,}\b")
_VIDEO = re.compile(r"(\[[\w:+.-]+\]) [^\s:]{4,}:")       # yt-dlp: «[сайт] номер ролика: …»
_STAMP = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:,\d+)? ?")
_SIZE = r"\d+(?:[.,]\d+)? (?:Б|КБ|МБ|ГБ|ТБ|B|KB|MB|GB|TB)"
SAFE = (                         # что можно оставить после пути — целиком совпавшее до конца строки
    re.compile(r"(?: · режим (?:lossless|visual))?(?: · типы [a-z,]*)? · нагрузка (?:gentle|normal|fast)"),
    re.compile(rf" \({_SIZE} → {_SIZE}\)"), re.compile(r" — (?:\[(?:Errno|WinError) \d+\]|[A-Z]\w*(?:Error|Exception))"),
)


def on():
    return bool(URL)


def _tail(rest):
    """Безопасный конец строки после пути: размеры, настройки, причина из словаря программы. Иначе — ничего."""
    for rx in SAFE:
        for m in rx.finditer(rest):
            if m.end() == len(rest):
                return m[0]
    at = rest.find(" — ")
    while at >= 0:                                       # в самой причине тоже бывает тире
        if rest[at + 3:].strip() in i18n.EN:
            return rest[at:]
        at = rest.find(" — ", at + 1)
    return ""


def _file(text):
    """Вместо пути — только вид файла."""
    last = re.sub(r"[\s'\")]+$", "", re.split(r"[\\/]", text)[-1])
    m = re.search("(" + _KNOWN + ")$", last, re.I) or re.search("(" + _KNOWN + r")(?= |$|['\"])", last, re.I)
    return "‹файл" + m[1].lower() + "›" if m else "‹файл›" if re.search(_EXT + "$", last) else "‹папка›"


def own_words(phones=()):
    """Имена, которых в отчёте быть не должно: человек в Windows, компьютер, телефоны."""
    out = {os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", ""), socket.gethostname(), os.path.basename(os.path.expanduser("~"))}
    try:
        out.add(getpass.getuser())
    except OSError:
        pass
    for p in phones:
        out.add(str(p.get("name", "")))
        out.update(re.findall(r"(?:пользователя|владельца) (.+)$|^(.+?)['’]s ", str(p.get("name", "")))[0] if re.search(r"(?:пользователя|владельца) .|['’]s ", str(p.get("name", ""))) else ())
    return sorted((w for w in out if len(w) >= 3), key=len, reverse=True)


def clean_line(s, words=()):
    s = _CODE.sub(lambda m: f'File "{m[1]}", line', s)
    code = re.match(r'\s*File "[^"]+", line \d+', s)
    if code:
        return s
    s = re.sub(r"На телефоне \(.*\) ошибка, подробности — в phone\.log: ", "На телефоне ошибка: ", s)
    s = re.sub(r"(Скачать: \d+ \w+ · \w+) · .*", r"\1", s)
    s = re.sub(r"( {3}(?:заменён|не заменён|пропущен|в Корзине|не удалось удалить|не прочитан|не тронут|не сделан): )(.*)",
               lambda m: m[1] + _file(re.split(r" → | — ", m[2])[0]) + _tail(m[2]), s)
    s = _QUOTED.sub(lambda m: m["q"] + _file(m[0].strip("'\"")) + m["q"], s)
    s = _URL.sub("‹ссылка›", s)
    m = _PATH.search(s)
    if m:
        s = s[:m.start()] + _file(s[m.start():]) + _tail(s[m.start():])
    s = _VIDEO.sub(r"\1 …:", s)
    s = _NAME.sub(lambda m: (re.match(r"\s*", m[0])[0]) + "‹файл" + m[1].lower() + "›", s) if "‹" not in s else s
    s = _MAIL.sub("‹почта›", s)
    s = _IP6.sub("‹адрес›", _IP.sub(lambda m: m[0] if m[0].startswith(("127.", "0.")) or m[0] == platform.version() else "‹адрес›", s))
    s = _KEY.sub("‹ключ›", s)
    for w in words:
        s = re.sub(re.escape(w), "…", s, flags=re.I)
    return s


def clean(text, words=()):
    """Журнал без личного. Время в начале строки не трогаем."""
    out = []
    for line in text.splitlines():
        m = _STAMP.search(line[:200]) if "  " in line[:200] else _STAMP.match(line)
        if m:                                            # в журнале телефона перед временем — имя телефона: его не берём
            out.append(m[0] + clean_line(line[m.end():], words))
        else:
            out.append(clean_line(line, words))
    return "\n".join(out)


def _end(path, n):
    """Конец файла — с целой строки."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - n * 2))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    if size > n * 2 or len(text) > n:
        text = text[-n:]
        text = text[text.find("\n") + 1:]
    return text


def log_text(phones=()):
    """Очищенный журнал: программы и, если есть, приложения с телефона."""
    words = own_words(phones)
    out = clean(_end(os.path.join(logs.DIR, logs.FILE), LOG_MAX), words)
    phone = clean(_end(os.path.join(logs.DIR, logs.PHONE_FILE), PHONE_MAX), words)
    return out + ("\n\n—— телефон\n" + phone if phone else "")


def about(screen=""):
    """Устройство: без имён и номеров — версия, Windows, процессор, память, экран."""
    class Mem(ctypes.Structure):
        _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in "abcdefg"]
    mem, cpu = Mem(ctypes.sizeof(Mem)), ""
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = " ".join(winreg.QueryValueEx(k, "ProcessorNameString")[0].split())
    except OSError:
        pass
    got = {"Duplio": VERSION, "Windows": platform.version(), "processor": cpu, "memory": f"{round(mem.a / 2 ** 30)} GB", "screen": screen, "language": i18n.LANG}
    return {k: v for k, v in got.items() if v}


def make(text, reply="", with_log=False, screen="", phones=()):
    """Отчёт целиком — ровно то, что уйдёт."""
    r = {"id": secrets.token_hex(4).upper(), "from": "windows", "about": about(screen), "text": text.strip()[:TEXT_MAX]}
    if reply.strip():
        r["reply"] = reply.strip()[:REPLY_MAX]
    if with_log:
        r["log"] = log_text(phones)
    return r


class Failed(Exception):
    """Не отправилось — причина шаблоном для tr."""


def send(report):
    """Отправить; номер отчёта или Failed."""
    url = URL
    if not url.startswith("https://") and not re.match(r"http://127\.0\.0\.1:\d+/", url):       # второе — только тесты
        raise Failed("Отправка пока не включена.")
    q = urllib.request.Request(url, gzip.compress(json.dumps(report, ensure_ascii=False).encode("utf-8")), method="POST",
                               headers={"Content-Type": "application/json", "Content-Encoding": "gzip", "User-Agent": "Duplio"})
    try:
        with urllib.request.urlopen(q, timeout=TIMEOUT) as a:
            if a.status not in (200, 201, 204):
                raise Failed("Сервер не принял сообщение. Попробуй позже.")
    except urllib.error.HTTPError as e:
        raise Failed("Слишком много сообщений подряд. Попробуй через час." if e.code == 429 else "Сервер не принял сообщение. Попробуй позже.") from None
    except (OSError, ValueError):
        raise Failed("Не отправилось. Проверь интернет.") from None
    return report["id"]
