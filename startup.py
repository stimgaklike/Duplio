"""«Запускать вместе с Windows» — запись в автозапуске текущего пользователя. Правда — там, а не в настройках:
человек может выключить её и в Диспетчере задач (это отдельная отметка Windows, запись при этом остаётся)."""

import sys
import winreg

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Duplio"                      # то же имя убирает установщик при удалении (installer.iss)
ARG = "--tray"                       # запуститься значком у часов, без окна


def available():
    return bool(getattr(sys, "frozen", False))        # из исходников запускать при входе нечего


def enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            return bool(winreg.QueryValueEx(k, NAME)[0])
    except OSError:
        return False


def set_enabled(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        if on:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, f'"{sys.executable}" {ARG}')
        else:
            try:
                winreg.DeleteValue(k, NAME)
            except FileNotFoundError:
                pass
