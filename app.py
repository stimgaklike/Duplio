"""Duplio — главное окно: вкладки «Дубликаты», «Сжатие», «Настройки», значок в трее, обновления."""

import ctypes
import getpass
import html
import os
import sys
import threading
import time

from PySide6.QtCore import QByteArray, QObject, QProcess, QTimer, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu, QProgressBar,
                               QPushButton, QSizePolicy, QStackedWidget, QSystemTrayIcon, QTextBrowser,
                               QVBoxLayout, QWidget)

import compcore
import convcore
import dlcore
import sitecore
import gallerycore
import dupcore
import i18n
import logs
import metacore
import reportcore
import settings
import startup
import theme
import ui_util as U
import updater
from brand import Brand
from glyphs import Rail, load_image_plugins
from i18n import tr
from logs import log
from version import VERSION

# Имя «почтового ящика» запущенной программы: второй запуск передаёт ему папку и закрывается.
INSTANCE_KEY = "Duplio-" + getpass.getuser()
# По этому имени установщик понимает, что программа открыта, и ждёт её закрытия.
APP_MUTEX = "DuplioAppMutex"
QUIT_REQUEST = "duplio:quit"      # установщик просит закрыться перед установкой (installer.iss); пути с «:» не бывает
CHECK_EVERY = 20 * 3600         # автоматическая проверка обновлений — не чаще раза в ~сутки


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


class UpdateBridge(QObject):
    found = Signal(object)          # Update или None
    failed = Signal(str)
    progress = Signal(object, object)
    downloaded = Signal(str)


class UpdateDialog(U.Modal):
    """Что нового → скачать (с прогрессом и проверкой) → установить и перезапустить."""

    WIDTH = 520

    def __init__(self, win, upd):
        super().__init__(win, "refresh", tr("Доступна версия {v}", v=upd.version))
        self.win, self.upd = win, upd
        self.path = None
        self.cancel = threading.Event()
        notes = QTextBrowser(objectName="notes")
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(updater.notes_for(upd.notes, i18n.LANG) or "—")
        notes.setFixedSize(self.WIDTH, 260)
        self.col.addWidget(notes)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.bar.hide()
        self.col.addWidget(self.bar)
        self.status = U.label("", "muted", wrap=True)
        self.status.setFixedWidth(self.WIDTH)
        self.status.setMinimumHeight(42)                 # под две строки: окно не прыгает, когда текст меняется
        self.col.addWidget(self.status)
        self.later = QPushButton(tr("Позже"))
        self.later.clicked.connect(self.reject)
        self.buttons.addWidget(self.later)
        self.go = QPushButton(tr("Обновить"), objectName="accent")
        self.go.setDefault(True)
        self.go.clicked.connect(self._go)
        self.buttons.addWidget(self.go)
        self.bridge = UpdateBridge()
        self.bridge.progress.connect(self._progress)
        self.bridge.downloaded.connect(self._downloaded)
        self.bridge.failed.connect(self._failed)

    def _go(self):
        if self.path:                       # уже скачано — ставим
            note = self.win.busy_note()
            text = (tr("Сейчас идёт поиск. Остановить его и обновиться сейчас? Найденное будет потеряно.")
                    if self.win.dups.busy else
                    tr("Сжатие ещё идёт или сжатые копии не заменили оригиналы. Обновиться сейчас? Готовые копии "
                       "пропадут."))
            if note and not U.ask_yes_no(self, text, yes=tr("Остановить и обновить"), no=tr("Позже")):
                return
            log.info("Обновление: запускаю установщик %s", self.path)
            try:
                updater.install(self.path, self.upd.sha256)
            except (OSError, ValueError) as e:
                log.warning("Обновление: установщик не запустился: %s", e)
                self.path = ""
                self._failed(tr("Скачанный файл повреждён (не совпала контрольная сумма). Попробуй ещё раз."))
                return
            self.win.quit_app(confirmed=True)
            return
        self.go.setEnabled(False)
        self.bar.show()

        def work():
            try:
                self.bridge.downloaded.emit(updater.download(self.upd, self.bridge.progress.emit, self.cancel))
            except updater.Cancelled:
                pass
            except ValueError:
                log.warning("Обновление: контрольная сумма не совпала")
                self.bridge.failed.emit(tr("Скачанный файл повреждён (не совпала контрольная сумма). "
                                           "Попробуй ещё раз."))
            except Exception as e:
                log.exception("Обновление: скачать не удалось")
                self.bridge.failed.emit(tr("Не удалось скачать обновление: {err}", err=e))
        threading.Thread(target=work, daemon=True).start()

    def _progress(self, done, total):
        if total:
            self.bar.setValue(int(1000 * done / total))
        self.status.setText(tr("Скачиваю обновление… {done} из {total}", done=dupcore.human_size(done),
                               total=dupcore.human_size(total or done)))

    def _downloaded(self, path):
        self.path = path
        self.bar.setValue(1000)
        self.status.setText(tr("Обновление скачано. Программа закроется, установит новую версию и откроется снова."))
        self.go.setText(tr("Установить и перезапустить"))
        self.go.setEnabled(True)

    def _failed(self, text):
        self.status.setText(text)
        self.bar.hide()
        self.go.setEnabled(True)

    def reject(self):
        self.cancel.set()
        super().reject()


class Tabs(QWidget):
    """Слева столбцом знак и вкладки (значок и подпись), справа — страница. Вкладки рисует glyphs.Rail."""

    def __init__(self, brand, colors):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.rail = QFrame(objectName="rail")
        col = QVBoxLayout(self.rail)
        col.setContentsMargins(0, 0, 1, 0)
        col.setSpacing(0)
        col.addWidget(brand)
        self.bar = Rail(colors)
        col.addWidget(self.bar, 1)                       # «Настройки» — внизу столбца
        row.addWidget(self.rail)
        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)
        self.bar.currentChanged.connect(self.stack.setCurrentIndex)

    def addTab(self, page, text, icon):
        self.stack.addWidget(page)
        self.bar.add(text, icon)

    def setCurrentWidget(self, page):
        self.bar.setCurrentIndex(self.stack.indexOf(page))

    def currentWidget(self):
        return self.stack.currentWidget()

    def tabText(self, i):
        return self.bar.tabText(i)

    def count(self):
        return self.bar.count()

    def tabBar(self):
        return self.bar


class MainWindow(QMainWindow):
    def __init__(self, cfg):
        super().__init__()
        from compress_page import CompressPage      # после выбора языка: тексты вкладок берутся при создании
        from convert_page import ConvertPage
        from download_page import DownloadPage
        from dups_page import DupsPage
        from meta_page import MetaPage
        from phone_page import PhonePage
        from settings_page import SettingsPage
        from thumbs import Thumbs
        load_image_plugins()
        U.install_hand_cursor(QApplication.instance())     # до создания вкладок: их кнопки тоже получат «пальчик»
        self.cfg = cfg
        self.quitting = False
        self.update_info = None
        self._manual_check = False
        self.setWindowTitle(U.APP_TITLE)
        self.icon = QIcon(resource("icon.ico"))
        self.setWindowIcon(self.icon)
        room = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1420, max(1040 + Rail.W, room.width() - 40)), min(880, max(700, room.height() - 40)))
        self.setMinimumSize(1040 + Rail.W, 700)            # страницам — те же 1040, что до столбца вкладок
        if room.width() < self.minimumWidth():             # маленький экран: теснее, зато окно не уходит за край
            self.setMinimumWidth(max(1040, room.width()))
        self.mode = theme.resolve(cfg.get("theme", "system"))
        self.colors = dict(theme.PALETTES[self.mode])
        self.thumbs = Thumbs(360)

        central = QWidget()
        col = QVBoxLayout(central)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.banner = self._build_banner()
        col.addWidget(self.banner)
        self.tabs = Tabs(self._brand(), self.colors)
        self.dups = DupsPage(cfg, self.thumbs, self.colors)
        self.compress = CompressPage(cfg, self.colors)
        self.convert = ConvertPage(cfg, self.colors)
        self.meta = MetaPage(cfg, self.colors)
        self.download = DownloadPage(cfg, self.colors)
        self.phone = PhonePage(cfg, self.colors, resource(os.path.join("phone", "page.html")),
                               resource(os.path.join("phone", "Duplio.apk")), resource("icon.ico"))
        self.settings = SettingsPage(cfg, self.colors)
        self.tabs.addTab(self.dups, tr("Дубликаты"), "copies")
        self.tabs.addTab(self.compress, tr("Сжатие"), "squeeze")
        self.tabs.addTab(self.convert, tr("Конвертация"), "swap")
        self.tabs.addTab(self.meta, tr("Метаданные"), "tag")
        self.tabs.addTab(self.download, tr("Скачать"), "down")
        self.tabs.addTab(self.phone, tr("С телефона"), "phone")
        self.tabs.addTab(self.settings, tr("Настройки"), "gear")
        col.addWidget(self.tabs, 1)
        self.setCentralWidget(central)
        # Перетаскивание файлов и папок на окно: подсказка поверх, пока тащат (drop_plan решает, куда что).
        self.setAcceptDrops(True)
        self.drop_hint = QLabel(central, objectName="dropHint", alignment=Qt.AlignCenter, wordWrap=True)
        self.drop_hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.drop_hint.hide()

        self.dups.title_changed.connect(self._title)
        self.dups.settings_changed.connect(lambda: settings.save(self.cfg))
        self.dups.finished.connect(self._scan_finished)
        self.compress.title_changed.connect(self._title)
        self.compress.go_settings.connect(lambda: self.tabs.setCurrentWidget(self.settings))
        self.compress.settings_changed.connect(lambda: settings.save(self.cfg))
        self.compress.finished.connect(self._compress_finished)
        self.convert.title_changed.connect(self._title)
        self.convert.go_settings.connect(lambda: self.tabs.setCurrentWidget(self.settings))
        self.convert.settings_changed.connect(lambda: settings.save(self.cfg))
        self.convert.finished.connect(self._convert_finished)
        self.meta.title_changed.connect(self._title)
        self.meta.settings_changed.connect(lambda: settings.save(self.cfg))
        self.download.title_changed.connect(self._title)
        self.download.settings_changed.connect(lambda: settings.save(self.cfg))
        self.download.send.connect(self._send_to)
        self.phone.title_changed.connect(self._title)
        self.phone.settings_changed.connect(lambda: settings.save(self.cfg))
        self.phone.send.connect(self._send_to)
        self.phone.finished.connect(self._phone_finished)
        self.settings.theme_changed.connect(self.apply_theme)
        self.settings.restart_requested.connect(self.restart)
        self.settings.check_updates_requested.connect(lambda: self.check_updates(manual=True))
        self.upd_bridge = UpdateBridge()
        self.upd_bridge.found.connect(self._update_found)
        self.upd_bridge.failed.connect(self._update_failed)
        self.settings.open_logs_requested.connect(lambda: U.open_file(logs.DIR))
        self.settings.report_requested.connect(self.report)
        self.marker = QTimer(self, interval=300)
        self.marker.timeout.connect(self._show_marks)
        self.marker.start()
        self.tabs.tabBar().currentChanged.connect(lambda _i: self._show_marks())
        self._build_tray()
        self.apply_theme()
        self._crash_shown = False
        logs.on_crash(self._crashed)

    def _crashed(self, err):
        """Неожиданная ошибка: сказать об этом и показать, где журнал. Один раз — без лавины окон."""
        if self._crash_shown:
            return
        self._crash_shown = True
        if U.ask_yes_no(self, tr("Что-то пошло не так: {err}\n\nПодробности записаны в журнал. "
                                 "Программа продолжит работать.", err=err),
                        yes=tr("Открыть журнал"), no=tr("Закрыть")):
            U.open_file(logs.DIR)
        self._crash_shown = False

    def _show_marks(self):
        """Метки на вкладках: где идёт работа, где закончилась и где не вышло. Открыл вкладку — итог увиден."""
        rail, seen = self.tabs.tabBar(), self.isVisible() and not self.isMinimized()
        if not seen:                                     # в трее меток никто не видит — и работать не за чем
            return
        for i, page in enumerate((self.dups, self.compress, self.convert, self.meta, self.download, self.phone)):
            text = page.step_text.text()
            if page.busy or getattr(page, "surveying", False):
                top = page.bar.maximum() if hasattr(page.bar, "maximum") else 1000
                rail.set_mark(i, "work", round(page.bar.value() / top, 2) if top else None, text)
                continue
            if page.outcome and seen and self.tabs.currentWidget() is page:
                page.outcome = ""
            rail.set_mark(i, page.outcome, None, "" if not page.outcome else
                          tr("Остановилось из-за ошибки") if page.outcome == "fail" else text)

    def _brand(self):
        """Знак и название над вкладками."""
        box = Brand(resource(os.path.join("icons", "mark-64.png")))
        box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        row = QVBoxLayout(box)
        row.setContentsMargins(0, 14, 0, 14)
        row.setSpacing(0)
        row.addWidget(box.mark, 0, Qt.AlignHCenter)
        row.addWidget(U.label("Duplio", "brand"), 0, Qt.AlignHCenter)
        return box

    # ---------- обновления

    def _build_banner(self):
        banner = QFrame(objectName="banner")
        row = QHBoxLayout(banner)
        row.setContentsMargins(28, 10, 28, 10)
        row.setSpacing(12)
        self.banner_text = U.label("", "strong")
        row.addWidget(self.banner_text)
        notes = QPushButton(tr("Что нового"), objectName="link")
        notes.setCursor(Qt.PointingHandCursor)
        notes.clicked.connect(self.show_update)
        row.addWidget(notes)
        row.addStretch()
        later = QPushButton(tr("Позже"))
        later.clicked.connect(banner.hide)
        row.addWidget(later)
        go = QPushButton(tr("Обновить"), objectName="accent")
        go.clicked.connect(self.show_update)
        row.addWidget(go)
        banner.hide()
        return banner

    def check_updates(self, manual=False):
        if manual:
            self.settings.set_update_status(tr("Проверяю…"))
        self._manual_check = manual

        def work():
            try:
                upd = updater.check()
                log.info("Обновления: %s", f"доступна {upd.version}" if upd else "последняя версия")
                self.upd_bridge.found.emit(upd)
            except updater.Forged as e:
                log.error("Обновления: подпись версии %s не наша", e)
                self.upd_bridge.failed.emit(tr("Подпись новой версии не сошлась. Не ставь её и загляни сюда позже."))
            except Exception as e:
                log.warning("Обновления: проверка не удалась: %s", e)
                self.upd_bridge.failed.emit(str(e))
        threading.Thread(target=work, daemon=True).start()

    def report(self, fell=False):
        """«Сообщить о проблеме»; fell — прошлый запуск упал. Уходит только то, что человек отправит сам."""
        import report_dialog
        report_dialog.ask(self, self.phone.rc.phones, fell)

    def maybe_check_updates(self):
        if self.cfg.get("check_updates", True) and time.time() - self.cfg.get("last_update_check", 0) > CHECK_EVERY:
            self.check_updates()

    def _update_found(self, upd):
        self.update_info = upd
        self.cfg["last_update_check"] = int(time.time())     # только удачная проверка откладывает следующую
        settings.save(self.cfg)
        if upd is None:
            if self._manual_check:
                self.settings.set_update_status(tr("Установлена последняя версия."))
            return
        self.settings.set_update_status(tr("Доступна версия {v}", v=upd.version))
        self.banner_text.setText(tr("Доступна версия {v}", v=upd.version))
        self.banner.show()

    def _update_failed(self, err):
        if self._manual_check:
            self.settings.set_update_status(tr("Не удалось проверить обновления: {err}", err=err))

    def show_update(self):
        if self.update_info:
            dlg = UpdateDialog(self, self.update_info)
            dlg.setAttribute(Qt.WA_DeleteOnClose)
            dlg.exec()

    # ---------- трей

    def _build_tray(self):
        tray_icon = "tray-light-taskbar.ico" if theme.taskbar_light() else "tray-dark-taskbar.ico"
        self.tray = QSystemTrayIcon(QIcon(resource(os.path.join("icons", tray_icon))), self)
        self.tray.setToolTip(U.APP_TITLE)
        menu = QMenu()
        menu.addAction(tr("Открыть"), self.bring_back)
        menu.addSeparator()
        self.act_stop = menu.addAction(tr("Остановить поиск"), self.dups.stop_scan)
        self.act_stop_compress = menu.addAction(tr("Остановить сжатие"), self.compress.stop)
        self.act_stop_convert = menu.addAction(tr("Остановить конвертацию"), self.convert.stop)
        self.act_stop_meta = menu.addAction(tr("Остановить работу с метаданными"), self.meta.stop)
        self.act_phone = menu.addAction(tr("Принимать с телефона"), self.phone.toggle)
        self.act_phone.setCheckable(True)
        menu.addSeparator()
        menu.addAction(tr("Выход"), self.quit_app)
        menu.aboutToShow.connect(lambda: (self.act_stop.setVisible(self.dups.busy),
                                          self.act_stop_compress.setVisible(self.compress.busy),
                                          self.act_stop_convert.setVisible(self.convert.busy),
                                          self.act_stop_meta.setVisible(self.meta.busy),
                                          self.act_phone.setChecked(bool(self.cfg.get("phone_on")))))
        self.tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.bring_back() if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
            else None)
        self.tray_opens = ""                    # папка, которую откроет щелчок по уведомлению; пусто — окно
        self.tray.messageClicked.connect(self._tray_clicked)
        self.tray.show()

    def _notify(self, title, text, opens=""):
        self.tray_opens = opens
        self.tray.showMessage(title, text, self.icon, 8000)

    def _tray_clicked(self):
        if self.tray_opens and os.path.isdir(self.tray_opens):
            U.open_file(self.tray_opens)
        else:
            self.bring_back()

    def _title(self, text):
        self.setWindowTitle(text)
        self.tray.setToolTip(text)              # ход поиска виден и при наведении на значок в трее

    def bring_back(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _scan_finished(self, groups, size):
        if self.isVisible() and not self.isMinimized():
            return
        if groups:
            text = tr("Найдено групп копий: {n}. Можно освободить {size}.", n=i18n.num(groups),
                      size=dupcore.human_size(size))
        else:
            text = tr("Точных копий не нашлось.")
        self._notify(tr("Поиск завершён"), text)

    def _compress_finished(self, ready, size):
        if self.isVisible() and not self.isMinimized():
            return
        if ready:
            text = tr("Сжатые копии готовы: {n}. Можно освободить {size}.", n=i18n.num(ready),
                      size=dupcore.human_size(size))
        else:
            text = tr("Сжимать нечего: файлы уже сжаты хорошо.")
        self._notify(tr("Сжатие подготовлено"), text)

    def _convert_finished(self, ready, _size):
        if self.isVisible() and not self.isMinimized():
            return
        text = tr("Новые файлы готовы: {n}.", n=i18n.num(ready)) if ready else tr("Конвертировать нечего.")
        self._notify(tr("Конвертация подготовлена"), text)

    def _phone_finished(self, n, size, folder):
        if self.isVisible() and not self.isMinimized():
            return
        self._notify(tr("Принято с телефона"), tr("Файлов: {n} · {size}. Щёлкни, чтобы открыть папку.", n=i18n.num(n),
                                                  size=dupcore.human_size(size)), folder)

    def busy_note(self):
        """Что пропадёт при выходе: (текст для окна крестика, вопрос, кнопка «не закрывать») или None."""
        if self.dups.busy:
            return (True, tr("Идёт поиск. Закрыть программу и остановить его? Найденное будет потеряно."),
                    tr("Продолжить поиск"))
        if self.compress.busy:
            return (tr("Сейчас идёт сжатие — если закрыть программу, оно остановится, а готовые копии пропадут."),
                    tr("Идёт сжатие. Закрыть программу и остановить его? Готовые копии пропадут."),
                    tr("Продолжить сжатие"))
        if self.convert.busy:
            return (tr("Сейчас идёт конвертация — если закрыть программу, она остановится, а готовые файлы "
                       "пропадут."),
                    tr("Идёт конвертация. Закрыть программу и остановить её? Готовые файлы пропадут."),
                    tr("Продолжить конвертацию"))
        if self.download.busy:
            return (tr("Сейчас идёт скачивание — если закрыть программу, оно остановится. Уже скачанное "
                       "останется в папке."),
                    tr("Идёт скачивание. Закрыть программу и остановить его? Уже скачанное останется в папке."),
                    tr("Продолжить скачивание"))
        if self.phone.busy:
            return (tr("Сейчас идёт приём с телефона — если закрыть программу, он остановится. Принятое останется "
                       "в папке."),
                    tr("Идёт приём с телефона. Закрыть программу и остановить его? Принятое останется в папке."),
                    tr("Продолжить приём"))
        if self.meta.busy:
            return (tr("Сейчас идёт работа с метаданными — если закрыть программу, она остановится. "
                       "Уже готовые файлы останутся готовыми."),
                    tr("Идёт работа с метаданными. Закрыть программу и остановить её?"),
                    tr("Продолжить"))
        if self.compress.has_pending():
            return (tr("Сжатые копии ещё не заменили оригиналы — при закрытии они пропадут."),
                    tr("Сжатые копии ещё не заменили оригиналы. Закрыть программу? Они пропадут."),
                    tr("Не закрывать"))
        if self.convert.has_pending():
            return (tr("Новые файлы ещё не заменили оригиналы — при закрытии они пропадут."),
                    tr("Новые файлы ещё не заменили оригиналы. Закрыть программу? Они пропадут."),
                    tr("Не закрывать"))
        return None

    def quit_app(self, confirmed=False):
        """confirmed — про идущий поиск уже спросили (например, в окне обновления)."""
        self.quitting = True
        self._quit_confirmed = confirmed
        self.close()
        self._quit_confirmed = False

    def restart(self):
        """Перезапуск (например, после смены языка): новая копия поднимется, когда эта закроется."""
        if getattr(self, "server", None):
            self.server.close()
        if getattr(sys, "frozen", False):
            QProcess.startDetached(sys.executable, [])
        else:
            QProcess.startDetached(sys.executable, [os.path.abspath(__file__)])
        self.quit_app()

    def closeEvent(self, e):
        action = "quit" if self.quitting else self.cfg.get("close_action", "ask")
        warned = getattr(self, "_quit_confirmed", False)
        if action == "ask":
            warned = True                       # в окне вопроса про идущий поиск уже сказано
            note = self.busy_note()
            action, remember = U.ask_close(self, busy=note[0] if note else False)
            if action is None:                  # «Отмена» — окно остаётся
                e.ignore()
                return
            if remember:
                self.cfg["close_action"] = action
                settings.save(self.cfg)
                self.settings.show_close_action()
        note = None if warned else self.busy_note()
        if action == "quit" and note and not U.ask_yes_no(self, note[1], yes=tr("Закрыть"), no=note[2]):
            e.ignore()
            self.quitting = False
            return
        if action == "tray":
            e.ignore()
            self.hide()
            if not self.cfg.get("tray_hint_shown"):
                self._notify(U.APP_TITLE, tr("Программа свёрнута в трей и продолжает работать. Открыть — "
                                             "щелчок по значку, выйти — правой кнопкой → «Выход». "
                                             "Поменять можно в «Настройках»."))
                self.cfg["tray_hint_shown"] = True
                settings.save(self.cfg)
            return
        if self.dups.cancel:
            self.dups.cancel.set()
        for page in (self.compress, self.convert, self.download):
            if page.cancel:
                page.cancel.set()
        self.download.close_login()
        self.phone.shutdown()
        self.meta.finish_before_exit()          # замену, начатую на «Метаданных», не обрываем на середине
        compcore.clean_work()                   # сжатые копии, которые не заменили оригиналы, больше не нужны
        convcore.clean_work()
        metacore.clean_work()
        dlcore.clean_work()                     # недокачанные куски
        self.phone.gallery.films.close()        # иначе недокачанное видео занято нами же и не сотрётся
        from gallery_view import forget_copied
        forget_copied()
        settings.save(self.cfg)
        log.info("Выход")
        release_mutex()
        self.tray.hide()
        super().closeEvent(e)
        QApplication.instance().quit()

    # ---------- тема

    def apply_theme(self):
        self.mode = theme.resolve(self.cfg.get("theme", "system"))
        self.colors.clear()
        self.colors.update(theme.PALETTES[self.mode])     # тот же словарь — страницы видят новые цвета
        QApplication.instance().setStyleSheet(theme.stylesheet(self.colors, resource("icons")))
        theme.dark_title_bar(self, self.mode == "dark")
        if self.dups.groups:
            self.dups.clear_cards()
            self.dups.refresh()
        for page in (self.compress, self.convert):
            if page.ready:
                page.refresh()
            page.update()
        if self.meta.items:
            self.meta.refresh()
        self.meta.update()
        self.download.refresh()

    # ---------- второй запуск

    # ---------- перетаскивание

    @staticmethod
    def dropped_paths(mime):
        return [os.path.normpath(u.toLocalFile()) for u in mime.urls()
                if u.isLocalFile() and os.path.exists(u.toLocalFile())]

    def drop_plan(self, paths):
        """Куда пойдёт перетащенное: (вкладка, что сказать до броска, None) или (None, почему нельзя)."""
        cur = self.tabs.currentWidget()
        dirs = [p for p in paths if os.path.isdir(p)]
        files = [p for p in paths if not os.path.isdir(p)]
        media = compcore.wanted_ext({"photo", "video"})
        if cur in (self.settings, self.download, self.phone):  # там папок не берут — как с «Настроек»
            cur = self.compress if files and not dirs and all(
                os.path.splitext(p)[1].lower() in media for p in files) else self.dups
        if cur.busy:
            what = tr("поиск") if cur is self.dups else tr("сжатие") if cur is self.compress else \
                tr("конвертация") if cur is self.convert else tr("работа с метаданными")
            return None, tr("Сейчас идёт {what} — дождись конца или останови его.", what=what), ""
        if cur is self.dups:
            folder = dirs[0] if dirs else os.path.dirname(files[0])
            return (cur, tr("Отпусти — подставлю папку «{name}» в «Дубликаты»", name=os.path.basename(folder) or folder),
                    tr("Искать начну по кнопке «Начать поиск»."))
        if cur is self.meta:
            if len(dirs) == 1 and not files:
                return (cur, tr("Отпусти — подставлю папку «{name}» в «Метаданные»",
                                name=os.path.basename(dirs[0]) or dirs[0]),
                        tr("Проверю файлы по кнопке «Проверить файлы»."))
            parts = []
            if dirs:
                parts.append(f"{i18n.num(len(dirs))} {i18n.plural(len(dirs), 'папку|папки|папок', 'folder|folders')}")
            if files:
                parts.append(f"{i18n.num(len(files))} {i18n.plural(len(files), 'файл|файла|файлов', 'file|files')}")
            return (cur, tr("Отпусти — проверю только {what}", what=tr(" и ").join(parts)),
                    tr("Остальные файлы в папках не трону. Проверю по кнопке."))
        if cur is self.convert:
            if len(dirs) == 1 and not files:
                return (cur, tr("Отпусти — подставлю папку «{name}» в «Конвертацию»",
                                name=os.path.basename(dirs[0]) or dirs[0]),
                        tr("Новые файлы начну готовить по кнопке."))
            return (cur, tr("Отпусти — конвертирую только {what}", what=tr(" и ").join(self._drop_parts(dirs, files))),
                    tr("Остальные файлы в папках не трону. Новые файлы начну готовить по кнопке."))
        if len(dirs) == 1 and not files:
            return (cur, tr("Отпусти — подставлю папку «{name}» в «Сжатие»", name=os.path.basename(dirs[0]) or dirs[0]),
                    tr("Сжатые копии начну готовить по кнопке."))
        return (cur, tr("Отпусти — сожму только {what}", what=tr(" и ").join(self._drop_parts(dirs, files))),
                tr("Остальные файлы в папках не трону. Сжатые копии начну готовить по кнопке."))

    def _send_to(self, key, paths):
        """Скачанное или принятое — во вкладку «Сжатие» / «Конвертация» / «Метаданные»: только эти файлы, запуск — кнопкой там."""
        page = {"compress": self.compress, "convert": self.convert, "meta": self.meta}[key]
        if not paths:
            return
        if page.busy:
            what = tr("сжатие") if page is self.compress else tr("конвертация") if page is self.convert else \
                tr("работа с метаданными")
            U.warn(self, tr("Сейчас идёт {what} — дождись конца или останови его.", what=what))
            return
        log.info("Файлы → %s: %d", type(page).__name__, len(paths))
        self.tabs.setCurrentWidget(page)
        page.use_files(paths)

    @staticmethod
    def _drop_parts(dirs, files):
        """«2 папки», «3 файла» — что именно возьмёт вкладка из перетащенного."""
        parts = []
        if dirs:
            parts.append(f"{i18n.num(len(dirs))} {i18n.plural(len(dirs), 'папку|папки|папок', 'folder|folders')}")
        if files:
            parts.append(f"{i18n.num(len(files))} {i18n.plural(len(files), 'файл|файла|файлов', 'file|files')}")
        return parts

    def _show_drop_hint(self, title, sub=""):
        self.drop_hint_text = title               # без разметки — для журнала и тестов
        self.drop_hint.setText(f"{html.escape(title)}<div style='font-size:14px; font-weight:400; "
                               f"color:{self.colors['muted']}; margin-top:10px'>{html.escape(sub)}</div>")
        self.drop_hint.setGeometry(self.centralWidget().rect().adjusted(16, 16, -16, -16))
        self.drop_hint.raise_()
        self.drop_hint.show()

    def dragEnterEvent(self, e):
        if e.source() is not None:                # тащат наш же список («С телефона») — наружу, а не к нам
            e.ignore()
            return
        paths = self.dropped_paths(e.mimeData())
        if not paths:
            e.ignore()
            return
        page, title, sub = self.drop_plan(paths)
        self._show_drop_hint(title, sub)
        e.acceptProposedAction()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.drop_hint.hide()

    def dropEvent(self, e):
        self.drop_hint.hide()
        paths = self.dropped_paths(e.mimeData())
        if not paths:
            return
        page, title, _sub = self.drop_plan(paths)
        if page is None:
            U.warn(self, title)
            return
        e.acceptProposedAction()
        self.bring_back()
        self.tabs.setCurrentWidget(page)
        dirs = [p for p in paths if os.path.isdir(p)]
        log.info("Перетащено: %d (папок %d) → %s", len(paths), len(dirs), type(page).__name__)
        if page is self.dups:
            page.use_drop(paths)
        elif len(dirs) == 1 and len(paths) == 1:
            page.use_folder(dirs[0])
        else:
            page.use_files(paths)

    def open_folder(self, folder):
        self.bring_back()
        if folder and os.path.isdir(folder) and not self.dups.busy:
            self.tabs.setCurrentWidget(self.dups)
            self.dups.set_folder(os.path.normpath(folder))


_mutex = None


def release_mutex():
    """Отпустить метку «программа открыта» — установщик обновления дальше не ждёт."""
    global _mutex
    if _mutex:
        ctypes.windll.kernel32.CloseHandle(_mutex)
        _mutex = None


def already_running(folder):
    """Если программа уже запущена — показать её окно (и передать папку) и вернуть True."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if not sock.waitForConnected(300):
        return False
    sock.write(QByteArray((folder or "").encode("utf-8")))
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def listen(win):
    server = QLocalServer(win)
    QLocalServer.removeServer(INSTANCE_KEY)          # хвост от программы, закрытой аварийно
    server.listen(INSTANCE_KEY)

    def incoming():
        conn = server.nextPendingConnection()

        def read():
            text = bytes(conn.readAll()).decode("utf-8", "replace")
            if not text:                              # второй вызов после того, как всё уже прочитано
                return
            if text == QUIT_REQUEST:
                # Как «Выход» из трея: если идёт поиск или сжатие — программа спросит, и можно отказаться.
                log.info("Установщик просит закрыть программу")
                QTimer.singleShot(0, win.quit_app)
            else:
                win.open_folder(text)
        conn.readyRead.connect(read)
        conn.disconnected.connect(conn.deleteLater)
        if conn.bytesAvailable() or conn.waitForReadyRead(300):
            read()
        else:
            win.bring_back()
    server.newConnection.connect(incoming)
    return server


FORGET = "--forget-explorer"


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    if FORGET in sys.argv[1:]:                      # зовёт удаление программы: убрать папку из Проводника
        import explorercore
        root = settings.load().get("phone_explorer_root")
        if root:
            explorercore.wipe(root)
        return
    app = QApplication(sys.argv)
    app.setApplicationName(U.APP_TITLE)
    app.setQuitOnLastWindowClosed(False)            # окно может прятаться в трей
    # Windows выключают: «Выхода» в журнале не будет — пусть видно, что это не вылет
    app.commitDataRequest.connect(lambda _m: log.info("Windows завершает работу — программа закрывается вместе с ней"))
    in_tray = startup.ARG in sys.argv[1:]           # запуск вместе с Windows: только значок у часов
    args = [a for a in sys.argv[1:] if a not in ("--scan", startup.ARG)]
    folder = args[0] if args and os.path.isdir(args[0]) else ""
    autostart = "--scan" in sys.argv[1:]
    if already_running(folder):
        return
    global _mutex
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, APP_MUTEX)
    cfg = settings.load()
    i18n.set_lang(cfg.get("lang", "auto"))
    logs.setup(VERSION)
    log.info("Язык %s, тема %s, нагрузка %s", i18n.LANG, cfg.get("theme"), cfg.get("load"))
    updater.cleanup()                                 # установщик прошлого обновления больше не нужен
    compcore.clean_work()                             # сжатые копии от прошлого запуска (если он упал)
    convcore.clean_work()
    dlcore.clean_work()
    sitecore.clean()
    gallerycore.clean_work()
    win = MainWindow(cfg)
    win.server = listen(win)
    if not in_tray or not QSystemTrayIcon.isSystemTrayAvailable():
        win.show()
    theme.dark_title_bar(win, win.mode == "dark")
    # Duplio.exe "E:\Фото" или перетащить папку на значок — папка подставится, поиск — кнопкой.
    # Duplio.exe --scan "E:\Фото" — сразу начать поиск.
    if folder:
        win.dups.set_folder(os.path.normpath(folder))
        if autostart:
            win.dups.start_scan()
    win.maybe_check_updates()
    if logs.fell and reportcore.on() and win.isVisible():
        QTimer.singleShot(1500, lambda: win.report(fell=True))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
