"""Настройки программы — один маленький файл %APPDATA%\\Duplio\\settings.json.

Ещё программа пишет журнал (%LOCALAPPDATA%\\Duplio\\logs) и, пока готовит сжатие, — сжатые копии
в %LOCALAPPDATA%\\Duplio\\work (папка очищается при каждой подготовке и при выходе).
"""

import base64
import json
import os
import re

import securecore
from logs import log

DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Duplio")
PATH = os.path.join(DIR, "settings.json")
# До названия Duplio программа звалась DupFinder — её настройки подхватываем один раз.
OLD_PATH = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "DupFinder", "settings.json")

DEFAULTS = {
    "load": "gentle",            # gentle / normal / fast — см. dupcore.LOAD_LEVELS
    "theme": "system",           # system / light / dark
    "kinds": ["photo", "video"],
    "keep_rule": "oldest",
    "last_folder": "",
    "dup_view": "big",           # «Дубликаты»: big — крупно, с картинками; rows — строками
    "dup_recent": [],            # где искали: путь, когда, сколько лишних копий, сколько удалили; свежее — первым
    "close_action": "ask",       # крестик: ask — спросить, tray — свернуть в трей, quit — закрыть программу
    "tray_hint_shown": False,    # подсказку «я в трее» показываем один раз
    "lang": "auto",              # auto / ru / en
    "check_updates": True,       # проверять обновления при запуске (не чаще раза в сутки)
    "last_update_check": 0,
    "compress_mode": "lossless",  # lossless — строго без потерь, visual — без видимых потерь
    "compress_kinds": ["photo", "video"],
    "compress_folder": "",
    "compress_recent": [],       # недавние папки вкладок: путь, когда, сколько файлов и байт, сделано ли; свежая первой
    "convert_recent": [],
    "meta_recent": [],
    "meta_folder": "",
    "meta_preset": "all",        # all — всё, place — только место, custom — свой набор галочками
    "meta_groups": ["place", "camera", "time", "author", "thumb", "other"],
    "meta_output": "replace",    # replace — заменить оригиналы, copies — очищенные копии в папку
    "meta_copies": "",
    "dl_folder": "",             # куда «Скачать» кладёт файлы; пусто — Загрузки\Duplio
    "dl_kind": "video",          # video / audio
    "dl_quality": "best",        # best / 1080 / 720 / 480
    "dl_audio": "mp3",           # mp3 / m4a
    "dl_agreed": False,          # человек прочитал, что можно скачивать, и поставил галочку
    "dl_allowed": False,         # человек разрешил скачать yt-dlp
    "dl_login_hide": False,      # зачем вход на сайты — больше не показывать
    "dl_checked": 0,             # когда последний раз проверяли новую версию yt-dlp
    "phone_on": False,           # «С телефона»: приём включён (остаётся включённым и после перезапуска)
    "phone_folder": "",          # пусто — «С телефона» на рабочем столе
    "phone_folders": [],         # недавние папки, свежая первой: их телефон предлагает на выбор
    "phone_token": "",           # код страницы установки в адресе
    "phones": [],                # подключённые телефоны: номер, имя, ключ; связаны, пока их не отключат
    "phone_sort": False,         # раскладывать принятое: «Фото», «Видео», «Документы»…
    "phone_ask": False,          # «Забрать на ПК» каждый раз спрашивает, в какую папку
    "phone_ask_dir": "",         # какую выбрали в прошлый раз: с неё окно и начинает
    "phone_gallery": "",         # чьи снимки показывать, если телефонов несколько
    "phone_explorer": False,     # папка «Duplio» в Проводнике
    "phone_explorer_root": "",   # где она лежит
    "phone_explorer_names": {},  # номер телефона → его папка
    "phone_size": "medium",      # карточки снимков: small, medium, big
    "phone_days": True,          # галерея по дням; нет — все снимки подряд
    "phone_names": False,        # в галерее — имя под снимком
    "phone_browser": False,      # принимать и со страницы в браузере — без шифрования
    "convert_folder": "",
    "convert_preset": "groups",  # groups — «Подобрать для каждого», иначе ключ convcore.PRESETS
    "convert_custom": {},        # «Свой»: convcore.Target.as_dict(); неверное внутри чинит Target.from_dict
    "convert_beside": False,     # «Оставить оригиналы»
}
META_GROUPS = {"place", "camera", "time", "author", "thumb", "other"}


LOCKED = "dpapi:"


def _unlock(phones):
    """Ключи телефонов в файле зашифрованы для этой учётной записи Windows. Не открылся — такой телефон отсеет sanitize. → был ли открытый ключ."""
    plain = False
    for p in phones if isinstance(phones, list) else ():
        s = p.get("secret") if isinstance(p, dict) else None
        if not isinstance(s, str):
            continue
        if not s.startswith(LOCKED):
            plain = True
            continue
        try:
            p["secret"] = securecore.unlock(base64.b64decode(s[len(LOCKED):])).decode("ascii")
        except (OSError, ValueError) as e:
            p["secret"] = ""
            log.warning("Настройки: ключ телефона не открылся (%s) — его придётся подключить заново", e)
    return plain


def _locked(phones):
    out = []
    for p in phones:
        try:
            out.append(dict(p, secret=LOCKED + base64.b64encode(securecore.lock(p["secret"].encode("ascii"))).decode()))
        except OSError as e:                     # потерять связь хуже, чем оставить как было
            log.warning("Настройки: ключ телефона не зашифровался: %s", e)
            out.append(p)
    return out


def load():
    data, plain = dict(DEFAULTS), False
    path = PATH if os.path.exists(PATH) or not os.path.exists(OLD_PATH) else OLD_PATH
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        data.update({k: v for k, v in saved.items() if k in DEFAULTS})
        plain = _unlock(data.get("phones"))
        if "close_action" not in saved and saved.get("close_to_tray") is False:   # настройка версии 1.0.0
            data["close_action"] = "quit"
    except (OSError, ValueError, AttributeError):
        pass
    data = sanitize(data)
    if plain:                                    # файл от 1.4.0 и старше: открытые ключи с диска убираем сразу
        save(data)
    return data


ALLOWED = {
    "load": {"gentle", "normal", "fast"},
    "theme": {"system", "light", "dark"},
    "keep_rule": {"oldest", "newest", "shortest"},
    "dup_view": {"big", "rows"},
    "lang": {"auto", "ru", "en"},
    "close_action": {"ask", "tray", "quit"},
    "compress_mode": {"lossless", "visual"},
    "meta_preset": {"all", "place", "custom"},
    "meta_output": {"replace", "copies"},
    "dl_kind": {"video", "audio"},
    "dl_quality": {"best", "1080", "720", "480"},
    "dl_audio": {"mp3", "m4a"},
    # без импорта convcore (настройки грузятся первыми); совпадение с convcore.PRESETS сверяет тест
    "convert_preset": {"groups", "keep", "everywhere", "small", "apple", "audio", "jpeg", "custom"},
}
KINDS = {"photo", "video", "audio", "docs", "archives", "other"}


def sanitize(data):
    """Испорченный или чужой файл настроек не должен ронять программу: всё неизвестное — по умолчанию."""
    for key, ok in ALLOWED.items():
        if data.get(key) not in ok:
            data[key] = DEFAULTS[key]
    if data.get("phone_size") not in ("small", "medium", "big"):
        data["phone_size"] = DEFAULTS["phone_size"]
    kinds = data.get("kinds")
    if not isinstance(kinds, list) or not set(kinds) <= KINDS:
        data["kinds"] = list(DEFAULTS["kinds"])
    if not isinstance(data.get("convert_custom"), dict):
        data["convert_custom"] = {}
    for key in ("tray_hint_shown", "check_updates", "dl_agreed", "dl_allowed", "dl_login_hide", "convert_beside", "phone_on",
                "phone_sort", "phone_ask", "phone_explorer", "phone_browser", "phone_days", "phone_names"):
        if not isinstance(data.get(key), bool):
            data[key] = DEFAULTS[key]
    ck = data.get("compress_kinds")
    if not isinstance(ck, list) or not set(ck) <= {"photo", "video"}:
        data["compress_kinds"] = list(DEFAULTS["compress_kinds"])
    mg = data.get("meta_groups")
    if not isinstance(mg, list) or not set(mg) <= META_GROUPS:
        data["meta_groups"] = list(DEFAULTS["meta_groups"])
    for key in ("last_folder", "compress_folder", "meta_folder", "meta_copies", "dl_folder", "convert_folder",
                "phone_folder", "phone_ask_dir", "phone_explorer_root", "phone_gallery", "phone_token"):
        if not isinstance(data.get(key), str):
            data[key] = ""
    dr = data.get("dup_recent")
    data["dup_recent"] = [r for r in dr if isinstance(r, dict) and isinstance(r.get("path"), str) and
                          all(type(r.get(k)) is int for k in ("when", "extra", "gone"))][:5] if isinstance(dr, list) else []
    for key in ("compress_recent", "convert_recent", "meta_recent"):
        rows = data.get(key)
        data[key] = [r for r in rows if isinstance(r, dict) and isinstance(r.get("path"), str) and
                     all(type(r.get(k)) is int for k in ("when", "n", "size", "done"))][:5] if isinstance(rows, list) else []
    en = data.get("phone_explorer_names")
    if not isinstance(en, dict) or not all(isinstance(v, str) and v for v in en.values()):
        data["phone_explorer_names"] = {}
    pf = data.get("phone_folders")
    if not isinstance(pf, list) or not all(isinstance(p, str) for p in pf):
        data["phone_folders"] = []
    ph = data.get("phones")
    data["phones"] = [p for p in ph if isinstance(p, dict) and isinstance(p.get("name"), str) and
                      re.fullmatch(r"[0-9a-f]{16}", str(p.get("id"))) and
                      re.fullmatch(r"[0-9a-f]{64}", str(p.get("secret")))] if isinstance(ph, list) else []
    for key in ("last_update_check", "dl_checked"):
        if not isinstance(data.get(key), (int, float)) or isinstance(data.get(key), bool):
            data[key] = 0
    return data


def save(data):
    """Пишем через временный файл: если компьютер выключится посреди записи, старые настройки уцелеют."""
    try:
        os.makedirs(DIR, exist_ok=True)
        tmp = PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({k: _locked(data[k]) if k == "phones" else data[k] for k in DEFAULTS if k in data}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PATH)
    except OSError:
        pass
