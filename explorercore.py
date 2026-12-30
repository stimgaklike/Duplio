"""«Duplio» в Проводнике: папка на каждый телефон, внутри альбомы. Файлы видны, а место не занимают: содержимое приезжает,
когда файл открыли (Cloud Files API Windows — на нём же OneDrive). Без окна, без драйверов и администратора.

Cloud — сама папка: files() раскладывает снимки телефона, open_ просит содержимое, write() отдаёт приехавшее Windows кусками.
Удалить и переименовать отсюда нельзя (_deny): на телефоне ничего не меняется. Просмотренное само уходит с диска через KEEP.
Картинки Проводнику даёт Pictures — маленький COM-сервер в нашем процессе. Файл открывается, когда приехал
весь: куски Windows не поддерживает, а при открытии ещё и читает его целиком (проверка на вирусы). Большое видео сразу играет из «Галереи».
"""

import ctypes as C
import os
import secrets
import stat
import subprocess
import threading
import time
import winreg as R
from ctypes import wintypes as W

import dupcore
import phonecore
from logs import log

NAV, THUMB = "{7B0F2C3E-52A4-4C5B-8E0B-2D7C9A61D001}", "{7B0F2C3E-52A4-4C5B-8E0B-2D7C9A61D002}"
MEDIA = set(dupcore.IMAGE_EXT) | set(dupcore.VIDEO_EXT)       # остального в папке не бывает: «снимок.jpg.exe» с телефона открылся бы программой
KEEP = 24 * 3600                 # столько секунд просмотренное лежит на диске
SILENT = 45                      # столько ждём байты: своё терпение у Windows — минута
CHUNK = 1 << 20                  # кратно 4 КБ — так требует Windows
SIDE = 512                       # картинки для Проводника; у галереи — свой размер, ответы не путаются
THUMB_WAIT = 8.0
OFFLINE, DENIED, BROKEN = 0xC000CF11, 0xC000CF18, 0xC000CF12     # нет связи; нельзя; не вышло
RECALL, PINNED = 0x400000, 0x80000

L, P = C.c_longlong, C.c_void_p
HR = C.c_long


class GUID(C.Structure):
    _fields_ = [("raw", C.c_ubyte * 16)]


class _Reg(C.Structure):
    _fields_ = [("size", C.c_ulong), ("name", W.LPCWSTR), ("ver", W.LPCWSTR), ("rid", P), ("ridn", W.DWORD), ("fid", P), ("fidn", W.DWORD), ("guid", GUID)]


class _Pol(C.Structure):
    _fields_ = [("size", C.c_ulong), ("hyd", C.c_ushort), ("hydm", C.c_ushort), ("pop", C.c_ushort), ("popm", C.c_ushort), ("insync", W.DWORD),
                ("hard", W.DWORD), ("mgmt", W.DWORD)]


class _Info(C.Structure):
    _fields_ = [("size", W.DWORD), ("conn", L), ("ctx", P), ("vg", W.LPCWSTR), ("vd", W.LPCWSTR), ("vs", W.DWORD), ("rootid", L), ("rid", P),
                ("ridn", W.DWORD), ("fileid", L), ("fsize", L), ("fid", P), ("fidn", W.DWORD), ("path", W.LPCWSTR), ("transfer", L), ("prio", C.c_ubyte),
                ("corr", P), ("proc", P), ("req", L)]


class _Fetch(C.Structure):
    _fields_ = [("flags", W.DWORD), ("off", L), ("len", L), ("ooff", L), ("olen", L), ("last", L), ("why", W.DWORD)]


class _Par(C.Structure):
    _fields_ = [("size", C.c_ulong), ("fetch", _Fetch)]


_CB = C.WINFUNCTYPE(None, C.POINTER(_Info), C.POINTER(_Par))


class _Row(C.Structure):
    _fields_ = [("type", W.DWORD), ("cb", _CB)]


class _Op(C.Structure):
    _fields_ = [("size", C.c_ulong), ("type", W.DWORD), ("conn", L), ("transfer", L), ("corr", P), ("status", P), ("req", L)]


class _Data(C.Structure):
    _fields_ = [("flags", W.DWORD), ("st", C.c_long), ("buf", P), ("off", L), ("len", L)]


class _DataPar(C.Structure):
    _fields_ = [("size", C.c_ulong), ("data", _Data)]


class _Ack(C.Structure):
    _fields_ = [("flags", W.DWORD), ("st", C.c_long)]


class _AckPar(C.Structure):
    _fields_ = [("size", C.c_ulong), ("pad", C.c_ulong), ("ack", _Ack)]


class _Meta(C.Structure):
    _fields_ = [("ct", L), ("at", L), ("wt", L), ("ch", L), ("attr", W.DWORD), ("fsize", L)]


class _Place(C.Structure):
    _fields_ = [("name", W.LPCWSTR), ("meta", _Meta), ("fid", P), ("fidn", W.DWORD), ("flags", W.DWORD), ("res", C.c_long), ("usn", L)]


def _signed(x):
    return x - (1 << 32) if x >> 31 else x


def _guid(s):
    g = GUID()
    C.windll.ole32.CLSIDFromString(W.LPCWSTR(s), C.byref(g))
    return g


def _dll():
    return C.WinDLL("cldapi")                            # Windows 10 1709 и новее; нет — папки просто не будет


def _hr(r, what):
    if r < 0:
        raise OSError(f"{what}: 0x{r & 0xffffffff:08x} {C.FormatError(r & 0xffff)}")


def _time(ms):
    return int(ms * 10_000 + 116444736000000000)


def possible():
    try:
        _dll().CfRegisterSyncRoot
        return True
    except (OSError, AttributeError):
        return False


# ---------------------------------------------------------------- имена

def safe(name, spare):
    """Имя папки телефона или альбома: без пути и того, что Windows не примет."""
    return phonecore.clean_name(name) if name.strip(" .") else spare


def layout(shots, title):
    """Снимки телефона → {относительный путь: снимок}. Одинаковые имена в одном альбоме — «имя (2)», старшему номеру — позже: пути не скачут."""
    out, taken = {}, set()
    for s in sorted(shots, key=lambda s: s.id):
        stem, ext = os.path.splitext(phonecore.clean_name(s.name))
        if ext.lower() not in MEDIA or not s.size:
            continue
        album, n = safe(title(s.album), "Без альбома"), 1
        rel = os.path.join(album, stem + ext)
        while rel.casefold() in taken:
            n += 1
            rel = os.path.join(album, f"{stem} ({n}){ext}")
        taken.add(rel.casefold())
        out[rel] = s
    return out


# ---------------------------------------------------------------- реестр: место слева и кто даёт картинки

class Entry:
    """Запись о папке для Проводника. Всё — в разделах, куда обычный пользователь пишет сам; remove() убирает без следа."""

    SYNC = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\SyncRootManager"
    CLS = r"Software\Classes\CLSID"
    SPACE = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Desktop\NameSpace"
    HIDE = r"Software\Microsoft\Windows\CurrentVersion\Explorer\HideDesktopIcons\NewStartPanel"

    def __init__(self, root, icon, name="Duplio"):
        self.root, self.icon, self.name = root, icon, name
        self.sid = _sid()
        self.id = f"Duplio!{self.sid}!phones"

    def _put(self, hive, path, vals):
        with R.CreateKeyEx(hive, path, 0, R.KEY_SET_VALUE | R.KEY_CREATE_SUB_KEY) as k:
            for n, v in vals.items():
                R.SetValueEx(k, n, 0, R.REG_DWORD if isinstance(v, int) else R.REG_EXPAND_SZ if v.startswith("%") else R.REG_SZ, v)

    def _drop(self, hive, path):
        try:
            with R.OpenKey(hive, path, 0, R.KEY_READ) as k:
                subs = [R.EnumKey(k, n) for n in range(R.QueryInfoKey(k)[0])]
            for s in subs:
                self._drop(hive, path + "\\" + s)
            R.DeleteKey(hive, path)
        except FileNotFoundError:
            pass

    def write(self):
        me, nav = R.HKEY_CURRENT_USER, f"{self.CLS}\\{NAV}"
        self._put(me, nav, {"": self.name, "System.IsPinnedToNameSpaceTree": 1, "SortOrderIndex": 0x42})
        self._put(me, nav + r"\DefaultIcon", {"": self.icon})
        self._put(me, nav + r"\InProcServer32", {"": r"%SystemRoot%\system32\shell32.dll"})
        self._put(me, nav + r"\Instance", {"CLSID": "{0E5AAE11-A475-4c5b-AB00-C66DE400274E}"})      # «папка из файловой системы»
        self._put(me, nav + r"\Instance\InitPropertyBag", {"Attributes": 0x11, "TargetFolderPath": self.root})
        self._put(me, nav + r"\ShellFolder", {"FolderValueFlags": 0x28, "Attributes": 0xF080004D})
        self._put(me, f"{self.SPACE}\\{NAV}", {"": self.name})
        self._put(me, self.HIDE, {NAV: 1})               # на рабочем столе значок не нужен
        self._put(me, f"{self.CLS}\\{THUMB}", {"": "Duplio: картинки"})
        self._put(R.HKEY_LOCAL_MACHINE, f"{self.SYNC}\\{self.id}", {"DisplayNameResource": self.name, "IconResource": self.icon, "Flags": 34,
                                                                  "NamespaceCLSID": NAV, "ThumbnailProvider": THUMB, "ProtectionMode": "Personal"})
        self._put(R.HKEY_LOCAL_MACHINE, f"{self.SYNC}\\{self.id}\\UserSyncRoots", {self.sid: self.root})
        self.tell()

    def remove(self):
        for hive, path in ((R.HKEY_CURRENT_USER, f"{self.SPACE}\\{NAV}"), (R.HKEY_CURRENT_USER, f"{self.CLS}\\{NAV}"),
                           (R.HKEY_CURRENT_USER, f"{self.CLS}\\{THUMB}"), (R.HKEY_LOCAL_MACHINE, f"{self.SYNC}\\{self.id}")):
            try:
                self._drop(hive, path)
            except OSError as e:
                log.warning("Проводник: запись не убралась: %s", e)
        try:
            with R.OpenKey(R.HKEY_CURRENT_USER, self.HIDE, 0, R.KEY_SET_VALUE) as k:
                R.DeleteValue(k, NAV)
        except OSError:
            pass
        self.tell()

    @staticmethod
    def tell():
        C.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)


def _sid():
    out = subprocess.run([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "whoami.exe"), "/user", "/fo", "csv", "/nh"],
                         capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout.decode("ascii", "replace")
    return out.strip().rsplit('"', 2)[-2]


# ---------------------------------------------------------------- папка

class _Load:
    """Один файл едет с телефона, всегда с начала и до конца. Windows просит его кусками, в несколько потоков и повторно:
    куски (needs) ждут, пока до них дойдёт. at — сколько уже отдано."""

    def __init__(self, job, phone, i, size):
        self.job, self.phone, self.id, self.size = job, phone, i, size
        self.at, self.rest, self.seen, self.busy = 0, b"", time.monotonic(), False
        self.conn = self.transfer = self.req = 0         # последняя просьба Windows: по ней и отдаём
        self.needs, self.late = [], []                   # [(от, до)]; late — просят то, что уже проехало: повезём ещё раз


class Cloud:
    """Папка root. ask(телефон, просьба, номер) → bool — попросить содержимое, stop(телефон, просьба) — больше не нужно."""

    def __init__(self, root, ask, stop, names=None):
        self.root, self.ask, self.stop_phone = root, ask, stop
        self.names = dict(names or {})   # номер телефона → его папка: та же и после перезапуска
        self.lock = threading.RLock()
        self.conn = None
        self.phones = {}                 # номер телефона → (имя папки, {относительный путь: снимок})
        self.pulls = {}                  # просьба → _Load
        self.used = {}                   # путь → когда просмотрели: через KEEP уйдёт с диска
        self._over = threading.Event()
        self._dll = _dll()

    # ---------- включить и выключить

    def start(self):
        os.makedirs(self.root, exist_ok=True)
        ident = b"Duplio"
        buf = C.create_string_buffer(ident, len(ident))
        reg = _Reg(C.sizeof(_Reg), "Duplio", "1", C.cast(buf, P), len(ident), None, 0, _guid(NAV))
        pol = _Pol(C.sizeof(_Pol), 1, 0, 3, 0, 0, 0, 0)      # содержимое — по просьбе; список раскладываем сами
        _hr(self._dll.CfRegisterSyncRoot(W.LPCWSTR(self.root), C.byref(reg), C.byref(pol), 1 | 2 | 4), "папка не зарегистрировалась")
        self._table = (_Row * 5)(_Row(0, _CB(self._fetch)), _Row(2, _CB(self._cancelled)), _Row(9, _CB(lambda i, p: self._deny(i, 6))),
                                 _Row(11, _CB(lambda i, p: self._deny(i, 7))), _Row(0xffffffff, _CB()))
        conn = L()
        _hr(self._dll.CfConnectSyncRoot(W.LPCWSTR(self.root), self._table, None, 4, C.byref(conn)), "папка не подключилась")
        self.conn = conn
        self._over.clear()
        threading.Thread(target=self._keeper, daemon=True).start()

    def stop(self):
        """Программа закрывается: файлы видны и дальше, но новое не откроется, пока она не вернётся."""
        self._over.set()
        with self.lock:
            jobs = list(self.pulls)
        for j in jobs:
            self.fail(j)
        conn, self.conn = self.conn, None
        if conn is not None:
            self._dll.CfDisconnectSyncRoot(conn)

    def remove(self):
        """Выключили совсем. Стираем только своё: положенное сюда человеком остаётся."""
        self.stop()
        self._clean(self.root)
        self._dll.CfUnregisterSyncRoot(W.LPCWSTR(self.root))
        try:
            os.rmdir(self.root)
        except OSError:
            pass

    # ---------- что лежит

    def mine(self, path):
        """Файл поставили мы, и с тех пор его не правили: такой можно убрать."""
        class Basic(C.Structure):
            _fields_ = [("pin", W.DWORD), ("sync", W.DWORD), ("file", L), ("root", L), ("n", W.DWORD), ("id", C.c_char * 200)]
        h = self._open(path, 0x80)
        if h is None:
            return False
        try:
            b, n = Basic(), W.DWORD()
            r = self._dll.CfGetPlaceholderInfo(W.HANDLE(h), 0, C.byref(b), C.sizeof(b), C.byref(n))
            return (r >= 0 or r & 0xffff == 234) and b.sync == 1
        finally:
            C.windll.kernel32.CloseHandle(W.HANDLE(h))

    @staticmethod
    def _open(path, access):
        k = C.WinDLL("kernel32")
        k.CreateFileW.restype = P
        h = k.CreateFileW(W.LPCWSTR(path), access, 7, None, 3, 0x00200000 | 0x02000000, None)      # сам файл, а не его содержимое
        return None if h in (None, P(-1).value) else h

    def _clean(self, top, keep=()):
        """Убрать свои файлы, кроме keep, и опустевшие папки."""
        for base, dirs, names in os.walk(top, topdown=False):
            for n in names:
                p = os.path.join(base, n)
                if p.casefold() not in keep and self.mine(p):
                    try:
                        os.remove(p)
                    except OSError as e:                 # открыт прямо сейчас — уберём в другой раз
                        log.info("Проводник: файл занят (%s)", type(e).__name__)
            if base != self.root:
                try:
                    os.rmdir(base)
                except OSError:
                    pass

    def files(self, phone, name, shots, title=lambda a: a):
        """Снимки телефона — в его папку: новое добавить, пропавшее и изменившееся убрать."""
        with self.lock:
            other = {n.casefold() for p, n in self.names.items() if p != phone}
            stem, n = safe(name, "Телефон"), 1
            folder = self.names.get(phone) or stem
            while folder.casefold() in other:
                n += 1
                folder = f"{stem} ({n})"
            self.names[phone] = folder
            was, now = self.phones.get(phone, (folder, {}))[1], layout(shots, title)
            self.phones[phone] = folder, now
            top = os.path.join(self.root, folder)
            os.makedirs(top, exist_ok=True)
            if not was:                                  # первый раз после запуска: на диске могло остаться прежнее
                self._clean(top, {os.path.join(top, r).casefold() for r, s in now.items() if self._same(os.path.join(top, r), s)})
            else:
                for r, s in was.items():
                    p = os.path.join(top, r)
                    if now.get(r) != s and os.path.lexists(p) and self.mine(p):
                        try:
                            os.remove(p)
                        except OSError as e:
                            log.info("Проводник: файл занят (%s)", type(e).__name__)
            todo = {}
            for r, s in now.items():
                if was.get(r) != s and not os.path.lexists(os.path.join(top, r)):
                    todo.setdefault(os.path.dirname(r), []).append((os.path.basename(r), s))
            for album, rows in todo.items():
                self._place(os.path.join(top, album), phone, rows)
            for album in {os.path.dirname(r) for r in was} - {os.path.dirname(r) for r in now}:
                try:
                    os.rmdir(os.path.join(top, album))
                except OSError:
                    pass

    @staticmethod
    def _same(path, s):
        try:
            st = os.lstat(path)
            return st.st_size == s.size and abs(st.st_mtime - s.mtime / 1000) < 2
        except OSError:
            return False

    def _place(self, folder, phone, rows):
        os.makedirs(folder, exist_ok=True)
        for at in range(0, len(rows), 500):
            part = rows[at:at + 500]
            ids = [f"{phone}.{s.id}".encode() for _n, s in part]
            bufs = [C.create_string_buffer(b, len(b)) for b in ids]
            arr = (_Place * len(part))(*[_Place(n, _Meta(_time(s.when), _time(s.mtime), _time(s.mtime), _time(s.mtime), 0x80, s.size), C.cast(b, P), len(i), 2, 0, 0)
                                         for (n, s), b, i in zip(part, bufs, ids)])
            done = W.DWORD()
            r = self._dll.CfCreatePlaceholders(W.LPCWSTR(folder), arr, len(part), 0, C.byref(done))
            if r < 0:
                log.warning("Проводник: разложено %d из %d, 0x%08x", done.value, len(part), r & 0xffffffff)

    def forget(self, phone):
        """Телефон отключили — его папки больше нет."""
        with self.lock:
            self.phones.pop(phone, None)
            folder = self.names.pop(phone, "")
            if folder:
                self._clean(os.path.join(self.root, folder))

    def find(self, path):
        """Путь → (телефон, снимок) или None."""
        rel = os.path.relpath(path, self.root) if path.casefold().startswith(self.root.casefold() + os.sep) else ""
        top, _, rest = rel.partition(os.sep)
        with self.lock:
            for phone, (folder, files) in self.phones.items():
                if folder.casefold() == top.casefold():
                    s = files.get(rest) or next((s for r, s in files.items() if r.casefold() == rest.casefold()), None)
                    return (phone, s) if s else None
        return None

    # ---------- содержимое: зовёт Windows, из своих потоков

    def _fetch(self, info, par):
        try:
            i, f = info.contents, par.contents.fetch
            phone, _, num = C.string_at(i.fid, i.fidn).decode().partition(".")
            need, ask = (f.off, f.off + f.len), None
            with self.lock:
                p = next((x for x in self.pulls.values() if (x.phone, x.id, x.size) == (phone, int(num), i.fsize)), None)
                if p is None:
                    p = ask = self._new(phone, int(num), i.fsize)
                p.conn, p.transfer, p.req = i.conn, i.transfer, i.req
                (p.late if f.off < p.at else p.needs).append(need)
                self.used[os.path.join(i.vd or "", (i.path or "").lstrip("\\"))] = time.time()
            if ask:
                self._go(ask)
        except Exception:                                # из обратного вызова Windows ошибку не выпустить
            log.exception("Проводник: просьба о файле")

    def _new(self, phone, i, size):
        p = _Load(secrets.token_hex(8), phone, i, size)
        self.pulls[p.job] = p
        return p

    def _go(self, p):
        if self._over.is_set() or not self.ask(p.phone, p.job, p.id):
            self.fail(p.job)

    def _cancelled(self, info, par):
        """Человек нажал крестик на полоске хода. Отменить могут и один кусок — остальные ждут дальше."""
        try:
            f = par.contents.fetch if par else None
            gone = []
            with self.lock:
                for p in [p for p in self.pulls.values() if p.transfer == info.contents.transfer]:
                    if f is not None and f.len > 0:
                        p.needs, p.late = ([n for n in x if n[1] <= f.off or n[0] >= f.off + f.len] for x in (p.needs, p.late))
                    else:
                        p.needs, p.late = [], []
                    if not p.needs and not p.late:
                        gone.append(self.pulls.pop(p.job))
            for p in gone:
                self.stop_phone(p.phone, p.job)
        except Exception:
            log.exception("Проводник: отмена")

    def _deny(self, info, kind):
        try:
            i = info.contents
            op, par = _Op(C.sizeof(_Op), kind, i.conn, i.transfer, None, None, i.req), _AckPar(C.sizeof(_AckPar), 0, _Ack(0, _signed(DENIED)))
            self._dll.CfExecute(C.byref(op), C.byref(par))
        except Exception:
            log.exception("Проводник: запрет")

    def _send(self, p, at, data, status=0, n=0):
        """Кусок файла с места at — Windows; без data — отказ на n байт."""
        buf = C.create_string_buffer(data, len(data)) if data else None
        op = _Op(C.sizeof(_Op), 0, p.conn, p.transfer, None, None, p.req)
        par = _DataPar(C.sizeof(_DataPar), _Data(0, _signed(status), C.cast(buf, P) if buf else None, at, len(data) or n))
        return self._dll.CfExecute(C.byref(op), C.byref(par)) >= 0

    def accept(self, job, i, size):
        """Телефон принёс файл: ждём ли его, и того ли он размера — на телефоне могли поправить."""
        with self.lock:
            p = self.pulls.get(job)
            if p is None or p.id != i or p.busy:
                return False
            p.busy = size == p.size
        if not p.busy:
            self.fail(job, BROKEN)
        return p.busy

    def write(self, job, data):
        """Следующий кусок файла, подряд. False — больше не нужно."""
        with self.lock:
            p = self.pulls.get(job)
        if p is None:
            return False
        p.seen, p.rest = time.monotonic(), p.rest + data
        whole = p.at + len(p.rest) >= p.size
        n = len(p.rest) if whole else len(p.rest) // CHUNK * CHUNK      # не по границе Windows не возьмёт
        if n:
            part, p.rest = p.rest[:n], p.rest[n:]
            for at in range(0, n, CHUNK):
                piece, key = part[at:at + CHUNK], p.transfer
                if not self._send(p, p.at, piece) and (p.transfer == key or not self._send(p, p.at, piece)):      # файл закрыли и открыли снова — просьба уже другая
                    self.fail(job, BROKEN)
                    return False
                with self.lock:
                    p.at += len(piece)
                    p.needs = [x for x in p.needs if x[1] > p.at]
                self._dll.CfReportProviderProgress(L(p.conn), L(p.transfer), L(p.size), L(p.at))      # полоска хода у Проводника
        if whole:
            self._done(p)
        return True

    def _done(self, p):
        """Приехал весь. Просили то, что уже проехало, — ещё раз с начала."""
        with self.lock:
            self.pulls.pop(p.job, None)
            again = None
            if p.late or p.needs:
                again = self._new(p.phone, p.id, p.size)
                again.conn, again.transfer, again.req, again.needs = p.conn, p.transfer, p.req, p.late + p.needs
        if again:
            self._go(again)

    def fail(self, job, status=OFFLINE):
        """Не приедет: программа, открывшая файл, получит понятную ошибку, а не будет ждать."""
        with self.lock:
            p = self.pulls.pop(job, None)
        if p is not None:
            for a, b in p.needs + p.late:
                self._send(p, a, b"", status, b - a)
            self.stop_phone(p.phone, job)

    def lost(self, phone):
        """Связь с телефоном пропала."""
        with self.lock:
            jobs = [j for j, p in self.pulls.items() if p.phone == phone]
        for j in jobs:
            self.fail(j)

    # ---------- место на диске

    def _keeper(self):
        due = 0.0
        while not self._over.wait(5):
            with self.lock:
                late = [j for j, p in self.pulls.items() if time.monotonic() - p.seen > SILENT]
            for j in late:
                self.fail(j)
            if time.monotonic() >= due:
                due = time.monotonic() + 1800
                try:
                    self.tidy()
                except OSError as e:
                    log.info("Проводник: уборка не вышла: %s", e)

    def tidy(self, now=None):
        """Просмотренное давно — снова только на телефоне. «Всегда сохранять на устройстве» и правленое не трогаем."""
        now, n = now or time.time(), 0
        for base, _dirs, names in os.walk(self.root):
            for name in names:
                p = os.path.join(base, name)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if st.st_file_attributes & (RECALL | PINNED) or now - self.used.setdefault(p, now) < KEEP or not self.mine(p):
                    continue
                n += self.free(p)
        return n

    def free(self, path):
        h = self._open(path, 0x40000000 | 0x80)
        if h is None:
            return False
        try:
            return self._dll.CfDehydratePlaceholder(W.HANDLE(h), L(0), L(-1), 0, None) >= 0
        finally:
            C.windll.kernel32.CloseHandle(W.HANDLE(h))


# ---------------------------------------------------------------- картинки

class Thumbs:
    """Картинки с телефона для Проводника: он спрашивает по одной и ждёт, просим пачками. ask(телефон, [номера]) → bool."""

    def __init__(self, ask):
        self.ask, self.cond = ask, threading.Condition()
        self.want, self.have, self.wait = {}, {}, {}      # телефон → номера; (телефон, номер) → JPEG; сколько ждут

    def get(self, phone, i):
        key, end = (phone, i), time.monotonic() + THUMB_WAIT
        with self.cond:
            first = not self.want.get(phone)
            self.want.setdefault(phone, set()).add(i)
            self.wait[key] = self.wait.get(key, 0) + 1
        if first:
            time.sleep(0.03)                             # соседние вопросы приходят разом
            with self.cond:
                ids = sorted(self.want.pop(phone, ()))
            for at in range(0, len(ids), 12):
                if not self.ask(phone, ids[at:at + 12]):
                    self.put(phone, {n: b"" for n in ids[at:at + 12]})
        with self.cond:
            self.cond.wait_for(lambda: key in self.have, max(0, end - time.monotonic()))
            jpeg = self.have.get(key, b"")
            self.wait[key] -= 1
            if not self.wait[key]:
                self.wait.pop(key)
                self.have.pop(key, None)                 # дальше картинку помнит сам Проводник
            return jpeg

    def put(self, phone, got):
        with self.cond:
            self.have.update({(phone, i): b for i, b in got.items() if (phone, i) in self.wait})
            self.cond.notify_all()


_QI, _REF = C.WINFUNCTYPE(HR, P, P, C.POINTER(P)), C.WINFUNCTYPE(C.c_ulong, P)
_INIT, _GET = C.WINFUNCTYPE(HR, P, P, W.DWORD), C.WINFUNCTYPE(HR, P, W.UINT, C.POINTER(P), C.POINTER(W.DWORD))
_MAKE, _LOCK = C.WINFUNCTYPE(HR, P, P, P, C.POINTER(P)), C.WINFUNCTYPE(HR, P, W.BOOL)
E_FAIL, E_NOINTERFACE = _signed(0x80004005), _signed(0x80004002)


class _Bmi(C.Structure):
    _fields_ = [("size", W.DWORD), ("w", C.c_long), ("h", C.c_long), ("planes", W.WORD), ("bits", W.WORD), ("comp", W.DWORD), ("img", W.DWORD), ("x", C.c_long),
                ("y", C.c_long), ("used", W.DWORD), ("imp", W.DWORD), ("pal", W.DWORD * 3)]


def bitmap(jpeg, side):
    """JPEG → картинка Windows не больше side или None."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    import pictures
    img = pictures.jpeg(jpeg)
    if img.isNull():
        return None
    if max(img.width(), img.height()) > side:
        img = img.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    img = img.convertToFormat(QImage.Format_RGB32)
    make, bits = C.windll.gdi32.CreateDIBSection, P()
    make.restype = P
    m = make(None, C.byref(_Bmi(C.sizeof(_Bmi), img.width(), -img.height(), 1, 32, 0, 0, 0, 0, 0, 0)), 0, C.byref(bits), None, 0)
    if m:
        C.memmove(bits, bytes(img.constBits()), img.sizeInBytes())
    return m


class Pictures:
    """COM-сервер картинок. Живёт, пока открыт Duplio; нет его — Проводник показывает обычные значки. jpeg(путь) → bytes."""

    def __init__(self, jpeg):
        self.jpeg = jpeg
        self.iid = {n: bytes(_guid(s).raw) for n, s in (("unk", "{00000000-0000-0000-C000-000000000046}"), ("fac", "{00000001-0000-0000-C000-000000000046}"),
                                                       ("thumb", "{e357fccd-a995-4576-b01f-234630154e96}"), ("item", "{7f73be3f-fb79-493c-a6c7-7ee14e245841}"))}
        self.live, self.lock = {}, threading.Lock()      # объекты, на которые смотрит Проводник: адрес → [счёт, всё, что держим]
        self._over = threading.Event()
        self._ready = threading.Event()
        self.ok = False

    def start(self):
        threading.Thread(target=self._serve, daemon=True).start()
        self._ready.wait(5)
        return self.ok

    def stop(self):
        self._over.set()

    def _serve(self):
        ole, cookie = C.windll.ole32, W.DWORD()
        ole.CoInitializeEx(None, 0)
        try:
            fac = self._factory()
            r = ole.CoRegisterClassObject(C.byref(_guid(THUMB)), P(fac), 4, 1, C.byref(cookie))
            self.ok = r >= 0
            if not self.ok:
                log.warning("Проводник: картинок не будет, 0x%08x", r & 0xffffffff)
            self._ready.set()
            self._over.wait()
            if self.ok:
                ole.CoRevokeClassObject(cookie)
        finally:
            self._ready.set()
            ole.CoUninitialize()

    def _build(self, *tables):
        """Объект с несколькими лицами: каждое — указатель на свою таблицу функций. Счёт ссылок общий."""
        hold, faces, cell = [], [], [1, None]

        def add(_s):
            with self.lock:
                cell[0] += 1
                return cell[0]

        def release(_s):
            with self.lock:
                cell[0] -= 1
                if not cell[0]:
                    for f in faces:
                        self.live.pop(f, None)
                    self.dead = (getattr(self, "dead", ()) + (cell,))[-64:]      # сейчас мы внутри самой функции — отпустим чуть позже
                return max(0, cell[0])
        both = [_REF(add), _REF(release)]
        for qi, *rest in tables:
            f = [qi, *both, *rest]
            t = (P * len(f))(*[C.cast(x, P) for x in f])
            o = (P * 1)(C.addressof(t))
            hold += [f, t, o]
            faces.append(C.addressof(o))
        cell[1] = hold
        with self.lock:
            for f in faces:
                self.live[f] = cell
        return faces, add

    def _factory(self):
        def qi(_s, iid, out):
            if C.string_at(iid, 16) not in (self.iid["unk"], self.iid["fac"]):
                out[0] = None
                return E_NOINTERFACE
            out[0] = me[0]
            add(None)
            return 0

        def make(_s, _outer, iid, out):
            try:
                return self._provider(iid, out)
            except Exception:
                log.exception("Проводник: картинка")
                return E_FAIL
        me, add = self._build((_QI(qi), _MAKE(make), _LOCK(lambda _s, _f: 0)))
        return me[0]

    def _provider(self, iid, out):
        path = [""]

        def qi(_s, i, o):
            b = C.string_at(i, 16)
            o[0] = faces[0] if b in (self.iid["unk"], self.iid["thumb"]) else faces[1] if b == self.iid["item"] else None
            if o[0] is None:
                return E_NOINTERFACE
            add(None)
            return 0

        def init(_s, item, _mode):
            try:
                name, table = P(), C.cast(C.cast(item, C.POINTER(P))[0], C.POINTER(P))
                r = C.WINFUNCTYPE(HR, P, C.c_int, C.POINTER(P))(table[5])(item, C.c_int(_signed(0x80058000)), C.byref(name))      # IShellItem::GetDisplayName, путь
                if r < 0:
                    return r
                path[0] = C.wstring_at(name.value)
                C.windll.ole32.CoTaskMemFree(name)
                return 0
            except Exception:
                return E_FAIL

        def get(_s, side, bmp, alpha):
            try:
                m = bitmap(self.jpeg(path[0]), max(16, min(side, 1024)))
                if not m:
                    return E_FAIL
                bmp[0], alpha[0] = m, 1                  # WTSAT_RGB
                return 0
            except Exception:
                log.exception("Проводник: картинка")
                return E_FAIL
        q = _QI(qi)
        faces, add = self._build((q, _GET(get)), (q, _INIT(init)))
        r = q(faces[0], iid, out)
        C.WINFUNCTYPE(C.c_ulong, P)(C.cast(C.cast(faces[0], C.POINTER(P))[0], C.POINTER(P))[2])(faces[0])      # свою ссылку отдали
        return r


class Service:
    """Папка целиком, без окна: списки с телефонов, содержимое, картинки. rc — phonecore.Receiver, icon — значок, title — имя альбома для людей,
    name — имя телефона по номеру, keep(names) — запомнить папки телефонов."""

    def __init__(self, rc, icon, title, name, keep, entry=Entry, pictures=Pictures):
        self.rc, self.icon, self.title, self.name, self.keep, self.entry, self.make_pictures = rc, icon, title, name, keep, entry, pictures
        self.cloud = self.pictures = None
        self.lists = {}                  # телефон → список снимков, как прислал
        self.thumbs = Thumbs(lambda phone, ids: self.able(phone) and rc.live.say(phone, {"do": "thumbs", "ids": ids, "side": SIDE}))
        self._work, self._due = threading.Condition(), {}

    @property
    def on(self):
        return self.cloud is not None

    def able(self, phone):
        """Телефон на связи, и его приложение так умеет (0.8.24)."""
        s = self.rc.live.about(phone) or {}
        return bool(s.get("on")) and "read" in s.get("can", ())

    def start(self, root, names=None):
        cloud = Cloud(root, self._ask, lambda phone, job: self.rc.live.say(phone, {"do": "readstop", "job": "x-" + job}), names)
        cloud.start()
        try:
            self.entry(root, self.icon).write()
        except OSError:
            cloud.remove()
            raise
        self.cloud = self.rc.cloud = cloud
        self.pictures = self.make_pictures(self._jpeg)
        self.pictures.start()
        threading.Thread(target=self._place, args=(cloud,), daemon=True).start()
        for p in list(self.rc.phones):
            self.linked(p["id"])
        log.info("Проводник: папка включена")

    def stop(self):
        """Duplio закрывается. Папка остаётся и оживёт вместе с ним."""
        cloud, self.cloud, self.rc.cloud = self.cloud, None, None
        if cloud is None:
            return None
        with self._work:
            self._work.notify_all()
        self.pictures.stop()
        cloud.stop()
        return cloud

    def remove(self):
        """Выключили: папки больше нет, на телефонах всё на месте."""
        cloud = self.stop()
        if cloud is not None:
            self.lists.clear()
            cloud.remove()
            self.entry(cloud.root, self.icon).remove()
            log.info("Проводник: папка убрана")

    def _ask(self, phone, job, i):
        return self.able(phone) and self.rc.live.say(phone, {"do": "read", "job": "x-" + job, "ids": [i]})

    def _jpeg(self, path):
        cloud = self.cloud
        got = cloud and cloud.find(path)
        return self.thumbs.get(got[0], got[1].id) if got else b""

    # ---------- что пришло с телефона: зовёт поток сервера

    def linked(self, phone):
        """Связь появилась или пропала."""
        cloud = self.cloud
        if cloud is None or not phone:
            return
        if self.able(phone):
            self.rc.live.say(phone, {"do": "list"})
        else:
            cloud.lost(phone)

    def gallery(self, phone, data):
        """Список или перемены. Перемены без списка — не о чем: сначала весь."""
        import gallerycore
        if self.cloud is None or "all" not in data and phone not in self.lists:
            return
        self.lists[phone] = gallerycore.merge(self.lists.get(phone, []), data)
        with self._work:
            self._due[phone] = self.lists[phone]
            self._work.notify_all()

    def got_thumbs(self, phone, side, got):
        if side == SIDE:
            self.thumbs.put(phone, got)

    def refused(self, job):
        """Телефон не отдал файл: его там уже нет."""
        if self.cloud is not None and job.startswith("x-"):
            self.cloud.fail(job[2:], BROKEN)

    def phones(self, ids):
        """Кто подключён. Отключённого телефона в папке быть не должно."""
        if self.cloud is None:
            return
        for p in set(self.cloud.names) - set(ids):
            self.lists.pop(p, None)
            self.cloud.forget(p)
            self.keep(dict(self.cloud.names))

    def _place(self, cloud):
        """Раскладывать тысячи файлов — в своём потоке; пришёл список новее — прежний уже не нужен."""
        while True:
            with self._work:
                self._work.wait_for(lambda: self._due or self.cloud is not cloud)
                if self.cloud is not cloud:
                    return
                phone, shots = self._due.popitem()
            if phone not in {p["id"] for p in self.rc.phones}:
                continue
            try:
                was, at = dict(cloud.names), time.monotonic()
                cloud.files(phone, self.name(phone), shots, self.title)
                if time.monotonic() - at > 1:
                    log.info("Проводник: разложил %d за %.1f с", len(shots), time.monotonic() - at)
                if cloud.names != was:
                    self.keep(dict(cloud.names))
            except OSError as e:
                log.warning("Проводник: не разложилось: %s", e)


def wipe(root, icon=""):
    """Удаляют программу: убрать папку и записи, даже если Duplio не запущен. Положенное в папку человеком остаётся."""
    Entry(root, icon).remove()
    if os.path.isdir(root) and possible():
        cloud = Cloud(root, lambda *a: False, lambda *a: None)
        cloud._clean(root)
        cloud._dll.CfUnregisterSyncRoot(W.LPCWSTR(root))
        try:
            os.rmdir(root)
        except OSError:
            pass


def default_root():
    """Папка в профиле. Занята чем-то своим у человека — рядом с другим именем."""
    home, n = os.path.expanduser("~"), 1
    while True:
        p = os.path.join(home, "Duplio" if n == 1 else f"Duplio ({n})")
        if not os.path.lexists(p) or os.path.isdir(p) and not os.listdir(p) and not os.lstat(p).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return p
        n += 1
