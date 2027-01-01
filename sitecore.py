"""Вход на сайты для «Скачать» — без окна: какие сайты, где лежит вход и как его получает yt-dlp.

Вход — это cookies сайта после того, как человек вошёл в окне login\\login.cs. Пароль не видим и не храним.
На диске они зашифрованы для этой учётной записи Windows (DPAPI), по файлу на сайт. yt-dlp умеет читать их
только из обычного файла — он появляется на время одного запуска и сразу стирается (jar); остался после сбоя —
сотрёт dlcore.clean_work при следующем запуске.

Без входа просим всегда первыми: вход отдаётся, только если сайт сам сказал «войди». Со входом — по одному и с паузой.
"""

import contextlib
import json
import os
import random
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import compcore
import dlcore
import securecore
import settings
from logs import log


@dataclass(frozen=True)
class Site:
    key: str
    name: str
    login: str                   # страница входа
    home: str                    # чьи cookies забираем: ровно то, что браузер отдал бы этой странице
    marks: tuple                 # есть все эти cookies — вошёл
    hosts: tuple                 # чьи ссылки качаются с этим входом
    domain: str                  # куда yt-dlp шлёт cookies


SITES = {s.key: s for s in (
    Site("youtube", "YouTube",
         "https://accounts.google.com/ServiceLogin?service=youtube&continue=https://www.youtube.com/",
         "https://www.youtube.com/", ("LOGIN_INFO", "SAPISID"), ("youtube.com", "youtu.be"), "youtube.com"),
    # Вход VK лежит на vk.ru, а yt-dlp по любой ссылке спрашивает vk.com (проверено 31.12.2026): cookies
    # переписываются на vk.com — это тот же сайт под старым именем.
    Site("vk", "VK", "https://vk.ru/login", "https://vk.ru/", ("remixsid",), ("vk.ru", "vk.com", "vkvideo.ru"), "vk.com"),
)}

PAUSE = (5.0, 10.0)              # секунд между запросами со входом: частые запросы сайты считают роботом
ENGINE_WHY = "Окно входа не открылось: на компьютере нет движка Microsoft Edge (WebView2)."
AGAIN_WHY = "Сайт не показал видео и со входом: вход устарел или этому аккаунту оно недоступно."

_guard = threading.RLock()       # файлы входа трогают и окно («Выйти»), и поток скачивания
_last = {}                       # сайт → когда закончился прошлый запуск со входом


def _under(host, domain):
    host = host.lstrip(".").lower()
    return host == domain or host.endswith("." + domain)


def site_of(url):
    """Site, если на сайт этой ссылки умеем входить, иначе None."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    return next((s for s in SITES.values() if any(_under(host, h) for h in s.hosts)), None)


# ---------------------------------------------------------------- где лежит вход

def _path(site):
    return os.path.join(settings.DIR, "sites", site.key + ".dat")


def have(site):
    return os.path.exists(_path(site))


def _good(site, cookies):
    """Годные cookies этого сайта на домене, куда их пошлёт yt-dlp; [] — входа в них нет."""
    home, out = urlsplit(site.home).hostname, {}
    for c in cookies if isinstance(cookies, list) else ():
        try:
            name, value, domain, path = (str(c[k]) for k in ("name", "value", "domain", "path"))
            until = int(c.get("until") or 0)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not name or any(ch in x for x in (name, value, domain, path) for ch in "\t\r\n\0"):
            continue                                       # такое в файле cookies расползлось бы на чужие поля
        if not _under(domain, site.domain):
            if not _under(home, domain.lstrip(".").lower()):
                continue                                   # чужой сайт
            domain = "." + site.domain
        out[name, domain, path] = dict(name=name, value=value, domain=domain, path=path, until=until,
                                       secure=bool(c.get("secure")), http=bool(c.get("http")))
    names = {c["name"] for c in out.values() if c["value"]}
    return list(out.values()) if set(site.marks) <= names else []


def save(site, cookies):
    """Запомнить вход. False — входа в этих cookies нет, прежний не тронут."""
    good = _good(site, cookies)
    if not good:
        return False
    data = securecore.lock(json.dumps(good).encode("utf-8"))
    with _guard:
        path = _path(site)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".new", "wb") as f:
            f.write(data)
        os.replace(path + ".new", path)
    return True


def load(site):
    """Cookies входа или [] — не входили, файл с другого компьютера или испорчен (тогда он стирается)."""
    with _guard:
        try:
            with open(_path(site), "rb") as f:
                data = f.read()
        except OSError:
            return []
        try:
            good = _good(site, json.loads(securecore.unlock(data)))
        except (OSError, ValueError):
            good = []
        if not good:
            log.warning("Вход %s не открылся — нужно войти заново", site.key)
            forget(site)
        return good


def forget(site):
    with _guard:
        for path in (_path(site), _path(site) + ".new"):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------- файл для yt-dlp

HEAD = "# Netscape HTTP Cookie File\n\n"


def to_text(cookies):
    out = [HEAD]
    for c in cookies:
        flag = lambda x: "TRUE" if x else "FALSE"                          # noqa: E731
        out.append("\t".join([("#HttpOnly_" if c["http"] else "") + c["domain"], flag(c["domain"].startswith(".")), c["path"],
                              flag(c["secure"]), str(c["until"]), c["name"], c["value"]]) + "\n")
    return "".join(out)


def from_text(text):
    out = []
    for line in text.splitlines():
        http = line.startswith("#HttpOnly_")
        parts = line.removeprefix("#HttpOnly_").split("\t")
        if len(parts) == 7 and (http or not line.startswith("#")):
            out.append(dict(domain=parts[0], path=parts[2], secure=parts[3] == "TRUE", until=parts[4] or 0, name=parts[5],
                            value=parts[6], http=http))
    return out


@contextlib.contextmanager
def jar(site, cookies):
    """Файл cookies на один запуск yt-dlp. Сайт обновил вход по ходу — новый запоминаем, иначе он устарел бы на диске."""
    os.makedirs(dlcore.WORK, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="login_", suffix=".txt", dir=dlcore.WORK)
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(to_text(cookies))
        yield path
        try:
            with open(path, encoding="utf-8") as f:
                fresh = _good(site, from_text(f.read()))
        except (OSError, ValueError):
            fresh = []
        key = lambda c: (c["name"], c["domain"], c["path"])                # noqa: E731
        with _guard:                                                       # «Выйти» нажали, пока качалось, — вход не воскрешаем
            if fresh and have(site) and sorted(fresh, key=key) != sorted(cookies, key=key):
                save(site, fresh)
    finally:
        _erase(path)


def _erase(path):
    for _ in range(20):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError:                          # yt-dlp только что остановлен — файл ещё занят
            time.sleep(0.1)
    log.warning("Временный файл входа не стёрся — сотру при следующем запуске")


# ---------------------------------------------------------------- скачивание

def _wait(site, item, on_change, cancel):
    left = _last.get(site.key, 0) + random.uniform(*PAUSE) - time.monotonic() if site.key in _last else 0
    if left <= 0:
        return
    item.stage = "pause"
    on_change(item)
    end = time.monotonic() + left
    while time.monotonic() < end:
        if cancel is not None and cancel.is_set():
            raise dlcore.Cancelled
        time.sleep(0.05)
    item.stage = ""


def _signed(item, site, on_change, cancel, run):
    """run(файл cookies) — со входом: после паузы и с временным файлом."""
    cookies = load(site)
    if not cookies:
        item.signed = False
        return False, None
    _wait(site, item, on_change, cancel)
    try:
        with jar(site, cookies) as path:
            got = run(path)
    finally:
        _last[site.key] = time.monotonic()
    if item.tech:                                # ответ yt-dlp идёт в подсказку и журнал — значений cookies там быть не должно
        for c in cookies:
            if len(c["value"]) >= 6:
                item.tech = item.tech.replace(c["value"], "…")
    return True, got


def probe(item, on_change=None, cancel=None):
    """dlcore.probe; сайт просит войти и вход есть — ещё раз с ним. item.need — на какой сайт предложить войти."""
    site, on_change = site_of(item.url), on_change or (lambda it: None)
    item.need = ""
    if not (item.signed and site and have(site)):
        item.signed = False
        try:
            return dlcore.probe(item.url, cancel)
        except dlcore.NeedLogin:
            if site is None:
                raise
            item.need = site.key
            if not have(site):
                raise dlcore.NeedLogin(dlcore.LOGIN_WHY) from None
            item.signed = True
    try:
        ok, found = _signed(item, site, on_change, cancel, lambda path: dlcore.probe(item.url, cancel, path))
    except dlcore.NeedLogin:
        item.need = site.key
        raise dlcore.NeedLogin(AGAIN_WHY) from None
    if not ok:
        item.need = site.key
        raise dlcore.NeedLogin(dlcore.LOGIN_WHY)
    item.need = ""
    return found


def download(item, folder, on_change=None, cancel=None):
    """dlcore.download; сайт просит войти и вход есть — ещё раз с ним."""
    site, on_change = site_of(item.url), on_change or (lambda it: None)
    item.need = ""
    if not (item.signed and site and have(site)):
        item.signed = False
        # Отказ «войди» человеку пока не показываем: через миг попробуем со входом.
        quiet = (lambda it: None if it.state == "failed" and it.login else on_change(it)) if site and have(site) else on_change
        dlcore.download(item, folder, quiet, cancel)
        if item.state != "failed" or not item.login or site is None:
            return item
        item.need = site.key
        item.error = dlcore.LOGIN_WHY
        if not have(site):
            on_change(item)
            return item
        item.signed, item.state = True, "work"
    ok, _ = _signed(item, site, on_change, cancel, lambda path: dlcore.download(item, folder, on_change, cancel, path))
    if not ok:
        item.state, item.stage, item.error, item.need = "failed", "", dlcore.LOGIN_WHY, site.key
    elif item.state == "failed" and item.login:
        item.error, item.need = AGAIN_WHY, site.key
    else:
        item.need = ""
        return item
    on_change(item)
    return item


# ---------------------------------------------------------------- окно входа

EXE = "DuplioLogin.exe"
COMMAND = None                   # тесты подменяют: [python, поддельное окно]
DATA = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "Duplio", "login")


def command():
    if COMMAND:
        return COMMAND
    path = os.path.join(compcore._base(), "third_party", "webview2", EXE)
    return [path] if os.path.exists(path) else None


class Window:
    """Окно входа: run — ждать в потоке, close — закрыть из окна программы."""

    def __init__(self, site, title, hint, colors):
        self.site, self.p, self.shut = site, None, False
        self.ask = dict(url=site.login, home=site.home, marks=list(site.marks), title=title, hint=hint, bg=colors["bg"],
                        text=colors["text"])

    def run(self):
        """"ok" — вошёл и запомнено, "closed" — окно закрыли, "engine" — нет движка, "fail" — другое."""
        cmd = command()
        if cmd is None:
            log.warning("Вход: нет %s", EXE)
            return "fail"
        os.makedirs(DATA, exist_ok=True)
        data = tempfile.mkdtemp(dir=DATA)
        try:
            with _guard:
                if self.shut:
                    return "closed"
                self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          creationflags=compcore.CREATE_NO_WINDOW)
            try:
                self.p.stdin.write((json.dumps(dict(self.ask, data=data)) + "\n").encode("ascii"))
                self.p.stdin.flush()              # канал не закрываем: оборвётся — окно закроется само
            except OSError:
                pass
            out = self.p.stdout.read()
            self.p.wait()
            try:
                got = json.loads(out.decode("utf-8", "replace") or "{}")
                state = got.get("state")
            except (ValueError, AttributeError):
                got, state = {}, None
            if state == "ok":
                state = "ok" if save(self.site, got.get("cookies")) else "fail"
            if state not in ("ok", "closed", "engine"):
                state = "closed" if self.shut else "fail"
            log.info("Вход %s: %s", self.site.key, state)
            return state
        finally:
            for pipe in (self.p.stdin, self.p.stdout) if self.p else ():
                try:
                    pipe.close()
                except OSError:
                    pass
            for _ in range(30):                  # движок закрывается чуть позже окна и держит свои файлы
                shutil.rmtree(data, ignore_errors=True)
                if not os.path.exists(data):
                    break
                time.sleep(0.1)

    def close(self):
        with _guard:
            self.shut = True
            p = self.p
        if p is not None:
            try:
                p.stdin.close()
            except OSError:
                pass


def clean():
    """Папки движка, оставшиеся после сбоя."""
    shutil.rmtree(DATA, ignore_errors=True)
