"""Обновления: узнать последнюю версию на GitHub, скачать установщик, проверить его и запустить.

Обращаемся только к выпускам репозитория; ничего о пользователе и его файлах не отправляется. Без подписи автора (signature.py)
выпуск не предлагается: контрольную сумму отдаёт тот же GitHub, что и файл, и сама по себе она ничего не доказывает.
"""

import glob
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass

import signature
from logs import log
from version import REPO, VERSION

API = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET = re.compile(r"^Duplio-Setup-.*\.exe$", re.I)
TIMEOUT = 15


@dataclass
class Update:
    version: str
    notes: str
    url: str
    size: int
    sha256: str
    page: str
    sig: str = ""        # где лежит подпись; пусто — выпуск ещё не подписан


class Forged(Exception):
    """Подпись есть, но не наша: файл или сведения о нём подменили."""


class Cancelled(Exception):
    pass


def parse_version(v):
    """'v1.10.2' → (1, 10, 2). Нечисловые хвосты (-beta) отбрасываются."""
    nums = [int(x) for x in re.findall(r"\d+", v)[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def _get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": f"Duplio/{VERSION}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def from_release(data, current=VERSION):
    """Разобрать ответ GitHub о выпуске. None — если он не новее текущей версии или в нём нет установщика."""
    tag = data.get("tag_name", "")
    if data.get("draft") or data.get("prerelease") or parse_version(tag) <= parse_version(current):
        return None
    asset = next((a for a in data.get("assets", []) if ASSET.match(a.get("name", ""))), None)
    if not asset:
        return None
    digest = asset.get("digest") or ""
    return Update(version=tag.lstrip("vV"), notes=(data.get("body") or "").strip(),
                  url=asset["browser_download_url"], size=int(asset.get("size") or 0),
                  sha256=digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else "",
                  page=data.get("html_url", ""),
                  sig=next((a["browser_download_url"] for a in data.get("assets", []) if a.get("name") == asset["name"] + ".sig"), ""))


def notes_for(text, lang):
    """Текст выпуска один на всех: по-русски, черта «---», по-английски. Показываем только свой язык; своего нет — всё как есть."""
    mine = [p.strip() for p in re.split(r"(?m)^-{3,}[ \t]*\r?$", text) if p.strip() and bool(re.search("[А-Яа-яЁё]", p)) == (lang == "ru")]
    return "\n\n".join(mine) or text


def _get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": f"Duplio/{VERSION}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read(1000).decode("ascii", "replace")


def signed(upd):
    """Только подписанный выпуск. Подписи ещё нет (она появляется чуть позже файла) — None; чужая — Forged."""
    if upd is None or not upd.sig or not upd.sha256:
        if upd is not None:
            log.info("Обновления: %s ещё не подписана", upd.version)
        return None
    if not signature.verify(signature.message(upd.version, upd.size, upd.sha256), _get_text(upd.sig)):
        raise Forged(upd.version)
    return upd


def check(current=VERSION):
    try:
        return signed(from_release(_get_json(API), current))
    except urllib.error.HTTPError as e:
        if e.code == 404:           # выпусков ещё нет (или репозиторий закрыт) — значит, обновляться не на что
            return None
        raise


def download(upd, progress=None, cancel=None, folder=None):
    """Скачать установщик во временную папку; проверить размер и SHA-256. Возвращает путь к файлу."""
    folder = folder or tempfile.gettempdir()
    dest = os.path.join(folder, f"Duplio-Setup-{upd.version}.exe")
    part = dest + ".part"
    h = hashlib.sha256()
    done = 0
    req = urllib.request.Request(upd.url, headers={"User-Agent": f"Duplio/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r, open(part, "wb") as f:
            total = upd.size or int(r.headers.get("Content-Length") or 0)
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                block = r.read(256 * 1024)
                if not block:
                    break
                f.write(block)
                h.update(block)
                done += len(block)
                if progress:
                    progress(done, total)
        if done != upd.size:
            raise IOError(f"size {done} != {upd.size}")
        if h.hexdigest() != upd.sha256:
            raise ValueError("checksum")
        os.replace(part, dest)
        return dest
    finally:
        if os.path.exists(part):
            os.remove(part)


def install(path, sha256):
    """Запустить установщик тихо; он дождётся закрытия программы, обновит её и откроет снова. Файл мог полежать — сверяем ещё раз."""
    with open(path, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha256:
            raise ValueError("checksum")
    subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"], close_fds=True)


def cleanup(folder=None):
    """Удалить скачанные раньше установщики — после обновления они больше не нужны."""
    for p in glob.glob(os.path.join(folder or tempfile.gettempdir(), "Duplio-Setup-*.exe*")):
        try:
            os.remove(p)
        except OSError:
            pass
