[English](README.md)

# genshin-epic-linux-fix

Универсальный скрипт на чистом Python 3 (без внешних библиотек), который чинит **запуск** и **внутриигровую оплату** в **Genshin Impact** на Linux через нативный **Epic Games Launcher v2 (EGLv2)**.

Скрипт решает сразу две проблемы, из-за которых Genshin Impact через EGLv2 на Linux (SteamOS, CachyOS, Arch, Fedora, Ubuntu и др.) не работает «из коробки»:

1. **Ошибка запуска игры (`HoYoKProtect.sys c0000355` / `initDriver Failed: Error [4,643,0]`) и «зависания» повторного запуска**
   - Под Wine/Proton античит `HoYoKProtect.sys` проверяет наличие запущенного процесса `steam.exe` от Proton при старте `GenshinImpact.exe`.
   - EGLv2 запускает `launcher_epic.exe`, тот передаёт управление в `HYSafeMode.exe` → `HYP.exe` (HoYoPlay) и сам завершается через ~3 секунды. Proton сразу останавливает `steam.exe`, поэтому при нажатии **Играть** внутри HoYoPlay античит падает и игра не открывается.
   - Кроме того, если `HYP.exe` упадёт при старте и оставит зависший процесс `HYPHelper`, следующие запуски в EGLv2 намертво зависают на ожидании `wineserver -w`.
   - **Решение**: скрипт аккуратно патчит `proton` внутри `GE-Proton` (только для `launcher_epic.exe`), удерживая тихий фоновый `steam.exe` через `wscript.exe` до закрытия HoYoPlay и самой игры, включает `WINE_DISABLE_VULKAN_OPWR=1`, игнорирует `HYPHelper` в проверке жизни лаунчера и автоматически подчищает осиротевшие зависшие `wineserver`.

2. **Ошибка оплаты в магазине (`EOS_NotConfigured` / `Epic Checkout Error: 14`)**
   - Нативный Linux-клиент EGLv2 пока не устанавливает Windows-версию **Epic Online Services (EOS) Overlay** в Wine-префикс.
   - Из-за отсутствия `EOSOVH-Win64-Shipping.dll` игра авторизуется в Epic и показывает цены в местной валюте, но при нажатии на покупку выдаёт ошибку `EOS_NotConfigured`.
   - **Решение**: скрипт находит уже установленный Windows EOS Overlay (например, от Heroic) или автоматически скачивает официальный Windows EOS Overlay (~247 МБ) через автономный [Legendary](https://github.com/Heroic-Games-Launcher/legendary) **без входа в аккаунт**, и прописывает `HKCU\Software\Epic Games\EOS\OverlayPath` в `user.reg` префикса игры.

---

## Требования

- Linux с установленным **Epic Games Launcher v2 (EGLv2)** и скачанной **Genshin Impact** (лаунчер/игру нужно хотя бы один раз попытаться запустить из EGLv2, чтобы создались папка GE-Proton и Wine-префикс).
- **Python 3.8+** (только стандартная библиотека).
- `curl` или `wget` для запуска одной командой.

> **Важно:** перед запуском скрипта полностью закройте Genshin Impact и лаунчер HoYoPlay.

---

## Быстрый запуск (одной командой)

```bash
curl -fsSL https://raw.githubusercontent.com/bromhobit/genshin-epic-linux-fix/main/fix_genshin_epic.py | python3 -
```

Или через клонирование репозитория:

```bash
git clone https://github.com/bromhobit/genshin-epic-linux-fix.git
cd genshin-epic-linux-fix
./fix_genshin_epic.py
```

Проверить текущее состояние без каких-либо изменений:

```bash
curl -fsSL https://raw.githubusercontent.com/bromhobit/genshin-epic-linux-fix/main/fix_genshin_epic.py | python3 - --status
```

---

## Флаги командной строки

| Флаг | Назначение |
| --- | --- |
| `--status` | Показать найденные пути EGLv2, статус патча Proton, статус EOS Overlay и запущенные процессы префикса. |
| `--dry-run` | Показать, что будет сделано, и проверить синтаксис без изменения файлов. |
| `--uninstall` | Откатить патч Proton из резервной копии и удалить `OverlayPath` из `user.reg`. |
| `--purge-overlay` | Вместе с `--uninstall` также удаляет скачанный оверлей и Legendary из `<eglv2-dir>/tools/`. |
| `--eglv2-dir PATH` | Указать нестандартную папку данных `com.epicgames.eglv2`. |
| `--prefix PATH` | Указать нестандартный путь к Wine-префиксу игры (`.../pfx`). |
| `--proton PATH` | Указать конкретную папку GE-Proton или файл `proton` (можно передавать несколько раз). |
| `--overlay-dir PATH` | Указать свою папку с Windows EOS Overlay. |
| `--skip-proton` | Настроить только EOS Overlay (оплату). |
| `--skip-overlay` | Применить только патч Proton (запуск игры и защиту от зависаний). |
| `--reinstall-overlay` | Принудительно перекачать и переустановить Windows EOS Overlay. |
| `--force` | Переприменить патч Proton поверх резервной копии. |

---

## Полезно знать

- **Если EGLv2 обновит или скачает новую версию GE-Proton**, просто запустите скрипт ещё раз — он автоматически пропатчит новый рантайм.
- **Перед изменениями создаются бэкапы** (`proton.bak-before-genshin-epic-fix` и `user.reg.bak-before-genshin-epic-fix`), а изменённый скрипт Proton проходит проверку `py_compile` до замены файла.
- **Про безопасность карт**: EOS Overlay локально на ПК данные банковских карт и CVV не сохраняет — окно оплаты открывает защищённую HTTPS-страницу платёжного шлюза Epic Games.

---

## Отказ от ответственности

Это неофициальное решение сообщества. Проект не связан с HoYoverse / Cognosphere, Epic Games или GloriousEggroll и распространяется по лицензии [MIT](LICENSE).
