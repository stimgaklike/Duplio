"""Постоянная связь с телефоном: настоящий сервер, телефон — сам тест (TLS, строки JSON)."""

import json
import os
import shutil
import sys
import tempfile
import re
import socket
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import livecore  # noqa: E402
import logs  # noqa: E402
import phonecore  # noqa: E402
import securecore  # noqa: E402
from test_phonecore import ME, MINE, Base, Tls  # noqa: E402


class Phone:
    """Телефон, который держит связь."""

    def __init__(self, port, key=f"{ME}.{MINE}"):
        self.sock = Tls(port).sock
        self.sock.settimeout(5)
        self.sock.sendall(f"GET /app/live HTTP/1.1\r\nX-Duplio: {key}\r\n\r\n".encode())
        self.f = self.sock.makefile("rb")
        self.code = int(self.f.readline().split()[1])
        while self.code == 101 and self.f.readline().strip():
            pass

    def ping(self):
        line = self.f.readline()
        return json.loads(line)["ping"] if line else None

    def say(self, **msg):
        self.sock.sendall(json.dumps(msg).encode() + b"\n")

    def close(self):
        self.f.close()
        self.sock.close()


class LiveLink(Base):
    def setUp(self):
        super().setUp()
        logs_dir = tempfile.mkdtemp(prefix="live_logs_")
        self.addCleanup(shutil.rmtree, logs_dir, True)
        old = logs.DIR, livecore.PING_EVERY, livecore.DEAD, livecore.PING_ASLEEP, phonecore.CALLS, phonecore.CALL_EVERY

        def back():
            """Сначала закончить связи: последнюю строку они пишут, закрываясь, — иначе она ушла бы в настоящий журнал."""
            self.rc.stop()
            self.until(lambda: not self.rc.live.running)
            logs.DIR, livecore.PING_EVERY, livecore.DEAD, livecore.PING_ASLEEP, phonecore.CALLS, phonecore.CALL_EVERY = old
        self.addCleanup(back)
        logs.DIR, livecore.PING_EVERY, livecore.DEAD = logs_dir, 0.6, 30
        livecore.PING_ASLEEP = 0.6

    def table(self):
        try:
            with open(os.path.join(logs.DIR, livecore.FILE), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def until(self, cond, sec=6):
        end = time.monotonic() + sec
        while not cond() and time.monotonic() < end:
            time.sleep(0.05)
        return cond()

    def test_pings_and_notes(self):
        p = Phone(self.rc.port)
        self.addCleanup(p.close)
        self.assertEqual(p.code, 101)
        p.say(about={"model": "S24"}, events=[[1700000000000, "служба;началась\nещё"]])
        self.assertEqual([p.ping(), p.ping()], [1, 2])
        p.say(pong=2, bat=81, charge=0, screen=0, doze=1)
        p.say(photo=850)
        self.assertTrue(self.until(lambda: "через 850 мс" in self.table()))
        t = self.table()
        self.assertRegex(t, r";ответ;\d+ мс;bat=81;charge=0;screen=0;doze=1\n")
        self.assertIn("служба началась ещё\n", t)            # чужой текст строку таблицы не ломает
        self.assertIn(";нет ответа;1\n", t)
        about = self.rc.live.about(ME)
        self.assertEqual((about["on"], about["drops"]), (True, 0))
        self.assertFalse(self.rc.state()[3], "связь — это не приём файлов")
        self.assertEqual(self.put("a.jpg", b"1"), 200)       # и приёму она не мешает
        self.assertEqual(self.ask("GET", "/app/info")[0], 200)

    def test_stranger_is_refused(self):
        p = Phone(self.rc.port, f"{ME}.{'00' * 32}")
        self.addCleanup(p.close)
        self.assertEqual(p.code, 404)
        self.assertIsNone(self.rc.live.about(ME))

    def test_drop_is_counted_and_switch_off_is_not(self):
        p = Phone(self.rc.port)
        p.close()
        self.assertTrue(self.until(lambda: self.rc.live.about(ME) and not self.rc.live.about(ME)["on"]))
        self.assertEqual(self.rc.live.about(ME)["drops"], 1)
        p = Phone(self.rc.port)
        self.assertTrue(self.until(lambda: self.rc.live.about(ME)["on"]))
        p.say(bye=1)
        self.assertTrue(self.until(lambda: not self.rc.live.about(ME)["on"]))
        p.close()
        self.assertEqual(self.rc.live.about(ME)["drops"], 1, "выключил сам человек — это не обрыв")
        self.assertIn("не было ", self.table())

    def test_silent_phone_is_a_drop(self):
        livecore.DEAD = 1.2
        p = Phone(self.rc.port)
        self.addCleanup(p.close)
        self.assertTrue(self.until(lambda: ";связи нет;молчит\n" in self.table()), self.table())      # строка пишется чуть позже счёта
        self.assertEqual(self.rc.live.about(ME)["drops"], 1)

    def test_new_call_replaces_the_dead_one(self):
        a = Phone(self.rc.port)
        b = Phone(self.rc.port)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        self.assertTrue(self.until(lambda: "уже есть новая" in self.table()))
        self.assertNotIn("не было", self.table(), "перерыва не было — и считать нечего")
        self.assertTrue(self.rc.live.about(ME)["on"], "старое соединение, закрываясь, не гасит новое")
        self.assertEqual(b.ping(), 1)

    def test_sleeping_phone_is_asked_rarely(self):
        livecore.PING_ASLEEP = 60
        p = Phone(self.rc.port)
        self.addCleanup(p.close)
        p.say(pong=p.ping(), screen=1)
        self.assertEqual(p.ping(), 2, "экран горит — спрашиваем часто")
        p.say(pong=2, screen=0)
        p.sock.settimeout(2.5)
        with self.assertRaises(TimeoutError, msg="экран погашен — телефон не будим"):
            p.ping()
        self.assertTrue(self.rc.live.about(ME)["on"], "и тишина — не обрыв")

    def test_pc_calls_the_phone_that_waits(self):
        """Телефон сам компьютер не ищет: включился приём — компьютер зовёт его на запомненный порт."""
        phonecore.CALLS, phonecore.CALL_EVERY = (0, 1), 60
        ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(ear.close)
        ear.bind(("127.0.0.1", 0))
        ear.settimeout(3)
        saved = []
        self.rc.on_pair = lambda: saved.append(json.loads(json.dumps(self.rc.phones)))
        p = Phone(self.rc.port)
        p.say(about={"port": ear.getsockname()[1]})
        self.assertTrue(self.until(lambda: saved and saved[-1][0].get("at") == ["127.0.0.1", ear.getsockname()[1]]), saved)
        ear.settimeout(1.5)
        with self.assertRaises(TimeoutError, msg="связь есть — звать незачем"):
            ear.recvfrom(256)
        port = self.rc.port
        self.rc.stop()
        p.close()
        self.until(lambda: not self.rc.live.running)
        ear.settimeout(3)
        self.rc.start("127.0.0.1", port)
        text = ear.recvfrom(256)[0].decode()
        m = re.fullmatch(r"duplio!3 (([0-9a-f]{16}) 127\.0\.0\.1 (\d+)) ([0-9a-f]{64})", text)
        self.assertTrue(m, text)
        self.assertEqual(int(m[3]), self.rc.port)
        self.assertTrue(securecore.sealed(MINE, "call " + m[1], m[4]), "подписано ключом этого телефона")
        self.assertNotIn(MINE, text)
        p = Phone(self.rc.port)
        p.say(bye=1)
        self.assertTrue(self.until(lambda: "at" not in self.rc.phones[0]), "выключил связь — больше не зовём")
        p.close()

    def ear(self, ip):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(s.close)
        s.bind((ip, 0))
        s.settimeout(3)
        return s

    def test_call_finds_the_phone_at_its_new_address(self):
        """Роутер выдал телефону новый адрес: по старому тишина — второй зов идёт по всей домашней сети."""
        ear = self.ear("127.0.0.77")
        phonecore.CALLS, phonecore.CALL_EVERY = (0, 1), 60
        port = self.rc.port
        self.rc.stop()
        self.rc.phones[0]["at"] = ["127.0.0.29", ear.getsockname()[1]]
        began = time.monotonic()
        self.rc.start("127.0.0.1", port)
        text, _ = ear.recvfrom(256)
        self.assertGreater(time.monotonic() - began, 0.7, "сначала — только по прежнему адресу")
        self.assertTrue(text.startswith(b"duplio!3 "), text)

    def test_calls_again_after_sleep(self):
        """Компьютер проснулся: зовём сразу, а не через CALL_EVERY."""
        ear = self.ear("127.0.0.1")
        phonecore.CALLS, phonecore.CALL_EVERY = (0,), 600
        port = self.rc.port
        self.rc.stop()
        self.rc.phones[0]["at"] = ["127.0.0.1", ear.getsockname()[1]]
        old = phonecore.SLEPT
        self.addCleanup(setattr, phonecore, "SLEPT", old)
        self.rc.start("127.0.0.1", port)
        ear.recvfrom(256)
        ear.settimeout(1.5)
        with self.assertRaises(TimeoutError, msg="не спали — лишний раз не зовём"):
            ear.recvfrom(256)
        phonecore.SLEPT = 0.1                       # обычный круг в 0,5 с теперь выглядит как сон
        ear.settimeout(3)
        self.assertTrue(ear.recvfrom(256)[0].startswith(b"duplio!3 "))

    def test_phone_checks_if_we_are_here(self):
        """Телефон засомневался (pong 0) — спрашиваем сразу, хотя по часам ещё рано; прежний вопрос при этом не теряется."""
        livecore.PING_EVERY = livecore.PING_ASLEEP = 60
        p = Phone(self.rc.port)
        self.addCleanup(p.close)
        self.assertEqual(p.ping(), 1)
        p.sock.sendall(b'{"pong":0,"screen":1}\n{"pong":1,"screen":1}\n')       # и тут же ответ на прежний
        began = time.monotonic()
        self.assertEqual(p.ping(), 2)
        self.assertLess(time.monotonic() - began, 3)
        self.assertTrue(self.rc.live.about(ME)["on"])

    def test_charging_phone_is_asked_often(self):
        livecore.PING_ASLEEP = 60
        p = Phone(self.rc.port)
        self.addCleanup(p.close)
        p.say(pong=p.ping(), screen=0, charge=1)
        self.assertEqual(p.ping(), 2, "на зарядке батарею беречь незачем")

    def waiting(self, at="127.0.0.1"):
        """Телефон, который держал связь и ждёт зова; связь только что была."""
        ear = self.ear(at)
        phonecore.CALLS, phonecore.CALL_EVERY = (0,), 600
        port = self.rc.port
        self.rc.stop()
        self.rc.start("127.0.0.1", port)
        p = Phone(self.rc.port)
        p.say(about={"port": ear.getsockname()[1]})
        self.assertTrue(self.until(lambda: self.rc.phones[0].get("at")))
        ear.settimeout(1.2)
        with self.assertRaises(TimeoutError, msg="связь есть — не зовём"):
            ear.recvfrom(256)
        ear.settimeout(3)
        return ear, p

    def test_calls_at_once_when_the_link_is_lost(self):
        """Связь пропала, а приём включён: зовём сразу, не дожидаясь CALL_EVERY."""
        ear, p = self.waiting()
        p.close()
        self.assertTrue(ear.recvfrom(256)[0].startswith(b"duplio!3 "))

    def test_open_app_without_link_is_called(self):
        """Приложение открыли, оно нас видит, а связи нет: прежнюю оно считает живой — зовём сразу, но не чаще NUDGE."""
        ear, p = self.waiting()
        self.assertEqual(self.ask("GET", "/app/info")[0], 200)
        ear.settimeout(1)
        with self.assertRaises(TimeoutError, msg="связь есть — звать незачем"):
            ear.recvfrom(256)
        p.close()
        ear.settimeout(3)
        ear.recvfrom(256)                                # зов из-за обрыва
        for _ in range(3):
            self.assertEqual(self.ask("GET", "/app/info")[0], 200)
        self.assertTrue(ear.recvfrom(256)[0].startswith(b"duplio!3 "))
        ear.settimeout(1)
        with self.assertRaises(TimeoutError, msg="три просьбы подряд — один зов"):
            ear.recvfrom(256)

    def test_deaf_receiver_is_noticed(self):
        """Сеть моргнула, и приём остался на мёртвом адресе: окно увидит deaf и включит его заново."""
        old = phonecore.SELF_CHECK
        self.addCleanup(setattr, phonecore, "SELF_CHECK", old)
        phonecore.SELF_CHECK = 0.3
        port = self.rc.port
        self.rc.stop()
        self.rc.start("127.0.0.1", port)
        time.sleep(1.5)
        self.assertFalse(self.rc.deaf)
        self.rc._server.socket.close()
        self.assertTrue(self.until(lambda: self.rc.deaf, 12))

    def test_unpaired_phone_is_cut_off(self):
        p = Phone(self.rc.port)
        self.addCleanup(p.close)
        self.assertEqual(p.ping(), 1)
        self.rc.unpair(ME)
        self.assertTrue(self.until(lambda: self.rc.live.link(ME) is None, 3), "отключили — связь тоже рвём")
        self.assertFalse(self.rc.live.say(ME, {"do": "list"}))

    def test_our_own_error_is_not_lost(self):
        """Ошибка в нашем обработчике — в журнале со стеком, а сервер и связь дальше работают; обрыв связи — не ошибка."""
        got = []
        self.rc.on_log = lambda phone, text: got.append((phone, text))
        self.assertEqual(self.ask("POST", "/app/log", "привет".encode())[0], 200)
        self.assertEqual(got, [(ME, "привет")])
        self.assertEqual(self.ask("POST", "/app/log", b"x", X_Duplio=f"{ME}.{'00' * 32}")[0], 404)
        self.rc.on_log = lambda phone, text: {}["беда"]
        self.rc.on_gallery = lambda phone, data: 1 // 0
        with self.assertLogs("duplio", "INFO") as seen:
            self.assertEqual(self.ask("POST", "/app/log", b"x")[0], 400)
            with self.assertRaises(Exception):
                self.ask("POST", "/app/gallery", b"{}")
            self.assertTrue(self.until(lambda: any("ZeroDivisionError" in x for x in seen.output)), seen.output)
        self.assertTrue(any("KeyError" in x for x in seen.output), seen.output)
        with self.assertNoLogs("duplio", "ERROR"):
            self.half().close()
            time.sleep(0.5)
        self.rc.live.on_change = lambda phone: 1 // 0
        with self.assertLogs("duplio", "ERROR"):
            p = Phone(self.rc.port)
            p.say(about={})
            self.assertTrue(self.until(lambda: self.rc.live.link(ME) is None))
        self.rc.live.on_change = lambda phone: None
        p.close()

    def test_receiving_off_ends_it(self):
        p = Phone(self.rc.port)
        self.addCleanup(p.close)
        self.until(lambda: self.rc.live.about(ME))
        start = time.monotonic()
        self.rc.stop()
        self.assertLess(time.monotonic() - start, 3)
        self.assertTrue(self.until(lambda: not self.rc.live.about(ME)["on"]))
        self.assertEqual(self.rc.live.about(ME)["drops"], 0)


del Base                                                  # не прогонять чужие тесты второй раз

if __name__ == "__main__":
    unittest.main()
