"""Поддельное окно входа (вместо DuplioLogin.exe): что ответить — в FAKE_LOGIN. Просьба и ответ — в том же виде, что у настоящего."""

import json
import os
import sys

ask = json.loads(sys.stdin.readline())
assert os.path.isdir(ask["data"]) and ask["url"].startswith("https://"), ask
what = os.environ["FAKE_LOGIN"]
if what == "wait":                       # ждёт человека; Duplio закрылся — канал оборвался
    while sys.stdin.readline():
        pass
    what = "closed"
if what == "garbage":
    print("не JSON")
elif what in ("closed", "engine"):
    print(json.dumps({"state": what}))
else:
    host = {"youtube": ".youtube.com", "vk": ".vk.ru"}[what]
    print(json.dumps({"state": "ok", "cookies": [
        dict(name=n, value="good-login-value", domain=host, path="/", secure=True, http=True, until=2000000000) for n in ask["marks"]]}))
