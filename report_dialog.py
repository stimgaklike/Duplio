"""Окно «Сообщить о проблеме»: что случилось, почта по желанию, галочка «Добавить журнал» и «Что уйдёт?» — ровно то, что отправится."""

import json
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton

import reportcore
import ui_util as U
from i18n import tr
from logs import log


class _Bridge(QObject):
    done = Signal(str, str)                              # номер сообщения, почему не вышло


def as_text(report):
    """Отчёт для глаз: то же, что уйдёт, — журнал строками, а не одной строкой JSON."""
    head = {k: v for k, v in report.items() if k != "log"}
    return json.dumps(head, ensure_ascii=False, indent=2) + ("\n\n" + report["log"] if "log" in report else "")


class ReportDialog(U.Modal):
    def __init__(self, parent, phones=(), fell=False):
        super().__init__(parent, "warn" if fell else "ask", tr("Похоже, в прошлый раз Duplio упал") if fell else tr("Сообщить о проблеме"),
                         [tr("Расскажи, что ты делал, — починим.")] if fell else [])
        self.phones, self.sent, self.ready = phones, "", None
        self.what = QPlainTextEdit(objectName="reportText")
        self.what.setPlaceholderText(tr("Что ты делал и что пошло не так"))
        self.what.setAccessibleName(tr("Что случилось?"))
        self.what.setFixedSize(self.WIDTH, 120)
        self.what.setTabChangesFocus(True)
        self.what.textChanged.connect(self._look)
        self.col.addWidget(self.what)
        self.mail = QLineEdit()
        self.mail.setPlaceholderText(tr("Почта, если нужен ответ"))
        self.mail.setAccessibleName(tr("Почта, если нужен ответ"))
        self.mail.setMaxLength(reportcore.REPLY_MAX)
        self.mail.textChanged.connect(self._look)
        self.col.addWidget(self.mail)
        row = QHBoxLayout()
        self.tick = QCheckBox(tr("Добавить журнал"))
        self.tick.toggled.connect(self._look)
        row.addWidget(self.tick)
        row.addStretch()
        self.btn_look = QPushButton(tr("Что уйдёт?"), objectName="link")
        self.btn_look.setAutoDefault(False)
        self.btn_look.clicked.connect(self.show_all)
        row.addWidget(self.btn_look)
        self.col.addLayout(row)
        self.col.addWidget(self._text(tr("Так мы быстрее найдём причину. Имён файлов, папок и людей в нём не будет."), "muted"))
        self.bad = self._text(" ", "warn")
        self.bad.hide()
        self.col.addWidget(self.bad)
        self.btn_no = self.button(tr("Отмена"), False)
        self.btn_send = QPushButton(tr("Отправить"), objectName="accent")
        self.btn_send.setMinimumWidth(120)
        self.btn_send.setAutoDefault(False)
        self.btn_send.clicked.connect(self.send)
        self.buttons.addWidget(self.btn_send)
        self.bridge = _Bridge()
        self.bridge.done.connect(self._done)
        self._look()
        self.what.setFocus()

    def _look(self):
        """Текст поменяли — собранный отчёт уже не тот."""
        self.ready = None
        ok = bool(self.what.toPlainText().strip())
        self.btn_send.setEnabled(ok)
        U.why(self.btn_send, "" if ok else tr("Напиши пару слов: что случилось."))

    def report(self):
        """Отчёт собирается один раз: показали человеку — его же и отправим, а не собранный заново."""
        if self.ready is None:
            g = self.screen().geometry()
            self.ready = reportcore.make(self.what.toPlainText(), self.mail.text(), self.tick.isChecked(),
                                         f"{g.width()}×{g.height()} ×{self.screen().devicePixelRatio():g}", self.phones)
        return self.ready

    def show_all(self):
        box = U.Modal(self, "info", tr("Вот что уйдёт"))
        text = QPlainTextEdit(as_text(self.report()), objectName="reportText", readOnly=True)
        text.setLineWrapMode(QPlainTextEdit.NoWrap)
        text.setFixedSize(640, 400)
        box.col.addWidget(text)
        box.button(tr("Понятно"), True, "accent", default=True)
        box.ask()

    def send(self):
        report = self.report()
        for w in (self.what, self.mail, self.tick, self.btn_send):
            w.setEnabled(False)
        U.why(self.btn_send, "")
        self.btn_send.setText(tr("Отправляю…"))
        self.bad.hide()

        def work():
            try:
                done = reportcore.send(report), ""
            except reportcore.Failed as e:
                done = "", str(e)
            except Exception:                            # окно не должно застрять на «Отправляю»
                log.exception("Сообщение о проблеме")
                done = "", "Не отправилось. Проверь интернет."
            try:
                self.bridge.done.emit(*done)
            except RuntimeError:                         # окно уже закрыли
                pass
        threading.Thread(target=work, daemon=True).start()

    def _done(self, number, why):
        if number:
            self.sent = number
            self.finish(True)
            return
        for w in (self.what, self.mail, self.tick, self.btn_send):
            w.setEnabled(True)
        self.btn_send.setText(tr("Отправить"))
        self.bad.setText(tr(why))
        self.bad.setMinimumHeight(self.bad.heightForWidth(self.bad.width()))
        self.bad.show()
        self.adjustSize()


def ask(parent, phones=(), fell=False):
    """Показать окно; отправили — поблагодарить. True — отправлено."""
    dlg = ReportDialog(parent, phones, fell)
    dlg.ask()
    if dlg.sent:
        U.info(parent, tr("Номер сообщения: {id}", id=dlg.sent), kind="check", title=tr("Спасибо, получили"))
    return bool(dlg.sent)
