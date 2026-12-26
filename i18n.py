"""Язык интерфейса: русский (исходные строки) и английский.

tr("Русский шаблон {n}", n=5) — строка на текущем языке. Ключ перевода — сам русский шаблон,
поэтому код читается по-русски, а английский лежит в словаре EN ниже (тест следит, чтобы ни одна
строка не осталась без перевода).
"""

LANGS = {"auto": "Как в Windows", "ru": "Русский", "en": "English"}
LANG = "ru"


def system_lang():
    try:
        import ctypes
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        return "ru" if lang_id in (0x19, 0x22, 0x23, 0x3F) else "en"   # русский, украинский, белорусский, казахский
    except Exception:
        return "ru"


def set_lang(choice):
    global LANG
    LANG = system_lang() if choice in (None, "", "auto") else choice


def tr(text, **kw):
    t = EN.get(text, text) if LANG == "en" else text
    return t.format(**kw) if kw else t


def plural(n, ru, en):
    """plural(5, "файл|файла|файлов", "file|files") → «файлов» / «files»."""
    if LANG == "en":
        one, many = en.split("|")
        return one if n == 1 else many
    one, few, many = ru.split("|")
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    return one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many


def num(n):
    return f"{n:,}".replace(",", " " if LANG == "ru" else ",")


def decimal(x):
    s = f"{x:.1f}"
    return s.replace(".", ",") if LANG == "ru" else s


def date_format():
    return "%d.%m.%Y %H:%M" if LANG == "ru" else "%Y-%m-%d %H:%M"


EN = {
    # ---- общее
    "Дубликаты": "Duplicates",
    "Сжатие": "Compression",
    "Настройки": "Settings",
    "Да": "Yes",
    "Отмена": "Cancel",
    "Понятно": "OK",
    "Открыть": "Open",
    "Показать в папке": "Show in folder",
    "Выход": "Exit",
    "Остановить поиск": "Stop scan",
    # ---- единицы
    "Б": "B", "КБ": "KB", "МБ": "MB", "ГБ": "GB", "ТБ": "TB",
    "{s} с": "{s} s",
    "{m} мин {s} с": "{m} min {s} s",
    "{m} мин": "{m} min",
    "{h} ч {m} мин": "{h} h {m} min",
    # ---- типы файлов и правила
    "Фото": "Photos",
    "Видео": "Videos",
    "Музыка": "Music",
    "Документы и книги": "Documents and books",
    "Архивы и образы": "Archives and disk images",
    "Остальные файлы": "Other files",
    "фото": "photos",
    "видео": "videos",
    "аудиофайлов": "audio files",
    "документов": "documents",
    "архивов": "archives",
    "файлов": "files",
    "самый старый файл": "the oldest file",
    "самый новый файл": "the newest file",
    "файл с самым коротким путём": "the file with the shortest path",
    # ---- шаги поиска
    "Ищу файлы": "Looking for files",
    "Сравниваю начала и концы файлов": "Comparing file beginnings and ends",
    "Сверяю содержимое целиком": "Comparing full contents",
    # ---- проверки перед удалением
    "в группе отмечены все копии — хоть одну надо оставить":
        "all copies in the group are marked — at least one must stay",
    "оставляемый файл пропал или изменился — группу пропускаю":
        "the file to keep is gone or changed — skipping the group",
    "файл пропал или изменился после поиска": "the file is gone or changed since the scan",
    # ---- вкладка «Дубликаты»
    "Поиск дубликатов": "Find duplicates",
    "Находит одинаковые файлы во всех вложенных папках и убирает лишние копии в Корзину.":
        "Finds identical files in all subfolders and moves the extra copies to the Recycle Bin.",
    "Папка": "Folder",
    "Например, E:\\ или C:\\Users\\Имя\\Pictures": "For example, E:\\ or C:\\Users\\Name\\Pictures",
    "Выбрать…": "Browse…",
    "Что искать": "Look for",
    "Изменить": "Change",
    "Остановить": "Stop",
    "Начать поиск": "Start scan",
    "Выбери папку и нажми «Начать поиск».": "Choose a folder and press “Start scan”.",
    "Здесь появятся найденные копии.": "Duplicates will appear here.",
    "Удалить": "Delete",
    "Файл": "File",
    "Размер": "Size",
    "Изменён": "Modified",
    "Где лежит": "Location",
    "Сравнение": "Comparison",
    "Выбери группу или файл в списке — здесь появятся все копии рядом. "
    "Двойной щелчок по превью или пробел — быстрый просмотр.":
        "Pick a group or a file in the list — all its copies will appear here side by side. "
        "Double-click a preview or press Space for a quick look.",
    "В каждой группе оставлять": "In each group keep",
    "Снять все отметки": "Clear all marks",
    "Удалить в Корзину": "Move to Recycle Bin",
    "Нагрузка на компьютер: {name}": "System load: {name}",
    "бережная": "gentle",
    "обычная": "normal",
    "быстрая (для SSD)": "fast (for SSD)",
    "Осторожно с «остальными файлами»: в папках программ и игр одинаковые файлы нужны на своих местах. "
    "Удаляй только то, что узнаёшь. Системные файлы Windows программа пропускает сама.":
        "Careful with “other files”: identical files inside program and game folders are needed where they are. "
        "Delete only what you recognize. Windows system files are skipped automatically.",
    "Отметь хотя бы один тип файлов.": "Select at least one file type.",
    "Где искать дубликаты": "Where to look for duplicates",
    "Такой папки нет. Нажми «Выбрать…» и укажи папку.": "This folder doesn't exist. Press “Browse…” and pick a folder.",
    "Отметь хотя бы один тип файлов: фото, видео, музыку…": "Select at least one file type: photos, videos, music…",
    "Ищу… Найденные копии появятся здесь сразу, не дожидаясь конца поиска.":
        "Scanning… Duplicates will show up here as soon as they're found.",
    "Начинаю…": "Starting…",
    "прошло {t}": "{t} elapsed",
    "Шаг {step} из {steps} · {title}": "Step {step} of {steps} · {title}",
    "{app} — шаг {step} из {steps}{pct}": "{app} — step {step} of {steps}{pct}",
    "Найдено файлов: {n}. Сколько осталось, станет ясно на следующих шагах.":
        "Files found: {n}. Time left will be known at the next steps.",
    "На этом шаге проверять нечего.": "Nothing to check at this step.",
    "{done} из {total}": "{done} of {total}",
    "{done} из {total} файлов": "{done} of {total} files",
    "{rate}/с": "{rate}/s",
    "осталось ≈ {t}": "≈ {t} left",
    "считаю, сколько осталось…": "estimating time left…",
    "потом ещё шаг {n}": "then step {n}",
    "Останавливаю…": "Stopping…",
    "Поиск прервался из-за ошибки:\n{text}": "The scan stopped because of an error:\n{text}",
    "Проверено файлов: {n} ({size}).": "Files checked: {n} ({size}).",
    " Пропущено файлов, которые лежат только в облаке или на телефоне: {n} — их пришлось бы скачивать.":
        " Skipped files that exist only in the cloud or on a phone: {n} — they would have to be downloaded.",
    "Поиск остановлен.": "Scan stopped.",
    " Показаны копии, найденные до остановки.": " Showing duplicates found before stopping.",
    "Прошло {t}.": "{t} elapsed.",
    "Поиск остановлен раньше, чем нашлись копии.": "The scan was stopped before any duplicates were found.",
    "Готово за {t}. Копий нет.": "Done in {t}. No duplicates.",
    "Точных копий не нашлось 🎉": "No exact duplicates found 🎉",
    "Готово за {t}. Лишние копии отмечены — проверь и удали.":
        "Done in {t}. Extra copies are marked — review and delete them.",
    "Не прочитались: {n}": "Couldn't read: {n}",
    "Это последняя оставляемая копия в группе — хоть одну надо оставить.":
        "This is the last copy kept in the group — at least one must stay.",
    "(в самой папке)": "(in the folder itself)",
    "Группа {n}  ·  {count} одинаковых {kind}  ·  {size} каждая":
        "Group {n}  ·  {count} identical {kind}  ·  {size} each",
    "Отметка — файл уйдёт в Корзину": "Checked — the file goes to the Recycle Bin",
    "Удалить {n} {files} в Корзину  ·  освободится {size}": "Move {n} {files} to Recycle Bin  ·  frees {size}",
    "  ·  поиск продолжается…": "  ·  scan in progress…",
    "Групп: {groups}  ·  лишних копий: {extra}  ·  отмечено: {marked}":
        "Groups: {groups}  ·  extra copies: {extra}  ·  marked: {marked}",
    "Быстрый просмотр  (пробел)": "Quick look  (Space)",
    "Оставить только этот, остальные удалить": "Keep only this one, delete the rest",
    "{n} {copies} · остаётся {kept}": "{n} {copies} · {kept} kept",
    "Эти файлы или папки не удалось прочитать, они не участвовали в поиске:\n\n":
        "These files or folders couldn't be read and were not scanned:\n\n",
    "\n…и ещё {n}": "\n…and {n} more",
    "…и ещё {n}": "…and {n} more",
    "Ничего не отмечено.": "Nothing is marked.",
    "Удалять нечего:\n\n": "Nothing to delete:\n\n",
    "Отправить в Корзину {n} {files}, {size}?\n\n"
    "В каждой группе останется хотя бы одна копия. Вернуть можно из Корзины.":
        "Move {n} {files} ({size}) to the Recycle Bin?\n\n"
        "At least one copy stays in every group. You can restore them from the Recycle Bin.",
    "\n\nПропущу:\n": "\n\nWill skip:\n",
    "Все отмеченные копии в Корзине.": "All marked copies are in the Recycle Bin.",
    "В Корзину отправлено: {n} ({size}).": "Moved to the Recycle Bin: {n} ({size}).",
    "\n\nНе удалось удалить {n}:\n": "\n\nCouldn't delete {n}:\n",
    "Отправлено в Корзину: {n} ({size}). Вернуть можно из Корзины.":
        "Moved to the Recycle Bin: {n} ({size}). You can restore them from there.",
    # карточка и быстрый просмотр
    "Двойной щелчок — быстрый просмотр": "Double-click for a quick look",
    "Оставить": "Keep",
    "Быстрый просмотр": "Quick look",
    "← Предыдущая": "← Previous",
    "Следующая →": "Next →",
    "Открыть в программе": "Open in app",
    "копия {i} из {n}": "copy {i} of {n}",
    "Будет удалена": "Will be deleted",
    "Остаётся": "Kept",
    "Оставить эту копию": "Keep this copy",
    "Удалить эту копию": "Delete this copy",
    "🎬\n\nВидео — «Открыть в программе»": "🎬\n\nVideo — “Open in app”",
    "Превью недоступно": "No preview",
    # ---- вкладка «Сжатие»
    "Сжатие фото и видео": "Photo and video compression",
    "Строго без потерь": "Strictly lossless",
    "Без видимых потерь": "Visually lossless",
    "Фото JPEG и PNG пересобираются без изменения пикселей — каждый файл сверяется байт в байт. "
    "Экономия: обычно 5–20 %.":
        "JPEG and PNG photos are rebuilt without changing a single pixel — every file is checked byte for byte. "
        "Savings: usually 5–20%.",
    "Фото JPEG — качество 85–90, видео — AV1, PNG — без потерь. На глаз разницы нет, и это "
    "проверяется числом. Экономия: обычно 30–70 %.":
        "JPEG photos at quality 85–90, videos in AV1, PNG losslessly. You can't see the difference, and that "
        "is checked with a number. Savings: usually 30–70%.",
    "Здесь появятся сжатые копии: было → стало.\n\nПрограмма уменьшает файлы, не меняя их тип. "
    "Сначала готовит и проверяет сжатые копии — оригиналы не трогает, пока ты не нажмёшь «Заменить».":
        "Compressed copies will appear here: before → after.\n\nThe app makes files smaller without changing their "
        "type. It first prepares and checks compressed copies — originals stay untouched until you press “Replace”.",
    "Режим": "Mode",
    "Что сжимать": "Compress",
    "Подготовить сжатые копии": "Prepare compressed copies",
    "Выбери папку и режим и нажми «Подготовить сжатые копии».":
        "Choose a folder and a mode, then press “Prepare compressed copies”.",
    "Фото: JPEG и PNG. Видео — только «без видимых потерь».": "Photos: JPEG and PNG. Videos — only “visually lossless”.",
    "Фото: JPEG и PNG; видео — в формат AV1 (MP4, MKV, WebM; MOV станет MP4).":
        "Photos: JPEG and PNG; videos — to AV1 (MP4, MKV, WebM; MOV becomes MP4).",
    "Фото: JPEG и PNG.": "Photos: JPEG and PNG.",
    "AV1 Windows 11 показывает сразу, Windows 10 — после бесплатного расширения «AV1 Video Extension» из "
    "Microsoft Store.":
        "Windows 11 plays AV1 right away; Windows 10 needs the free “AV1 Video Extension” from the Microsoft Store.",
    "Видео строго без потерь не сжимается — только в режиме «Без видимых потерь»":
        "Videos can't be compressed strictly losslessly — only in “Visually lossless” mode",
    "Отметь, что сжимать.": "Choose what to compress.",
    "Отметь, что сжимать: фото или видео.": "Choose what to compress: photos or videos.",
    "Не хватает программ: {names}. Запусти tools/fetch_tools.py.": "Missing tools: {names}. Run tools/fetch_tools.py.",
    "Подготовленные копии ещё не заменили оригиналы. Начать заново? Они пропадут.":
        "The prepared copies haven't replaced the originals yet. Start over? They will be lost.",
    "Начать заново": "Start over",
    "Готовлю… Сжатые копии появятся здесь сразу, по одной.": "Preparing… Compressed copies will appear here one by one.",
    "Ищу фото и видео…": "Looking for photos and videos…",
    "Найдено файлов: {n}.": "Files found: {n}.",
    "Готовлю сжатые копии · {done} из {total}": "Preparing compressed copies · {done} of {total}",
    "{app} — сжатие, {pct}%": "{app} — compressing, {pct}%",
    "освободится уже {now}, по всей папке ≈ {all}": "{now} to free so far, ≈ {all} for the whole folder",
    "сейчас: {name}": "now: {name}",
    "Подготовка прервалась из-за ошибки:\n{text}": "Preparation stopped because of an error:\n{text}",
    "Место на диске кончается — подготовку остановил.": "The disk is running out of space — preparation stopped.",
    "Замени готовые файлы — место освободится, и можно продолжить.":
        "Replace the ready files — that frees space, and you can continue.",
    "Подготовка остановлена.": "Preparation stopped.",
    " Готовые копии — в списке.": " Ready copies are in the list.",
    "Готово за {t}. Сжимать нечего.": "Done in {t}. Nothing to compress.",
    "Ни один файл не уменьшился заметно — они уже сжаты хорошо.":
        "No file got noticeably smaller — they are already well compressed.",
    "Подходящих фото и видео в папке нет.": "There are no suitable photos or videos in the folder.",
    "Готово за {t}. Проверь «было → стало» и нажми «Заменить».": "Done in {t}. Check “before → after” and press “Replace”.",
    "Не сжаты: {n}": "Not compressed: {n}",
    "Заменить": "Replace",
    "Было": "Before",
    "Стало": "After",
    "Меньше на": "Saved",
    "Проверка": "Check",
    "байт в байт": "byte for byte",
    "SSIM {v}": "SSIM {v}",
    "Отметка — оригинал уйдёт в Корзину, на его место встанет сжатый файл":
        "Checked — the original goes to the Recycle Bin and the compressed file takes its place",
    "Было → стало": "Before → after",
    "Выбери файл в списке — здесь будут оригинал и сжатая копия рядом. Двойной щелчок или пробел — сравнить "
    "крупно, с увеличением.":
        "Pick a file in the list — the original and the compressed copy will appear here side by side. "
        "Double-click or press Space to compare up close, with zoom.",
    "Сравнить крупно": "Compare up close",
    "Сравнить крупно  (пробел)": "Compare up close  (Space)",
    "Открыть оригинал": "Open original",
    "Открыть сжатый": "Open compressed",
    "{old} → {new}, меньше на {pct} ({saved})": "{old} → {new}, {pct} smaller ({saved})",
    "пиксели совпадают байт в байт — изображение то же самое":
        "pixels match byte for byte — the image is exactly the same",
    "SSIM {v}: на глаз разницы нет": "SSIM {v}: no visible difference",
    "VMAF {v}": "VMAF {v}",
    "VMAF {v}: на глаз разницы нет": "VMAF {v}: no visible difference",
    "Загружаю…": "Loading…",
    "Отметить все": "Mark all",
    "Заменить оригиналы": "Replace originals",
    "Заменить {n} {files}  ·  освободится {size}": "Replace {n} {files}  ·  frees {size}",
    "Готово к замене: {ready}  ·  отмечено: {n}  ·  было {old} → станет {new}":
        "Ready to replace: {ready}  ·  marked: {n}  ·  {old} now → {new} after",
    "  ·  подготовка продолжается…": "  ·  still preparing…",
    "Эти файлы оставлены как есть:\n\n": "These files were left as they are:\n\n",
    "Эти файлы или папки не удалось прочитать:\n\n": "These files or folders could not be read:\n\n",
    "Заменяю файлы: {done} из {total}": "Replacing files: {done} of {total}",
    "Отправляю в Корзину: {done} из {total}": "Moving to the Recycle Bin: {done} of {total}",
    "Заменять нечего:\n\n": "Nothing to replace:\n\n",
    "Заменить {n} {files} сжатыми копиями? Освободится {size}.\n\nОригиналы уйдут в Корзину — вернуть можно "
    "оттуда. Имена и даты файлов останутся прежними.":
        "Replace {n} {files} with compressed copies? This frees {size}.\n\nThe originals go to the Recycle Bin — "
        "you can restore them from there. File names and dates stay the same.",
    "\n\n⚠ На дисках {drives} Корзины нет (флешка, карта памяти или сетевой диск): оригиналы оттуда удалятся "
    "НАВСЕГДА, вернуть их будет нельзя.":
        "\n\n⚠ Drives {drives} have no Recycle Bin (USB stick, memory card or network drive): the originals there "
        "will be deleted PERMANENTLY and can't be restored.",
    "Заменить, оригиналы навсегда": "Replace, delete originals permanently",
    "Все отмеченные файлы заменены сжатыми.": "All marked files were replaced with compressed ones.",
    "Заменено файлов: {n}. Освободилось {size}. Оригиналы — в Корзине.":
        "Files replaced: {n}. Freed {size}. The originals are in the Recycle Bin.",
    "\n\nНе заменены {n}:\n": "\n\nNot replaced {n}:\n",
    "Заменено файлов: {n}, освободилось {size}. Оригиналы — в Корзине.":
        "Files replaced: {n}, freed {size}. The originals are in the Recycle Bin.",
    "Сравнение «было / стало»": "Before / after",
    "Вписать": "Fit",
    "Колёсико — масштаб, мышью — двигать: обе половины двигаются вместе.":
        "Wheel — zoom, drag with the mouse to move: both halves move together.",
    "← Предыдущий": "← Previous",
    "Следующий →": "Next →",
    "{i} из {n}": "{i} of {n}",
    "Было {old} → стало {new}, меньше на {pct}": "Before {old} → after {new}, {pct} smaller",
    "Показан один кадр из видео. Посмотреть целиком — «{button}».":
        "One frame of the video is shown. To watch all of it, use “{button}”.",
    # ---- что сделано и почему не сжат (compcore)
    "перепаковка": "repacked",
    "перепаковка (progressive)": "repacked (progressive)",
    "перепаковка PNG": "PNG repacked",
    "JPEG, качество {q}": "JPEG, quality {q}",
    "AV1, качество CRF {crf}": "AV1, quality CRF {crf}",
    "код {n}": "code {n}",
    "файл не похож на JPEG": "the file doesn't look like a JPEG",
    "испорченный JPEG": "damaged JPEG",
    "jpegtran не собрал файл": "jpegtran didn't produce a file",
    "к снимку приложены HDR-карта, второй снимок или видео «живого фото» — их бы потерять":
        "an HDR map, a second image or a motion-photo video is attached to the photo — it would be lost",
    "служебные данные в конце снимка не перенеслись — файл не трогаю":
        "the extra data at the end of the photo was not carried over — file left alone",
    "необычный JPEG — не трогаю": "unusual JPEG — left alone",
    "уже сжат сильно — дальше будут видны потери": "already strongly compressed — further loss would be visible",
    "без видимых потерь не сжимается": "can't be compressed without visible loss",
    "видео не открывается": "the video doesn't open",
    "в файле нет видео": "no video in the file",
    "уже в AV1": "already AV1",
    "HDR-видео — не трогаю, чтобы не испортить цвета": "HDR video — left alone to keep the colors right",
    "после сжатия видео не сходится с оригиналом (длина или звук)":
        "after compression the video doesn't match the original (length or sound)",
    "не удалось сравнить видео с оригиналом": "couldn't compare the video with the original",
    "файл изменился": "the file has changed",
    "файл только для чтения": "the file is read-only",
    "почти не уменьшился": "barely got smaller",
    "после пересборки пиксели не совпали — файл не трогаю": "pixels didn't match after rebuilding — file left alone",
    "файл пропал после подготовки": "the file is gone since preparation",
    "файл изменился после подготовки": "the file has changed since preparation",
    "готовая копия пропала — подготовь заново": "the prepared copy is gone — prepare again",
    "оригинал не удалось убрать в Корзину — оставлен как был":
        "couldn't move the original to the Recycle Bin — left as it was",
    "оригинал в Корзине, а новый файл остался под именем {name}: {err}":
        "the original is in the Recycle Bin, but the new file stayed as {name}: {err}",
    "заменён, но даты не перенеслись: {err}": "replaced, but the dates were not copied: {err}",
    # ---- окно и трей при сжатии
    "Остановить сжатие": "Stop compression",
    "Сжатые копии готовы: {n}. Можно освободить {size}.": "Compressed copies are ready: {n}. You can free {size}.",
    "Сжимать нечего: файлы уже сжаты хорошо.": "Nothing to compress: the files are already well compressed.",
    "Сжатие подготовлено": "Compression prepared",
    "Сейчас идёт сжатие — если закрыть программу, оно остановится, а готовые копии пропадут.":
        "Compression is running — if you close the app, it stops and the ready copies are lost.",
    "Идёт сжатие. Закрыть программу и остановить его? Готовые копии пропадут.":
        "Compression is running. Close the app and stop it? The ready copies will be lost.",
    "Продолжить сжатие": "Keep compressing",
    "Сжатые копии ещё не заменили оригиналы — при закрытии они пропадут.":
        "The compressed copies haven't replaced the originals yet — closing loses them.",
    "Сжатые копии ещё не заменили оригиналы. Закрыть программу? Они пропадут.":
        "The compressed copies haven't replaced the originals yet. Close the app? They will be lost.",
    "Не закрывать": "Don't close",
    # ---- перетаскивание
    "Сбросить": "Clear",
    "Снова сжимать папку из поля": "Compress the folder from the field again",
    " Перетащенных файлов другого типа: {n} — программа их не сжимает.":
        " Dropped files of other types: {n} — the app doesn't compress them.",
    "Перетащено: {what}": "Dropped: {what}",
    "Перетащенных файлов больше нет на месте.": "The dropped files are no longer there.",
    "Отпусти — сожму только {what}": "Drop to compress only {what}",
    "Остальные файлы в папках не трону. Сжатые копии начну готовить по кнопке.":
        "Other files in the folders stay untouched. Compressed copies are prepared when you press the button.",
    "поиск": "a scan",
    "сжатие": "compression",
    "Сейчас идёт {what} — дождись конца или останови его.":
        "Duplio is busy with {what} — wait until it finishes or stop it.",
    "Отпусти — подставлю папку «{name}» в «Дубликаты»": "Drop to use the folder “{name}” in Duplicates",
    "Искать начну по кнопке «Начать поиск».": "The scan starts when you press “Start scan”.",
    "Отпусти — подставлю папку «{name}» в «Сжатие»": "Drop to use the folder “{name}” in Compression",
    "Сжатые копии начну готовить по кнопке.": "Compressed copies are prepared when you press the button.",
    " и ": " and ",
    "Перетащено несколько папок — подставлена первая: {name}": "Several folders were dropped — using the first one: {name}",
    "Сжатие ещё идёт или сжатые копии не заменили оригиналы. Обновиться сейчас? Готовые копии пропадут.":
        "Compression is still running or the compressed copies haven't replaced the originals. Update now? "
        "The ready copies will be lost.",
    "В трее программа продолжает работать: значок у часов, поиск и сжатие не прерываются.":
        "In the tray the app keeps working: the icon is next to the clock, scanning and compression continue.",
    # ---- вкладка «Настройки»
    "Нагрузка на компьютер": "System load",
    "Как сильно поиск дубликатов занимает диск и процессор.": "How much the scan uses the disk and processor.",
    "Бережно": "Gentle",
    "Поиск уступает другим программам диск и процессор: компьютер не тормозит, даже если ты работаешь "
    "или играешь. Когда компьютер свободен, скорость почти та же; когда занят — поиск идёт медленнее.":
        "The scan gives way to other programs: the computer stays responsive even while you work or play. "
        "When the computer is idle the speed is almost the same; when it's busy the scan slows down.",
    "Обычно": "Normal",
    "Обычный приоритет, файлы читаются по одному. Лучший выбор для обычных жёстких дисков (HDD), "
    "например внешнего WD: им вредно читать несколько файлов сразу.":
        "Normal priority, files are read one at a time. Best for regular hard drives (HDD), "
        "such as an external WD: reading several files at once slows them down.",
    "Быстро — для SSD": "Fast — for SSD",
    "Читает четыре файла одновременно. На SSD и NVMe это заметно быстрее. На обычном жёстком диске "
    "может оказаться даже медленнее: головка диска прыгает между файлами.":
        "Reads four files at once. Noticeably faster on SSD and NVMe. On a regular hard drive it can even be "
        "slower: the disk head has to jump between files.",
    "Оформление": "Appearance",
    "Как в Windows": "Same as Windows",
    "Светлое": "Light",
    "Тёмное": "Dark",
    "Язык": "Language",
    "Язык сменится после перезапуска программы.": "The language will change after the app restarts.",
    "Перезапустить сейчас": "Restart now",
    "Когда закрываешь окно": "When you close the window",
    "Сворачивать в трей — значок у часов, поиск продолжается":
        "Minimize to tray — icon next to the clock, the scan keeps running",
    "Закрывать программу": "Exit the app",
    "Спрашивать каждый раз": "Ask every time",
    "Свернуть Duplio в трей или закрыть?": "Minimize Duplio to the tray or exit?",
    "Сейчас идёт поиск — если закрыть программу, он остановится.": "A scan is running — exiting will stop it.",
    "Больше не спрашивать (можно поменять в «Настройках»)": "Don't ask again (you can change this in Settings)",
    "Закрыть программу": "Exit",
    "Свернуть в трей": "Minimize to tray",
    "Идёт поиск. Закрыть программу и остановить его? Найденное будет потеряно.":
        "A scan is running. Exit and stop it? The results will be lost.",
    "Продолжить поиск": "Keep scanning",
    "Что программа хранит на компьютере": "What the app stores on your computer",
    "Только один маленький файл с этими настройками (меньше 1 КБ):":
        "Only one small file with these settings (under 1 KB):",
    "Файл настроек (меньше 1 КБ):": "Settings file (under 1 KB):",
    "Журнал работы — что программа делала и какие ошибки случились. Он нужен, чтобы разобраться, если что-то "
    "пошло не так; никуда не отправляется. Размер ограничен: не больше 3 МБ, старые записи вытесняются новыми.":
        "Activity log — what the app did and which errors happened. It helps to figure out what went wrong; "
        "it is never sent anywhere. Its size is capped at 3 MB, older entries are replaced by newer ones.",
    "Открыть папку журнала": "Open log folder",
    "Кэша на диске нет: превью живут только в памяти, пока открыто окно. Пока готовятся сжатые копии и новые "
    "файлы, они лежат в {work} и {convert} — папки очищаются при каждой новой подготовке и при выходе. Удалённые "
    "копии и заменённые оригиналы лежат в Корзине, пока ты её не очистишь.":
        "There is no cache on disk: previews live only in memory while the window is open. While compressed "
        "copies and new files are being prepared, they sit in {work} and {convert} — the folders are emptied on "
        "every new preparation and on exit. Deleted copies and replaced originals stay in the Recycle Bin until "
        "you empty it.",
    "Что-то пошло не так: {err}\n\nПодробности записаны в журнал. Программа продолжит работать.":
        "Something went wrong: {err}\n\nThe details are in the activity log. The app keeps running.",
    "Открыть журнал": "Open log",
    "Закрыть": "Close",
    "Обновления": "Updates",
    "Версия {v}": "Version {v}",
    "Проверить обновления": "Check for updates",
    "Проверять при запуске": "Check at startup",
    "Проверка обращается к GitHub, где лежат выпуски программы; никаких данных о тебе и твоих файлах "
    "не отправляется.":
        "The check contacts GitHub, where the app's releases are published; no data about you or your files "
        "is sent.",
    "Проверяю…": "Checking…",
    "Установлена последняя версия.": "You have the latest version.",
    "Не удалось проверить обновления: {err}": "Couldn't check for updates: {err}",
    "Доступна версия {v}": "Version {v} is available",
    "Что нового": "What's new",
    "Обновить": "Update",
    "Позже": "Later",
    "Скачиваю обновление… {done} из {total}": "Downloading the update… {done} of {total}",
    "Обновление скачано. Программа закроется, установит новую версию и откроется снова.":
        "The update is downloaded. The app will close, install the new version and reopen.",
    "Установить и перезапустить": "Install and restart",
    "Не удалось скачать обновление: {err}": "Couldn't download the update: {err}",
    "Скачанный файл повреждён (не совпала контрольная сумма). Попробуй ещё раз.":
        "The downloaded file is damaged (checksum mismatch). Please try again.",
    "Сейчас идёт поиск. Остановить его и обновиться сейчас? Найденное будет потеряно.":
        "A scan is running. Stop it and update now? The results will be lost.",
    "Остановить и обновить": "Stop and update",
    "Отметить копии заново по новому правилу? Отметки, которые ты менял вручную, сбросятся.":
        "Re-mark copies using the new rule? The marks you changed by hand will be reset.",
    "Отметить заново": "Re-mark",
    "\n\n⚠ На дисках {drives} Корзины нет (флешка, карта памяти или сетевой диск): файлы оттуда удалятся "
    "НАВСЕГДА, вернуть их будет нельзя.":
        "\n\n⚠ Drives {drives} have no Recycle Bin (USB stick, memory card or network drive): files there will "
        "be deleted PERMANENTLY and cannot be restored.",
    "Удалить навсегда": "Delete permanently",
    "Отправляю в Корзину…": "Moving to the Recycle Bin…",
    # ---- трей и главное окно
    "Найдено групп копий: {n}. Можно освободить {size}.": "Duplicate groups found: {n}. You can free {size}.",
    "Точных копий не нашлось.": "No exact duplicates found.",
    "Поиск завершён": "Scan finished",
    "Программа свёрнута в трей и продолжает работать. Открыть — щелчок по значку, выйти — правой кнопкой "
    "→ «Выход». Поменять можно в «Настройках».":
        "The app is minimized to the tray and keeps running. Click the icon to open it; right-click → “Exit” "
        "to quit. You can change this in Settings.",
    "не удалось открыть файл, чтобы поставить даты": "couldn't open the file to set its dates",
    "не удалось поставить даты": "couldn't set the dates",
    "копия легла с ошибкой": "the copy was written with errors",
    # ---- метаданные: окно
    "Метаданные": "Metadata",
    "Метаданные фото и видео": "Photo and video metadata",
    "Остановить работу с метаданными": "Stop metadata work",
    "Сейчас идёт работа с метаданными — если закрыть программу, она остановится. Уже готовые файлы останутся "
    "готовыми.": "Metadata work is in progress — closing the app will stop it. Files already done stay done.",
    "Идёт работа с метаданными. Закрыть программу и остановить её?":
        "Metadata work is in progress. Close the app and stop it?",
    "Продолжить": "Continue",
    "работа с метаданными": "metadata work",
    "Отпусти — подставлю папку «{name}» в «Метаданные»": "Drop to put the folder “{name}” into Metadata",
    "Проверю файлы по кнопке «Проверить файлы».": "Files are checked when you press “Check files”.",
    "Отпусти — проверю только {what}": "Drop to check only {what}",
    "Остальные файлы в папках не трону. Проверю по кнопке.":
        "Other files in those folders won't be touched. Checking starts with the button.",
    "Снова проверять папку из поля": "Check the folder from the field again",
    "Убрать": "Remove",
    "Поворот и цвет остаются всегда. Без пересжатия.": "Rotation and color always stay. No re-encoding.",
    "Результат": "Result",
    "Проверить файлы": "Check files",
    "Выбери папку и что убрать, и нажми «Проверить файлы».": "Choose a folder and what to remove, then press “Check files”.",
    "Что уберётся": "To be removed",
    "Выбери файл в списке — здесь будет всё, что в нём записано, и что из этого уберётся.":
        "Select a file in the list — everything recorded in it will be shown here, and what will be removed.",
    "Поле": "Field",
    "Значение": "Value",
    "После": "After",
    "Здесь появятся фото и видео, в которых есть что убрать: геометка, камера, время, автор.\n\n"
    "Программа ничего не пересжимает — меняются только служебные записи файла. Сначала проверь список и "
    "«было → стало», потом нажми кнопку внизу.":
        "Photos and videos with something to remove will appear here: location, camera, time, author.\n\n"
        "Nothing is re-encoded — only the file's service records change. Review the list and “before → after” "
        "first, then press the button at the bottom.",
    "Оригиналы — в Корзину; имена и даты те же.": "Originals go to the Recycle Bin; names and dates stay.",
    "Папка для очищенных копий": "Folder for cleaned copies",
    "Где проверить метаданные": "Where to check metadata",
    "Читаю файлы…": "Reading files…",
    "Читаю файлы · {done} из {total}": "Reading files · {done} of {total}",
    "Убираю метаданные · {done} из {total}": "Removing metadata · {done} of {total}",
    "Заменяю файлы · {done} из {total}": "Replacing files · {done} of {total}",
    "Сохраняю копии · {done} из {total}": "Saving copies · {done} of {total}",
    "{app} — метаданные, {pct}%": "{app} — metadata, {pct}%",
    "Работа прервалась из-за ошибки:\n{text}": "The work stopped because of an error:\n{text}",
    "Проверено файлов: {n}.": "Files checked: {n}.",
    " Перетащенных файлов другого типа: {n} — их программа не читает.":
        " Dropped files of another type: {n} — the app doesn't read them.",
    "Проверка остановлена.": "Check stopped.",
    " Прочитанное — в списке.": " What was read is in the list.",
    "Готово за {t}. Убирать нечего.": "Done in {t}. Nothing to remove.",
    "Готово за {t}. Проверь список и «было → стало» и нажми кнопку внизу.":
        "Done in {t}. Review the list and “before → after”, then press the button at the bottom.",
    "В этих файлах нет ничего из выбранного.": "These files contain none of the selected items.",
    "Подходящих фото и видео тут нет.": "No suitable photos or videos here.",
    "Папки с ошибками: {n}": "Folders with errors: {n}",
    "Отметка — из файла уберётся выбранное": "Checked — the selected items will be removed from the file",
    "Сохранить {n} {copies}": "Save {n} {copies}",
    "Сохранить очищенные копии": "Save cleaned copies",
    "Убрать из {n} {files}": "Remove from {n} {files}",
    "Убрать из отмеченных файлов": "Remove from checked files",
    "Прочитано: {seen}  ·  есть что убрать: {shown}  ·  отмечено: {n}":
        "Read: {seen}  ·  with something to remove: {shown}  ·  checked: {n}",
    "не убрать": "can't remove",
    "не всё": "not all",
    "Часть полей убрать нельзя — какие и почему, видно справа.":
        "Some fields can't be removed — see which and why on the right.",
    "уберётся": "removed",
    "останется": "stays",
    "Эти файлы не удалось прочитать — они остаются как есть:\n\n": "These files couldn't be read — they stay as they are:\n\n",
    "Укажи папку для очищенных копий.": "Choose a folder for the cleaned copies.",
    "Копии нельзя класть в ту же папку, где лежат оригиналы — выбери другую.":
        "Copies can't go into the same folder as the originals — choose another one.",
    "Убрать ({what}) из {n} {files}?\n\nКартинка и видео не пересжимаются. Оригиналы уйдут в Корзину — вернуть "
    "можно оттуда. Имена и даты файлов останутся прежними.":
        "Remove ({what}) from {n} {files}?\n\nPictures and videos are not re-encoded. Originals go to the Recycle "
        "Bin — you can restore them from there. File names and dates stay the same.",
    "Убрать, оригиналы навсегда": "Remove, originals permanently",
    "Убираю метаданные…": "Removing metadata…",
    "Остановлено — ни один файл не изменён.": "Stopped — no file was changed.",
    "Сохранено очищенных копий: {n}. Папка: {folder}": "Cleaned copies saved: {n}. Folder: {folder}",
    "Сохранено очищенных копий: {n}.": "Cleaned copies saved: {n}.",
    "Готово: метаданные убраны из {n} {files}. Оригиналы — в Корзине.":
        "Done: metadata removed from {n} {files}. Originals are in the Recycle Bin.",
    "\n\nОставлены как есть ({n}):\n": "\n\nLeft as they are ({n}):\n",
    "\n\nНе получилось ({n}):\n": "\n\nFailed ({n}):\n",
    "Открыть папку": "Open folder",
    "Готово: метаданные убраны из {n} {files}.\n\nФайлы остались на своих местах с теми же именами и датами. "
    "Старые версии — в Корзине: оттуда их можно вернуть.":
        "Done: metadata removed from {n} {files}.\n\nThe files stayed in place with the same names and dates. "
        "The old versions are in the Recycle Bin — you can restore them from there.",
    "Готово: в проверенных файлах больше нечего убирать.": "Done: nothing left to remove in the checked files.",
    # ---- метаданные: группы, наборы
    "Место (GPS)": "Location (GPS)",
    "Камера и серийный номер": "Camera and serial number",
    "Время съёмки": "Capture time",
    "Автор и программа": "Author and software",
    "Превью внутри файла": "Embedded preview",
    "Прочее (XMP, IPTC, Samsung)": "Other (XMP, IPTC, Samsung)",
    "Всё": "Everything",
    "Только место": "Location only",
    "Свой набор": "Custom",
    "Сохранить копии в папку": "Save copies to a folder",
    "место": "location", "камера": "camera", "время": "time", "автор": "author", "превью": "preview",
    "прочее": "other",
    "Без метаданных": "Without metadata",
    "{name} — без метаданных": "{name} — without metadata",
    # ---- метаданные: поля
    "Описание": "Description",
    "Производитель камеры": "Camera make",
    "Модель камеры": "Camera model",
    "Программа": "Software",
    "Дата изменения": "Date modified",
    "Автор": "Author",
    "Компьютер": "Computer",
    "Авторские права": "Copyright",
    "Название": "Title",
    "Комментарий": "Comment",
    "Ключевые слова": "Keywords",
    "Тема": "Subject",
    "Дата съёмки": "Date taken",
    "Дата оцифровки": "Date digitized",
    "Часовой пояс": "Time zone",
    "Часовой пояс съёмки": "Time zone (taken)",
    "Часовой пояс оцифровки": "Time zone (digitized)",
    "Доли секунды": "Subseconds",
    "Доли секунды съёмки": "Subseconds (taken)",
    "Доли секунды оцифровки": "Subseconds (digitized)",
    "Служебная запись производителя": "Maker note",
    "Номер снимка": "Image ID",
    "Владелец камеры": "Camera owner",
    "Серийный номер камеры": "Camera serial number",
    "Объектив": "Lens",
    "Производитель объектива": "Lens make",
    "Модель объектива": "Lens model",
    "Серийный номер объектива": "Lens serial number",
    "Геометка": "Location",
    "Параметры съёмки": "Shooting settings",
    "Превью и служебная запись Samsung": "Samsung preview and service record",
    "Параметры камеры Samsung": "Samsung camera parameters",
    "{v} мм": "{v} mm",
    "ещё полей: {n}": "{n} more fields",
    "без координат": "no coordinates",
    "Превью в EXIF": "Preview in EXIF",
    "Превью Photoshop": "Photoshop preview",
    "Превью JFXX": "JFXX preview",
    "Превью FlashPix": "FlashPix preview",
    "XMP (дополнительный)": "XMP (extended)",
    "Подпись C2PA (история снимка)": "C2PA credentials (image history)",
    "Служебный блок {name}": "Service block {name}",
    "Должность автора": "Author's position",
    "Источник": "Source",
    "Автор описания": "Description writer",
    "Город": "City",
    "Район": "Sublocation",
    "Регион": "Province / state",
    "Код страны": "Country code",
    "Страна": "Country",
    "Место": "Location",
    "Дата создания": "Date created",
    "Время создания": "Time created",
    "Время оцифровки": "Time digitized",
    "Дата публикации": "Release date",
    "Время публикации": "Release time",
    "Заголовок": "Headline",
    "Дата записи": "Recording date",
    "Обложка": "Cover",
    "Превью": "Preview",
    "Дорожка с GPS": "GPS track",
    "приложенная картинка {n}": "attached picture {n}",
    "видео «живого фото»": "motion photo video",
    "Видео «живого фото»": "Motion photo video",
    "не разобрать": "can't parse",
    # ---- метаданные: почему не тронуто
    "EXIF не разобрать — не трогаю": "can't parse EXIF — left alone",
    "XMP не разобрать — не трогаю": "can't parse XMP — left alone",
    "видео не разобрать — не трогаю": "can't parse the video — left alone",
    "в записи Samsung лежат карта глубины или видео — не трогаю, чтобы они не потерялись":
        "the Samsung record holds a depth map or video — left alone so they aren't lost",
    "запись Samsung не разобрать — не трогаю": "can't parse the Samsung record — left alone",
    "это отдельный поток внутри видео — без перепаковки не убрать":
        "it's a separate stream inside the video — can't be removed without remuxing",
    "картинка изменилась бы — файл не трогаю": "the picture would change — file left alone",
    "приложенная картинка потерялась бы — файл не трогаю": "the attached picture would be lost — file left alone",
    "приложенная картинка изменилась бы — файл не трогаю": "the attached picture would change — file left alone",
    "приложенная картинка изменила бы размер": "the attached picture would change size",
    "размер видео изменился бы — файл не трогаю": "the video size would change — file left alone",
    "видео изменилось бы — файл не трогаю": "the video would change — file left alone",
    "после очистки поля не сошлись — файл не трогаю": "fields didn't match after cleaning — file left alone",
    "убирать нечего": "nothing to remove",
    "после сжатия кадры сдвинулись по времени — файл не трогаю": "frames moved in time after compression — file left alone",
    "нет программы ffprobe": "ffprobe is missing",
    "слишком большой файл": "file is too large",
    "служебный блок не помещается в JPEG": "the service block doesn't fit into the JPEG",
    "XMP не помещается на старое место": "XMP doesn't fit into its old place",
    "файл не похож на PNG": "the file doesn't look like a PNG",
    "испорченный PNG": "damaged PNG",
    "испорченный MP4": "damaged MP4",
    "необычный MP4": "unusual MP4",
    "в файле нет описания видео (moov)": "the file has no video description (moov)",
    "испорченный EXIF": "damaged EXIF",
    "испорченный блок Photoshop": "damaged Photoshop block",
    "необычный IPTC": "unusual IPTC",
    "испорченный JPEG: нет конца картинки": "damaged JPEG: no end of image",
    "файл {name} уже есть рядом — подготовь заново": "{name} already exists next to it — prepare again",
    "в видео нет заголовка moov": "the video has no moov header",
    "заголовок moov не в конце файла — метаданные не перенести": "the moov header isn't at the end of the file — metadata can't be carried over",
    "без пересжатия": "without re-encoding",
    "после перекладки не сходится длина ролика": "after rewrapping, the video length doesn't match",
    "после перекладки не сходится тайм-код": "after rewrapping, the timecode doesn't match",
    "после перекладки ролик повернулся бы иначе": "after rewrapping, the video would be rotated differently",
    "после перекладки пропал бы Dolby Vision": "after rewrapping, Dolby Vision would be lost",
    "не перенеслись метаданные: {keys}": "metadata not carried over: {keys}",
    "после перекладки кадры сдвинулись по времени": "after rewrapping, frames moved in time",
    "после перекладки видео или звук не совпали с оригиналом байт в байт": "after rewrapping, video or sound didn't match the original byte for byte",
    "видео «живого фото» — после конвертации оно отвяжется от своего снимка": "Live Photo video — after conversion it would come apart from its photo",
    "Конвертация": "Convert",
    "Остановить конвертацию": "Stop converting",
    "Конвертировать нечего.": "Nothing to convert.",
    "Новые файлы готовы: {n}.": "New files ready: {n}.",
    "Конвертация подготовлена": "Conversion prepared",
    "Сейчас идёт конвертация — если закрыть программу, она остановится, а готовые файлы пропадут.": "Converting now — if you close the app, it will stop and the files already made will be lost.",
    "Идёт конвертация. Закрыть программу и остановить её? Готовые файлы пропадут.": "Converting. Close the app and stop it? The files already made will be lost.",
    "Продолжить конвертацию": "Keep converting",
    "Новые файлы ещё не заменили оригиналы — при закрытии они пропадут.": "The new files haven't replaced the originals yet — they'll be lost if you close.",
    "Новые файлы ещё не заменили оригиналы. Закрыть программу? Они пропадут.": "The new files haven't replaced the originals yet. Close the app? They'll be lost.",
    "конвертация": "converting",
    "Отпусти — подставлю папку «{name}» в «Конвертацию»": "Drop to put the folder “{name}” into Convert",
    "Новые файлы начну готовить по кнопке.": "I'll start making the new files when you press the button.",
    "Отпусти — конвертирую только {what}": "Drop to convert only {what}",
    "Остальные файлы в папках не трону. Новые файлы начну готовить по кнопке.": "Other files in the folders stay untouched. I'll start making the new files when you press the button.",
    "Заменить {n} {files}": "Replace {n} {files}",
    "Заменено файлов: {n}. Оригиналы — в Корзине.": "Files replaced: {n}. The originals are in the Recycle Bin.",
    "Конвертация в другой формат": "Convert to another format",
    "Готовлю… Новые файлы появятся здесь сразу, по одному.": "Preparing… New files will appear here one by one.",
    "{app} — конвертация, {pct}%": "{app} — converting, {pct}%",
    "Готово за {t}. Конвертировать нечего.": "Done in {t}. Nothing to convert.",
    " Перетащенных файлов другого типа: {n} — их программа пока не конвертирует.": " Dropped files of another type: {n} — the app doesn't convert those yet.",
    "Не конвертированы: {n}": "Not converted: {n}",
    "Как": "How",
    "Станет": "Becomes",
    "Выбери файл в списке — здесь будут кадры до и после. Двойной щелчок или пробел — крупно.": "Pick a file in the list — before and after frames appear here. Double-click or Space — enlarge.",
    "Открыть новый": "Open new",
    "видео и звук — те же байт в байт, метаданные перенесены": "video and sound are the same byte for byte, metadata carried over",
    "\n\nУ роликов MOV ({n}) расширение станет .mp4: формат AV1 в MOV не записывается.": "\n\nMOV videos ({n}) will get the .mp4 extension: AV1 can't be written into MOV.",
    "после сжатия не перенеслись метаданные": "after compression, the metadata wasn't carried over",
    "25 кадров/с": "25 fps",
    "30 кадров/с": "30 fps",
    "60 кадров/с": "60 fps",
    "Картинка и звук те же. Это быстро.": "Picture and sound stay the same. It's quick.",
    "Без звука": "No sound",
    "Всё выбираешь сам.": "You choose everything yourself.",
    "Высокое": "High",
    "Для iPhone": "For iPhone",
    "Рядом с видео появится MP3. Видео останется.": "An MP3 appears next to the video. The video stays.",
    "Как есть": "As is",
    "Маленький файл": "Small file",
    "Для всех устройств": "For all devices",
    "Положить рядом": "Put next to it",
    "Процессор": "Processor",
    "Свой": "Custom",
    "Среднее": "Medium",
    "Только звук": "Audio only",
    "Dolby Vision не сохранится — останется обычный HDR": "Dolby Vision won't be kept — plain HDR remains",
    "HDR-видео в H.264 не перевести без потери цветов — выбери HEVC или AV1": "HDR video can't go to H.264 without losing colors — choose HEVC or AV1",
    "{n} Мбит/с": "{n} Mbit/s",
    "Взять": "Take",
    "Во что": "Into",
    "Все отмеченные файлы готовы.": "All checked files are done.",
    "Выбери папку с видео.": "Choose a folder with videos.",
    "Готовлю файлы · {done} из {total}": "Preparing files · {done} of {total}",
    "Готово файлов: {n}. Они лежат рядом с оригиналами.": "Files done: {n}. They are next to the originals.",
    "Заменить {n} {files} новыми? Оригиналы уйдут в Корзину — вернуть можно оттуда.\n\nНовые файлы встанут на их место: то же имя, расширение — {exts}, даты файлов — прежние.": "Replace {n} {files} with the new ones? The originals go to the Recycle Bin — you can restore them from there.\n\nThe new files take their place: same name, extension {exts}, same file dates.",
    "Звук": "Sound",
    "Здесь появятся новые файлы.\n\nОригиналы не изменятся, пока ты не согласишься.": "New files will appear here.\n\nThe originals won't change until you agree.",
    "Кадры": "Frames",
    "Качество": "Quality",
    "Выбор изменился — нажми «Подготовить файлы» ещё раз.": "Your choice changed — press “Prepare files” again.",
    "Ни один файл не удалось перевести — причины по кнопке «Не конвертированы».": "No file could be converted — see why under “Not converted”.",
    "Подготовить файлы": "Prepare files",
    "Подходящих видео в папке нет.": "No suitable videos in the folder.",
    "Положить {n} {files} рядом с оригиналами? Оригиналы останутся на месте.\n\nНовые файлы: то же имя, расширение — {exts}, даты файлов — как у оригиналов.": "Put {n} {files} next to the originals? The originals stay in place.\n\nThe new files: same name, extension {exts}, same file dates as the originals.",
    "Положить рядом {n} {files}": "Put {n} {files} next to them",
    "Размер кадра": "Frame size",
    "Формат": "Format",
    "Чем": "Using",
    "без видимых потерь не получается — выбери качество «Высокое»": "can't be done without visible loss — choose “High” quality",
    "без звука": "no sound",
    "в файле нет звука": "the file has no sound",
    "видео без пересжатия, звук → {codec}": "video not re-encoded, sound → {codec}",
    "видео в формате {codec} — без пересжатия в {fmt} не переложить: выбери кодек": "{codec} video — can't go into {fmt} without re-encoding: choose a codec",
    "видеокарта": "graphics card",
    "звук без пересжатия": "sound not re-encoded",
    "звук → {codec}": "sound → {codec}",
    "после конвертации дорожки не сходятся с оригиналом": "after conversion, the tracks don't match the original",
    "после конвертации не сходится длина": "after conversion, the length doesn't match",
    "процессор": "processor",
    "служебных дорожек не перенесено: {n} (в {fmt} их не положить)": "service tracks not carried over: {n} ({fmt} can't hold them)",
    "уже {fmt} в нужном виде": "already {fmt} as needed",
    "новый файл встал бы на место оригинала": "the new file would take the original's place",
    "Без пересжатия": "No re-encoding",
    "Видеокарта": "Graphics card",
    "Видеокарта NVIDIA кодирует в разы быстрее; если её нет или кодек ей не по силам (VP9), кодирует процессор.": "An NVIDIA graphics card encodes many times faster; without one, or for a codec it can't do (VP9), the processor encodes.",
    "«Как есть» — звук копируется, если новый формат его хранит, иначе переводится в обычный для формата (AAC, в WebM — Opus).": "“As is” — the sound is copied if the new format can hold it, otherwise it is converted to the format's usual one (AAC, Opus for WebM).",
    "M4A (звук)": "M4A (audio)",
    "MP3 (звук)": "MP3 (audio)",
    "Opus (звук)": "Opus (audio)",
    "FLAC (звук)": "FLAC (audio)",
    "Само": "Automatic",
    "«Само» — программа подбирает качество так, чтобы разницы не было видно, и проверяет каждый файл (VMAF). Остальное — без проверки.": "“Automatic” — the app picks the quality so that no difference is visible and checks every file (VMAF). The others aren't checked.",
    "Кладу файлы рядом: {done} из {total}": "Putting files next to them: {done} of {total}",
    "Оставить оригиналы": "Keep originals",
    "Новые файлы лягут рядом с оригиналами, оригиналы останутся на месте. Без галочки оригинал уходит в Корзину, новый файл встаёт на его место.": "New files go next to the originals, the originals stay in place. Unchecked, the original goes to the Recycle Bin and the new file takes its place.",
    "Отметка — новый файл встанет на место оригинала (или рядом с ним, если выбрано «Оставить оригиналы»)": "Checked — the new file takes the original's place (or goes next to it if “Keep originals” is on)",
    "снимок уже пересохраняла программа (качество {q}) — повторное сжатие добавит потери": "the photo was already re-saved by a program (quality {q}) — compressing it again would add loss",
    "уже пересжимался программой ({enc}) — каждое пересжатие чуть ухудшает качество": "already re-encoded by a program ({enc}) — each re-encode lowers the quality a little",
    "HEVC на процессоре не кодирует кадр {w}×{h} (стороны должны делиться на 8) — выбери другой кодек или видеокарту": "HEVC on the processor can't encode a {w}×{h} frame (sides must divide by 8) — choose another codec or the graphics card",
    "\n\n⚠ У {n} {files} кадр уменьшен (например, 4K → 1080p): оригиналы в полном размере уйдут в Корзину. Чтобы их сохранить, отметь «Оставить оригиналы» и подготовь заново.": "\n\n⚠ {n} {files} got a smaller frame (for example, 4K → 1080p): the full-size originals will go to the Recycle Bin. To keep them, check “Keep originals” and prepare again.",
    "Станут MOV, как снимает iPhone.": "They become MOV, the way an iPhone records.",
    "Станут меньше, на глаз так же. Старые телефоны их могут не открыть.": "They get smaller and look the same. Old phones may not play them.",
    "Откроются на любом телефоне и телевизоре. Больше Full HD — станут Full HD.": "They play on any phone or TV. Anything larger than Full HD becomes Full HD.",
    "{codec} не уменьшает этот файл ({pct} оригинала) — оставлен как есть": "{codec} doesn't make this file smaller ({pct} of the original) — left as it is",
    "кадр уменьшен: {old} → {new}": "frame reduced: {old} → {new}",
    "файл стал больше оригинала на {pct}": "the file got bigger than the original by {pct}",
    "Отметь галочкой копии, которые удалить.": "Check the copies you want to delete.",
    "Отметь галочкой хотя бы один файл в списке.": "Check at least one file in the list.",
    "Подожди: работа ещё идёт.": "Wait: the work is still going.",
    "Подожди: файлы ещё готовятся. Нажать можно, когда подготовка закончится.": "Wait: the files are still being prepared. You can press this when preparing is done.",
    "Поиск уже идёт — дождись конца или нажми «Остановить».": "The search is already running — wait for it to finish or press “Stop”.",
    "Режим можно сменить, когда подготовка закончится.": "You can change the mode when preparing is done.",
    "Сейчас ничего не идёт — останавливать нечего.": "Nothing is running right now — there's nothing to stop.",
    "Сначала нажми «{start}» — пока делать нечего.": "First press “{start}” — there's nothing to do yet.",
    "Сначала нажми «Начать поиск» — пока удалять нечего.": "First press “Start scan” — there's nothing to delete yet.",
    "Сначала нажми «Проверить файлы» — пока убирать нечего.": "First press “Check files” — there's nothing to remove yet.",
    "Уже работаю — дождись конца или нажми «Остановить».": "Already working — wait for it to finish or press “Stop”.",
    "Это можно поменять, когда работа закончится.": "You can change this when the work is done.",
    "На телефоне могут не открыться.": "May not open on a phone.",
    "Большие видео": "Big videos",
    "Вернуться к группам и поменять, что с ними сделать": "Go back to the groups and change what to do with them",
    "Видео MOV": "MOV videos",
    "Живые фото": "Live Photos",
    "Откроются везде. Больше Full HD — станут Full HD.": "They play everywhere. Larger than Full HD becomes Full HD.",
    "Станут меньше, на глаз так же. Не выйдет — останутся как есть.": "They get smaller and look the same. If they can't, they stay as they are.",
    "Видео тут нет.": "There are no videos here.",
    "Готово: применить к {n} {files}": "Done: apply to {n} {files}",
    "При сжатии может пропасть яркость.": "Compressing may lose the brightness.",
    "Лежат только в облаке или на телефоне — пропущены: {n}.": "Only in the cloud or on the phone — skipped: {n}.",
    "Меньше не станут.": "They won't get any smaller.",
    "Нашёл {n} {videos}. Выбери, что сделать с каждой группой.": "Found {n} {videos}. Choose what to do with each group.",
    "Не все телефоны и телевизоры их открывают.": "Not every phone or TV opens them.",
    "Не открылись: {n}.": "Couldn't open: {n}.",
    "Не трогать": "Leave as is",
    "Обычные видео": "Regular videos",
    "Подобрать для каждого": "Pick for each",
    "Подожди: смотрю, какие тут файлы.": "Wait: looking at what files are here.",
    "Показать группы": "Show groups",
    "Посмотреть файлы": "Look at the files",
    "Разложу видео по группам и предложу, что с каждой сделать.": "I'll sort the videos into groups and suggest what to do with each.",
    "Рядом появится MP3. Видео останется.": "An MP3 appears next to it. The video stays.",
    "В MP4": "To MP4",
    "Везде «Не трогать» — выбери действие хотя бы для одной группы.": "Every group is “Leave as is” — choose an action for at least one group.",
    "Смотрю видео: {done} из {total}": "Looking at videos: {done} of {total}",
    "Смотрю, какие тут видео…": "Looking at the videos here…",
    "Звук в MP3": "Sound to MP3",
    "Старые видео (AVI, WMV)": "Old videos (AVI, WMV)",
    "С ними всё в порядке.": "They're fine as they are.",
    "Уже сжатые видео": "Already compressed videos",
    "Станут MP4. Картинка и звук те же.": "They become MP4. Picture and sound stay the same.",
    "Что будет:\n• {swap} {swap_files} встанут на место оригиналов — оригиналы уйдут в Корзину, вернуть можно оттуда;\n• {near} {near_files} лягут рядом с оригиналами — оригиналы останутся.": "What will happen:\n• {swap} {swap_files} take the originals' place — the originals go to the Recycle Bin, you can restore them from there;\n• {near} {near_files} go next to the originals — the originals stay.",
    "Эти файлы лучше не трогать — выбрать другое нельзя.": "These files are best left alone — nothing else can be chosen.",
    "Останутся как есть.": "They stay as they are.",
    "Половинка снимка — без неё фото не оживёт.": "Half of a photo — without it the photo won't move.",
    "HDR-видео": "HDR videos",
    "• {what}: {n} {videos} ({size})": "• {what}: {n} {videos} ({size})",
    "Сначала покажу результат. Файлы не изменятся, пока ты не согласишься.": "I'll show the result first. The files won't change until you agree.",
    "Новые файлы лягут рядом. Оригиналы останутся.": "New files go next to them. The originals stay.",
    "Оригиналы уйдут в Корзину.": "The originals go to the Recycle Bin.",
    "MP3 ляжет рядом с видео.": "The MP3 goes next to the video.",
    "Нажми «Подготовить файлы».": "Press “Prepare files”.",
    "• {what}: {n} {videos}": "• {what}: {n} {videos}",
    "Останутся как есть": "Stay as they are",
    "Станут MP4": "Become MP4",
    "Сожмутся": "Get smaller",
    "Откроются везде": "Play everywhere",
    "Станут MOV": "Become MOV",
    "Что будет": "What will happen",
    # ---- «Скачать»
    "Скачать": "Download",
    "Скачать по ссылке": "Download from a link",
    "Ссылки": "Links",
    "Вставь ссылку на видео, песню или плейлист — можно несколько": "Paste a link to a video, song or playlist — several are fine",
    "Вставить": "Paste",
    "Вставить ссылки из буфера обмена": "Paste links from the clipboard",
    "Что": "What",
    "Лучшее": "Best",
    "До 1080p": "Up to 1080p",
    "До 720p": "Up to 720p",
    "До 480p": "Up to 480p",
    "MP3 откроется везде. M4A — чуть меньше при том же звуке.": "MP3 plays everywhere. M4A is a bit smaller with the same sound.",
    "Куда": "Where",
    "Скачивай только то, на что у тебя есть право.": "Only download what you have the right to.",
    "Вставь ссылку и нажми «Скачать».": "Paste a link and press “Download”.",
    "Здесь появятся видео и песни, которые ты скачаешь.\n\nВставь ссылку выше и нажми «Скачать».": "Videos and songs you download will appear here.\n\nPaste a link above and press “Download”.",
    "Как идёт": "Progress",
    "Сжать": "Compress",
    "Конвертировать": "Convert",
    "Убрать метаданные": "Remove metadata",
    "Очистить список": "Clear list",
    "Убрать из списка всё, кроме того, что ещё скачивается. Файлы останутся в папке.": "Remove everything from the list except what is still downloading. The files stay in the folder.",
    "Куда класть скачанное": "Where to put downloads",
    "В буфере обмена нет ссылки. Скопируй её в браузере и нажми «Вставить» ещё раз.": "There is no link in the clipboard. Copy it in the browser and press “Paste” again.",
    "Вставь ссылку на видео — она начинается с https://": "Paste a link to a video — it starts with https://",
    "Не получается создать папку {folder}: {err}": "Can't create the folder {folder}: {err}",
    "Что можно скачивать": "What you may download",
    "Скачивай только то, на что у тебя есть право: свои видео, видео со свободной лицензией или с разрешения автора.\n\nСайт может запрещать скачивание в своих правилах. Duplio не снимает защиту от копирования (DRM) и не связан с этими сайтами.": "Download only what you have the right to: your own videos, videos under a free licence or with the author's permission.\n\nA site's rules may forbid downloading. Duplio does not remove copy protection (DRM) and is not affiliated with these sites.",
    "Понимаю и сам отвечаю за то, что скачиваю": "I understand and am responsible for what I download",
    "Сначала поставь галочку.": "Tick the box first.",
    "Чтобы скачивать по ссылке, нужна программа yt-dlp. Она бесплатная, её делают отдельно от Duplio.\n\nСкачать её с github.com/yt-dlp/yt-dlp (около 25 МБ)? Duplio проверит файл и дальше будет обновлять его сам.": "Downloading from links needs yt-dlp. It is free and made separately from Duplio.\n\nDownload it from github.com/yt-dlp/yt-dlp (about 25 MB)? Duplio will check the file and keep it up to date by itself.",
    "Скачать yt-dlp": "Download yt-dlp",
    "Не получилось: {err}": "Failed: {err}",
    "Проверяю, свежий ли yt-dlp…": "Checking whether yt-dlp is up to date…",
    "Скачиваю yt-dlp…": "Downloading yt-dlp…",
    "Скачиваю yt-dlp: {done} из {total}": "Downloading yt-dlp: {done} of {total}",
    "Не удалось скачать yt-dlp. Проверь интернет и попробуй ещё раз.": "Couldn't download yt-dlp. Check the internet connection and try again.",
    "до {h}p": "up to {h}p",
    "В очереди": "Queued",
    "Смотрю, что по ссылке…": "Checking the link…",
    "Собираю файл…": "Putting the file together…",
    "{pct} %": "{pct}%",
    "{speed}/с": "{speed}/s",
    "осталось {t}": "{t} left",
    "Готово": "Done",
    "Уже есть в папке": "Already in the folder",
    "Остановлено": "Stopped",
    "Остановлено.": "Stopped.",
    "Скачиваю {n} из {total}": "Downloading {n} of {total}",
    "{app} — скачиваю, {pct}%": "{app} — downloading, {pct}%",
    "Скачано: {n}": "Downloaded: {n}",
    "уже было: {n}": "already there: {n}",
    "не получилось: {n} — причина в строке": "failed: {n} — the reason is in the row",
    "Файлы лежат в папке {folder}": "The files are in {folder}",
    "Сейчас ничего не скачивается — останавливать нечего.": "Nothing is downloading — nothing to stop.",
    "Выбери в списке скачанные файлы.": "Select downloaded files in the list.",
    "Сначала вставь ссылку.": "Paste a link first.",
    "Добавить в очередь": "Add to queue",
    "Убирать нечего — список пуст или всё ещё скачивается.": "Nothing to remove — the list is empty or everything is still downloading.",
    "Скачать ещё раз": "Download again",
    "Скопировать ссылку": "Copy link",
    "Сейчас идёт скачивание — если закрыть программу, оно остановится. Уже скачанное останется в папке.": "A download is in progress — if you close the app it stops. What's already downloaded stays in the folder.",
    "Идёт скачивание. Закрыть программу и остановить его? Уже скачанное останется в папке.": "Downloading. Close the app and stop it? What's already downloaded stays in the folder.",
    "Продолжить скачивание": "Keep downloading",
    "В выпуске yt-dlp нет файла для Windows.": "The yt-dlp release has no Windows file.",
    "У yt-dlp нет контрольной суммы — такой файл не запускаю.": "yt-dlp has no checksum — I won't run such a file.",
    "yt-dlp скачался не целиком. Попробуй ещё раз.": "yt-dlp didn't download completely. Try again.",
    "Скачанный yt-dlp повреждён (не совпала контрольная сумма). Попробуй ещё раз.": "The downloaded yt-dlp is damaged (checksum mismatch). Try again.",
    "Скачанный yt-dlp не запускается.": "The downloaded yt-dlp doesn't start.",
    "yt-dlp ещё не скачан.": "yt-dlp isn't downloaded yet.",
    "В плейлисте нет видео.": "The playlist has no videos.",
    "Видео защищено от копирования (DRM) — такое не скачиваем.": "The video is copy-protected (DRM) — we don't download that.",
    "Для YouTube нужна программа Deno или Node.js — на компьютере их нет.": "YouTube needs Deno or Node.js — neither is on this computer.",
    "Сайт показывает это видео только после входа — пока так не умеем.": "The site shows this video only after signing in — not supported yet.",
    "Видео недоступно в твоей стране.": "The video isn't available in your country.",
    "Этот сайт не поддерживается или по ссылке нет видео.": "This site isn't supported or there is no video at the link.",
    "Сайт не отдал видео. Проверь, что оно открывается в браузере.": "The site didn't give the video. Check that it opens in the browser.",
    "Видео нет: удалено, скрыто или ссылка с ошибкой.": "No video: removed, hidden, or the link is wrong.",
    "Нет связи с сайтом. Проверь интернет.": "Can't reach the site. Check the internet connection.",
    "Такого качества у видео нет — выбери «Лучшее».": "The video has no such quality — choose “Best”.",
    "Не получилось скачать.": "Couldn't download.",
    # ---- С телефона
    "С телефона": "From phone",
    "Работает и когда Duplio свёрнут в трей. В чужом Wi-Fi лучше выключить.": "Works while Duplio is in the tray, too. Better turn it off on someone else's Wi-Fi.",
    "Не открывается? Разреши Duplio доступ к сети, когда спросит Windows, и проверь, что телефон в той же сети Wi-Fi.": "Doesn't open? Allow Duplio network access when Windows asks, and check that the phone is on the same Wi-Fi.",
    "Отключить все телефоны": "Disconnect all phones",
    "Принято": "Received",
    "Файлы останутся в папке.": "The files stay in the folder.",
    "Впиши путь к папке целиком или нажми «Выбрать…».": "Type the full folder path or click “Choose…”.",
    "Куда класть файлы с телефона": "Where to put files from the phone",
    "Файлы ещё идут. Выключить приём? Принятое останется в папке.": "Files are still coming. Turn receiving off? What's received stays in the folder.",
    "Выключить": "Turn off",
    "Продолжить приём": "Keep receiving",
    "Нет домашней сети. Подключи компьютер к Wi-Fi или кабелю.": "No home network. Connect the computer to Wi-Fi or a cable.",
    "Приём не включился: {err}": "Receiving didn't start: {err}",
    "Файлы ещё идут — дождись конца.": "Files are still coming — wait for them to finish.",
    "Отключить все телефоны? Чтобы снова отправлять файлы, QR-код придётся отсканировать ещё раз.": "Disconnect all phones? To send files again, you'll have to scan the QR code once more.",
    "Отключить": "Disconnect",
    "QR-код": "QR code",
    "Список": "List",
    "Выключить приём": "Stop receiving",
    "Включить приём": "Start receiving",
    "Подключи телефон — один раз": "Connect your phone — just once",
    "1. Наведи камеру телефона на код и открой ссылку.\n2. Поставь приложение или отправляй прямо со страницы.\n3. Дальше — из Галереи: «Поделиться» → Duplio.": "1. Point the phone camera at the code and open the link.\n2. Install the app or send right from the page.\n3. From then on — in Gallery: Share → Duplio.",
    "Приём выключен": "Receiving is off",
    "Включи приём — появится QR-код для телефона.": "Start receiving to see a QR code for your phone.",
    "Жду файлы": "Waiting for files",
    "Телефон на связи": "Phone connected",
    "Принимаю {n} из {total} · {size}": "Receiving {n} of {total} · {size}",
    "{app} — принимаю, {pct}%": "{app} — receiving, {pct}%",
    "Принято: {n} · {size}": "Received: {n} · {size}",
    "Принято {n} из {total} — остальное телефон не прислал": "Received {n} of {total} — the phone didn't send the rest",
    "Выбери файлы в списке.": "Select files in the list.",
    "Список и так пуст.": "The list is already empty.",
    "Принимать с телефона": "Receive from phone",
    "Принято с телефона": "Received from phone",
    "Файлов: {n} · {size}. Щёлкни, чтобы открыть папку.": "Files: {n} · {size}. Click to open the folder.",
    "Сейчас идёт приём с телефона — если закрыть программу, он остановится. Принятое останется в папке.": "Receiving from the phone — if you close the app, it stops. What's received stays in the folder.",
    "Идёт приём с телефона. Закрыть программу и остановить его? Принятое останется в папке.": "Receiving from the phone. Close the app and stop it? What's received stays in the folder.",
    "Запускать вместе с Windows — значком у часов": "Start with Windows — as an icon near the clock",
    "Недавние": "Recent",
    "Файлы можно тащить мышкой: в другую папку, письмо или чат.": "Drag files out with the mouse: into a folder, an email or a chat.",
    "Копировать": "Copy",
}
