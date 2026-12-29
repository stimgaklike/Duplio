"""Имя уже занято другим файлом — спрашивает сама Windows: заменить, пропустить или сравнить и оставить оба.

Приём из-за этого не ждёт: файл сразу ложится рядом как «имя (2)». Когда пачка кончилась, такие файлы на миг
уходят в свою папку под прежними именами, и Windows «переносит» их обратно — со своим окном.
Отмена или сбой — файл возвращается как «имя (2)»: сам ничего не заменяем и не удаляем.
"""

import ctypes
import filecmp
import os
import re
import secrets
import shutil

import dupcore
import phonecore
from logs import log

FO_MOVE = 1
FOF_ALLOWUNDO = 0x40
TEMP = re.compile(r"\.duplio-[0-9a-f]{8}")


def shell_move(paths, folder, hwnd=None):
    """Перенести средствами Windows, с её вопросами. True — довели до конца, False — отменили или не вышло."""
    op = dupcore._SHFILEOPSTRUCTW()
    op.hwnd, op.wFunc, op.fFlags = hwnd, FO_MOVE, FOF_ALLOWUNDO
    op.pFrom, op.pTo = "\0".join(paths) + "\0\0", folder + "\0\0"
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return code == 0 and not op.fAnyOperationsAborted


def rounds(pairs):
    """По папкам и так, чтобы в одном вопросе имена не повторялись: [[(занятое имя, новый файл), …], …]."""
    out = {}
    for old, new in pairs:
        n, key = 0, os.path.normcase(old)
        while key in out.setdefault((os.path.dirname(old), n), {}):
            n += 1
        out[os.path.dirname(old), n][key] = old, new
    return [list(x.values()) for x in out.values()]


def _find(folder, name, ino):
    """Куда Windows положила файл: имя она выбирает сама, номер файла на диске тот же."""
    stem, ext = os.path.splitext(name)
    with os.scandir(folder) as it:
        for e in it:
            if e.name.startswith(stem) and e.name.lower().endswith(ext.lower()) and e.is_file() and os.stat(e.path).st_ino == ino:
                return e.path
    return ""


def resolve(pairs, title, hwnd=None, move=None, bin_=dupcore.to_recycle_bin):
    """pairs — (занятое имя, новый файл «имя (2)»). title — как назвать «откуда» в окне Windows.

    Возвращает {новый файл: где он теперь}; "" — его больше нет: такой же уже был или человек оставил прежний (новый — в Корзине).
    """
    out, ask = {}, []
    for old, new in pairs:
        if not os.path.isfile(new) or not os.path.isfile(old):
            continue                                     # пока ждали ответа, файл убрали или переименовали
        if os.path.getsize(old) == os.path.getsize(new) and filecmp.cmp(old, new, shallow=False):
            os.remove(new)                               # байт в байт тот же — спрашивать не о чем
            out[new] = ""
        else:
            ask.append((old, new))
    for pack in rounds(ask):
        folder = os.path.dirname(pack[0][0])
        temp = os.path.join(folder, f".duplio-{secrets.token_hex(4)}")
        room = os.path.join(temp, title)
        there = {}
        try:
            os.makedirs(room)
            ctypes.windll.kernel32.SetFileAttributesW(temp, 2)          # скрытая
            for old, new in pack:
                at = os.path.join(room, os.path.basename(old))
                os.rename(new, at)
                there[new] = at, os.stat(at).st_ino
            done = (move or shell_move)([at for at, _i in there.values()], folder, hwnd)
        except OSError as e:
            log.warning("Одинаковые имена: %s", e)
            done = False
        for new, (at, ino) in there.items():
            name = os.path.basename(at)
            if not os.path.exists(at):
                out[new] = _find(folder, name, ino) or os.path.join(folder, name)
            elif done and at in bin_([at])[0]:           # «Пропустить» — оставить прежний
                out[new] = ""
            else:
                out[new] = phonecore.place(at, folder, name)
        _drop_empty(temp)
    log.info("Одинаковые имена: спросили о %d, таких же %d", len(ask), len(out) - len(ask))
    return out


def restore(folders):
    """Программу закрыли посреди вопроса: файлы из временных папок — обратно, как «имя (2)»."""
    for base in folders:
        for folder in [base, *(os.path.join(base, k) for k in _dirs(base))]:
            for name in [n for n in _dirs(folder) if TEMP.fullmatch(n)]:
                temp = os.path.join(folder, name)
                for d, _s, files in os.walk(temp):
                    for f in files:
                        phonecore.place(os.path.join(d, f), folder, f)
                _drop_empty(temp)


def _drop_empty(temp):
    if not any(files for _d, _s, files in os.walk(temp)):
        shutil.rmtree(temp, True)


def _dirs(folder):
    try:
        with os.scandir(folder) as it:
            return [e.name for e in it if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []
