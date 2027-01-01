"""Оформление — «спокойное кольцо», как в приложении на телефоне: светлая и тёмная палитры и таблица стилей Qt.

Карточек нет: части вкладки разделены тонкой линией сверху (QFrame#card), заливка — только у кнопок и полей.
"""

import ctypes
import winreg

# Цвета — те же, что в приложении на телефоне (Ui.java); выбрал владелец 28.12.2026: тёмная — тёплый графит и шалфей,
# светлая — холодный белый и синий. accent — заливка под белые буквы, ink — текст, значки и линии. Имена файлов и прочий
# текст — нейтральные: цветные буквы на тёмном читались тяжело, хотя по контрасту проходили.
PALETTES = {
    "dark": {
        "bg": "#262522", "rail": "#1f1e1b", "surface": "#2e2c28", "surface2": "#36342f", "hover": "#2e2c28",
        "border": "#45423b", "text": "#f2efe8", "muted": "#c0bbae", "accent": "#4a745e", "accent_hover": "#598a70",
        "accent_text": "#ffffff", "ink": "#a9c9b6", "danger": "#f28f80", "danger_bg": "#a63d33",
        "danger_bg_hover": "#bd4a3f", "danger_text": "#ffffff", "keep": "#a9c9b6", "warn": "#e9c46a",
        "selection": "#3a4a40", "group": "#2e2c28", "row_del": "#3d2c28", "btn_hover": "#47443d",
        "btn_pressed": "#23221f", "border_hover": "#746f63", "accent_pressed": "#3a5c4a", "danger_pressed": "#832f27",
        "tab_work": "#4c6254", "tab_warn": "#5c4c22", "tab_fail": "#6b342d",
    },
    "light": {
        "bg": "#fbfcfd", "rail": "#f1f3f6", "surface": "#ffffff", "surface2": "#e9ecf1", "hover": "#f1f3f6",
        "border": "#d6dbe2", "text": "#1f2328", "muted": "#56606c", "accent": "#3d6cb4", "accent_hover": "#4f80cb",
        "accent_text": "#ffffff", "ink": "#2f5a9e", "danger": "#9c3328", "danger_bg": "#a63d33",
        "danger_bg_hover": "#bd4a3f", "danger_text": "#ffffff", "keep": "#2f5a9e", "warn": "#8a5a00",
        "selection": "#d3e1f7", "group": "#f1f3f6", "row_del": "#fbeceb", "btn_hover": "#d9dee6",
        "btn_pressed": "#c7ced8", "border_hover": "#9aa4b1", "accent_pressed": "#2e5490", "danger_pressed": "#832f27",
        "tab_work": "#b8cff3", "tab_warn": "#f5dfa3", "tab_fail": "#f3c1ba",
    },
}


def system_theme():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
    except OSError:
        return "light"


def taskbar_light():
    """Светлая ли панель задач (от этого зависит, белый или тёмный значок в трее)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "SystemUsesLightTheme")[0])
    except OSError:
        return False


def resolve(choice):
    return system_theme() if choice == "system" else choice


def dark_title_bar(widget, dark):
    """Тёмная или светлая полоса заголовка окна Windows под тему."""
    try:
        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


# Шрифт — «Segoe UI»: у него есть настоящее жирное начертание. «Segoe UI Variable» в Qt даёт жирный только
# дорисованный (буквы с зубцами), а полужирное (600) у Segoe здесь рисуется как обычное — поэтому выделение
# везде настоящим Bold (700). Тест e2e_app проверяет это по пикселям.
def stylesheet(c, icons):
    """icons — папка со значками (галочка, стрелка); пути в QSS — с прямыми слэшами."""
    mode = "dark" if c["bg"] == PALETTES["dark"]["bg"] else "light"
    check = f"{icons}/check_{mode}.svg".replace("\\", "/")
    chevron = f"{icons}/chevron_{mode}.svg".replace("\\", "/")
    radio_on = f"{icons}/radio_on_{mode}.svg".replace("\\", "/")
    radio_off = f"{icons}/radio_off_{mode}.svg".replace("\\", "/")
    return f"""
* {{ font-family: "Segoe UI"; font-size: 14px; color: {c['text']}; }}
QWidget[roomy="true"] * {{ font-size: 15px; }}
QMainWindow, QWidget#page, QScrollArea#page, QWidget#pageBody {{ background: {c['bg']}; }}
QToolTip {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 6px; }}

QLabel {{ background: transparent; }}
QLabel#title {{ font-size: 26px; font-weight: 700; }}
QLabel#h2 {{ font-size: 18px; font-weight: 700; }}
QLabel#strong {{ font-weight: 700; }}
QLabel#brand {{ font-size: 17px; font-weight: 700; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#small {{ color: {c['muted']}; font-size: 12px; }}
QLabel#warn {{ color: {c['warn']}; }}
QLabel#empty {{ color: {c['muted']}; font-size: 15px; }}
QLabel#dropHint {{ background: {c['surface']}; color: {c['text']}; border: 2px dashed {c['ink']};
    border-radius: 14px; font-size: 18px; font-weight: 700; padding: 24px; }}

QFrame#rail {{ background: {c['rail']}; border: none; }}
QFrame#rail QLabel {{ background: transparent; }}

QFrame#card {{ background: transparent; border: none; border-top: 1px solid {c['border']}; }}
QFrame#card QLabel {{ background: transparent; }}
QFrame#fileCard {{ background: transparent; border: none; border-radius: 10px; }}
QFrame#fileCard:hover {{ background: {c['hover']}; }}
QFrame#fileCard[current="true"] {{ background: {c['group']}; }}
QFrame#popup QCheckBox, QFrame#popup QRadioButton {{ padding: 8px 14px 8px 10px; border-radius: 6px; font-size: 15px; }}
QFrame#popup QCheckBox:hover, QFrame#popup QRadioButton:hover {{ background: {c['btn_hover']}; }}
QFrame#line {{ background: {c['border']}; border: none; }}
QFrame#popup QCheckBox:disabled {{ color: {c['border_hover']}; }}
QFrame#popup QCheckBox:pressed, QFrame#popup QRadioButton:pressed {{ background: {c['btn_pressed']}; }}
QFrame#popup QPushButton {{ background: {c['btn_hover']}; border-color: {c['btn_hover']}; }}
QFrame#popup QPushButton:hover {{ background: {c['border_hover']}; border-color: {c['border_hover']}; }}
QFrame#popup QPushButton:pressed {{ background: {c['btn_pressed']}; }}
QFrame#popup QPushButton#accent {{ background: {c['accent']}; border: 1px solid {c['accent']}; }}
QFrame#popup QPushButton#accent:hover {{ background: {c['accent_hover']}; }}
QFrame#popup QPushButton#accent:pressed {{ background: {c['accent_pressed']}; }}
QFrame#popup QPushButton#dangerPlain {{ color: {c['danger']}; }}
QFrame#popup QPushButton#dangerPlain:hover {{ background: {c['danger_bg']}; border-color: {c['danger_bg']}; color: {c['danger_text']}; }}
QFrame#popup QPushButton#dangerPlain:pressed {{ background: {c['danger_pressed']}; }}
QLabel#siteName {{ font-size: 15px; font-weight: 700; }}
QLabel#siteOn {{ color: {c['keep']}; font-size: 13px; }}
QLabel#siteOff {{ color: {c['muted']}; font-size: 13px; }}
QPushButton#recentRow {{ background: transparent; border: none; border-top: 1px solid {c['border']}; border-radius: 0; padding: 0;
    min-height: 50px; }}
QPushButton#recentRow:hover {{ background: {c['hover']}; }}
QPushButton#recentRow:pressed {{ background: {c['btn_pressed']}; }}
QPushButton#big {{ background: {c['accent']}; color: {c['accent_text']}; border: none; font-size: 16px; font-weight: 700;
    padding: 12px 24px; }}
QPushButton#bigPlain {{ font-size: 16px; padding: 12px 24px; border: none; }}
QPushButton#big:hover {{ background: {c['accent_hover']}; }}
QPushButton#big:pressed {{ background: {c['accent_pressed']}; }}
QLabel#start {{ font-size: 30px; font-weight: 700; }}
QPushButton#view {{ background: transparent; border-color: transparent; }}
QPushButton#view:hover {{ background: {c['btn_hover']}; }}
QPushButton#view:pressed {{ background: {c['btn_pressed']}; }}
QPushButton#view:checked {{ background: {c['surface2']}; }}
QListView#groups {{ background: {c['bg']}; border: none; outline: none; }}
QFrame#fileCard[marked="true"] QLabel#thumb {{ border: 3px solid transparent; }}
QFrame#fileCard[marked="false"] QLabel#thumb {{ border: 3px solid {c['ink']}; }}
QLabel#thumb {{ background: {c['surface2']}; border-radius: 6px; color: {c['muted']}; font-size: 28px; }}
QLabel#pillDel {{ color: {c['muted']}; font-weight: 700; }}
QLabel#pillKeep {{ color: {c['keep']}; font-weight: 700; }}

QPushButton {{ background: {c['surface2']}; border: 1px solid {c['surface2']}; border-radius: 8px;
              padding: 7px 16px; min-height: 18px; }}
QPushButton:hover {{ background: {c['btn_hover']}; border-color: {c['btn_hover']}; }}
QPushButton:pressed {{ background: {c['btn_pressed']}; padding-top: 8px; padding-bottom: 6px; }}
QPushButton:disabled {{ color: {c['muted']}; background: {c['bg']}; border-color: {c['border']}; }}
QPushButton#accent {{ background: {c['accent']}; color: {c['accent_text']}; border: none; font-weight: 700; }}
QPushButton#accent:hover {{ background: {c['accent_hover']}; }}
QPushButton#accent:pressed {{ background: {c['accent_pressed']}; }}
QPushButton#accent:disabled {{ background: {c['bg']}; color: {c['muted']}; border: 1px solid {c['border']}; }}
QPushButton#danger {{ background: {c['danger_bg']}; color: {c['danger_text']};
                     border: 1px solid {c['danger_bg']}; font-weight: 700; }}
QPushButton#dangerPlain, QFrame#panel QPushButton#dangerPlain {{ color: {c['danger']}; }}
QPushButton#dangerPlain:hover {{ background: {c['danger_bg']}; border-color: {c['danger_bg']}; color: {c['danger_text']}; }}
QPushButton#dangerPlain:pressed {{ background: {c['danger_pressed']}; }}
QPushButton#dangerPlain:disabled {{ color: {c['muted']}; }}
QPushButton#danger:hover {{ background: {c['danger_bg_hover']}; border-color: {c['danger_bg_hover']}; }}
QPushButton#danger:pressed {{ background: {c['danger_pressed']}; }}
QPushButton#danger:disabled {{ color: {c['muted']}; background: {c['bg']}; border-color: {c['border']}; }}
QPushButton#chip {{ border-radius: 8px; padding: 5px 14px; background: {c['surface2']}; }}
QPushButton#chip:hover {{ border-color: {c['ink']}; }}
QPushButton#chip:pressed {{ background: {c['btn_pressed']}; padding-top: 6px; padding-bottom: 4px; }}
QPushButton#chip:checked {{ background: {c['accent']}; color: {c['accent_text']}; border-color: {c['accent']}; }}
QPushButton#chip:checked:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; }}
QPushButton#chip:checked:pressed {{ background: {c['accent_pressed']}; }}
QPushButton#chip:disabled, QPushButton#chip:checked:disabled {{ background: {c['bg']}; color: {c['muted']};
    border: 1px dashed {c['border_hover']}; }}
QPushButton#phone {{ background: transparent; border: none; font-size: 17px; font-weight: 700; padding: 3px 6px; }}
QPushButton#phone:hover {{ background: {c['surface2']}; }}
QPushButton#link {{ background: transparent; border: none; color: {c['ink']}; padding: 0; }}
QPushButton#link:hover {{ text-decoration: underline; }}
QPushButton#link:pressed {{ color: {c['muted']}; padding: 0; }}

QLineEdit, QComboBox {{ background: {c['bg']}; border: 1px solid {c['border_hover']}; border-radius: 8px;
                       padding: 6px 10px; selection-background-color: {c['accent']}; }}
QLineEdit:focus {{ border: 1px solid {c['ink']}; }}
QPlainTextEdit {{ background: {c['bg']}; color: {c['text']}; border: 1px solid {c['border_hover']}; border-radius: 8px;
                 padding: 3px 6px; selection-background-color: {c['accent']}; }}
QFrame#plate {{ background: {c['surface2']}; border: 1px solid {c['surface2']}; border-radius: 14px; }}
QFrame#panel {{ background: {c['surface2']}; border: none; border-radius: 14px; }}
QFrame#panel QPushButton {{ background: {c['btn_hover']}; border-color: {c['btn_hover']}; }}
QFrame#panel QPushButton:hover {{ background: {c['border_hover']}; border-color: {c['border_hover']}; }}
QFrame#panel QPushButton:pressed {{ background: {c['btn_pressed']}; }}
QFrame#panel QPushButton#link {{ background: transparent; }}
QFrame#segments {{ background: {c['bg']}; border: none; border-radius: 10px; }}
QFrame#panel QFrame#segments QPushButton {{ background: transparent; border: none; border-radius: 7px; padding: 8px 10px; color: {c['muted']}; }}
QFrame#panel QFrame#segments QPushButton:hover {{ background: {c['surface2']}; color: {c['text']}; }}
QFrame#panel QFrame#segments QPushButton:checked {{ background: {c['accent']}; color: {c['accent_text']}; }}
QFrame#plate QPlainTextEdit {{ background: transparent; border: 1px solid transparent; }}
QFrame#plate QPushButton {{ background: {c['btn_hover']}; border-color: {c['btn_hover']}; }}
QFrame#plate QPushButton:hover {{ background: {c['border_hover']}; border-color: {c['border_hover']}; }}
QFrame#plate QPushButton:pressed {{ background: {c['btn_pressed']}; }}
QFrame#plate QPushButton#accent {{ background: {c['accent']}; }}
QFrame#plate QPushButton#accent:hover {{ background: {c['accent_hover']}; }}
QFrame#plate QPushButton#accent:pressed {{ background: {c['accent_pressed']}; }}
QFrame#plate QPushButton#accent:disabled {{ background: {c['surface2']}; border: 1px solid {c['border_hover']}; }}
QPlainTextEdit:focus {{ border: 1px solid {c['ink']}; }}
QComboBox:hover {{ border-color: {c['muted']}; }}
QLineEdit:disabled, QComboBox:disabled {{ background: {c['bg']}; color: {c['muted']}; border: 1px dashed {c['border']}; }}
QComboBox::down-arrow:disabled {{ image: none; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ image: url({chevron}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {c['surface']}; border: 1px solid {c['border']};
                              selection-background-color: {c['selection']}; selection-color: {c['text']}; }}

QProgressBar {{ background: {c['border']}; border: none; border-radius: 2px; max-height: 4px; min-height: 4px; }}
QProgressBar::chunk {{ background: {c['ink']}; border-radius: 2px; }}

QTreeWidget {{ background: {c['bg']}; border: none; border-top: 1px solid {c['border']};
              alternate-background-color: {c['bg']}; outline: none; padding: 0; }}
QListView#grid, QListView#places {{ background: {c['bg']}; border: none; outline: none; }}
QTreeWidget::item {{ height: 32px; border: none; padding-left: 4px; }}
QTreeWidget::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
QTreeWidget::item:hover:!selected {{ background: {c['hover']}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {c['bg']}; color: {c['muted']}; border: none;
                       border-bottom: 1px solid {c['border']}; padding: 8px 8px; font-size: 13px; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: {c['surface2']}; width: 12px; margin: 0; border-radius: 6px; }}
QScrollBar::handle:vertical {{ background: {c['muted']}; border-radius: 4px; min-height: 36px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: {c['text']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['border']}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: transparent; width: 12px; }}

QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 18px; height: 18px; }}
QCheckBox::indicator {{ border: 1px solid {c['muted']}; border-radius: 4px; background: {c['surface2']}; }}
QCheckBox::indicator:hover {{ border-color: {c['ink']}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']};
                                                          image: url({check}); }}
QTreeView::indicator {{ width: 18px; height: 18px; border: 1px solid {c['muted']}; border-radius: 4px;
                       background: {c['surface2']}; }}
QTreeView::indicator:hover {{ border-color: {c['ink']}; }}
QRadioButton::indicator {{ width: 20px; height: 20px; image: url({radio_off}); }}
QRadioButton::indicator:checked {{ image: url({radio_on}); }}

QFrame#banner {{ background: {c['selection']}; border-bottom: 1px solid {c['border']}; }}
QFrame#banner QLabel {{ background: transparent; }}
QTextBrowser {{ background: {c['bg']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 8px; }}


QDialog {{ background: {c['bg']}; }}
QDialog#modal {{ background: transparent; }}
QDialog#modal QLabel#modalTitle {{ font-size: 19px; font-weight: 700; }}
QDialog#modal QPushButton {{ padding: 9px 18px; }}
QFrame#modalWarn {{ background: {c['tab_warn']}; border: none; border-radius: 10px; }}
QMenu {{ background: {c['surface']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c['selection']}; }}
"""
