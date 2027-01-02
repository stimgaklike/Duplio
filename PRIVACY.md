# Конфиденциальность Duplio для Windows

Duplio работает на твоём компьютере. Своих серверов, рекламы, счётчиков и регистрации у него нет. Разработчик не получает ни твоих файлов,
ни данных о тебе.

## Что хранится на компьютере

- **Настройки и ключи телефонов** — `%APPDATA%\Duplio`. Ключи зашифрованы средствами Windows (DPAPI) для твоей учётной записи.
- **Журнал работы** — `%LOCALAPPDATA%\Duplio\logs`, до 3 МБ. Он нужен, чтобы разобраться в ошибке. В нём бывают имена файлов и папок и ссылки,
  которые ты вставлял. Сам он никуда не отправляется.
- **Вход на сайты**, если ты им пользуешься, — `%APPDATA%\Duplio\sites`, зашифрован так же. Пароль Duplio не видит и не хранит. На время
  скачивания данные входа лежат во временном файле, потом он стирается. «Выйти» удаляет вход с этого компьютера.

При удалении программы всё это удаляется. Файлы, которые ты принял с телефона или скачал, остаются.

## Куда Duplio обращается в сети

- **К GitHub** — узнать о новой версии, скачать её, а если ты разрешил — программу yt-dlp. Проверку обновлений можно выключить.
- **К сайтам, ссылки на которые ты вставил,** — напрямую с твоего компьютера. Данные входа получает только тот сайт, на который ты вошёл.
- **К твоему телефону** — по домашней сети. Через приложение связь зашифрована; со страницы в браузере, если ты её включил, — нет.

Эти сайты видят твой адрес в сети, как при обычном просмотре, и действуют по своим правилам.

## Вопросы

Пиши в [Issues](https://github.com/stimgaklike/Duplio/issues). Сообщения там видны всем, поэтому не прикладывай личные снимки и журнал целиком.

---

# Duplio for Windows: privacy

Duplio runs on your computer. It has no servers of its own, no ads, no analytics and no accounts. The developer receives neither your files nor any
data about you.

- **Kept on your computer:** settings and phone keys, an activity log of up to 3 MB (it may contain file names, folders and links you pasted), and,
  if you use it, your sign-in to sites. Keys and the sign-in are encrypted with Windows DPAPI. Duplio never sees your password. While a video is
  downloading, the sign-in data is kept in a temporary file, which is then erased. Uninstalling the program removes all of this; files you received or downloaded stay.
- **Network:** GitHub (updates and, if you allow it, yt-dlp), the sites whose links you paste, and your own phone over the home network. Sign-in
  data goes only to the site you signed in to. The connection with the phone app is encrypted; the optional browser page is not.
- **Questions:** [Issues](https://github.com/stimgaklike/Duplio/issues). Messages there are public, so don't attach personal photos or the full log.
