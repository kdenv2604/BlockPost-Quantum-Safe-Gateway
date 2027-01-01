# BlockPost Gateway на Fedora

[Русский](FEDORA.md) · [English](FEDORA.en.md) · [Deutsch](FEDORA.de.md) · [Français](FEDORA.fr.md) · [Қазақша](FEDORA.kk.md) · [Татарча](FEDORA.tt.md) · [Türkçe](FEDORA.tr.md)

01.01.2027 проверены опубликованные архивы **BlockPost 4.0.1** в Fedora Linux **45**
Cloud Base: x64 с аппаратной виртуализацией WHPX и ARM64 под QEMU TCG на
Windows-ПК x64. На обеих архитектурах прошли установка, systemd init,
фирменный HTTPS 403 с проверкой сертификата и новый SSH через TLS/TCP,
WSS и QUIC. SELinux оставался в режиме Enforcing.

Используются обычные [архивы Linux x64 и ARM64 выпуска 4.0.1](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1)
и установщик `install.sh` из доверенной копии репозитория выпуска.
Зависимости устанавливаются штатным DNF из стабильных репозиториев Fedora.
Эта инструкция рассчитана на обычную пакетную Fedora с systemd; Fedora
Atomic, Silverblue и Kinoite не проверялись. Аппаратная проверка Fedora
ARM64 в этот прогон не входит.

## 1. Установить и обновить зависимости

Gateway требует обе среды выполнения .NET и ASP.NET Core **10.0.16 или новее
из стабильной ветки 10.0**, SQLite **3.54.1 или новее** с поддержкой мьютексов,
systemd с `systemd-creds` и OpenSSL **3.5 или новее** для проверки подписей
выпуска. Нативный помощник из архива содержит собственную статически
связанную OpenSSL; системная библиотека её не заменяет.

```sh
sudo dnf --refresh install aspnetcore-runtime-10.0 sqlite-libs openssl systemd \
    /usr/bin/curl tar gzip coreutils findutils gawk grep sed util-linux shadow-utils python3

sudo dnf --refresh upgrade aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl
```

Пакет `aspnetcore-runtime-10.0` устанавливает обе среды выполнения.
`/usr/bin/curl` позволяет DNF использовать уже установленный `curl-minimal`
или подходящий пакет `curl`.

**Не пропускайте вторую команду.** В исходном образе Fedora 45-1.4 была
SQLite 3.53.4; `dnf install` оставил её без обновления. Отдельный `dnf upgrade`
установил SQLite 3.54.1 из стабильных обновлений. Выполните обновление
**до** установщика BlockPost: он сохраняет физический путь библиотеки
в `exchange.json`.

В проверенном окружении установлены `aspnetcore-runtime-10.0` и
`dotnet-runtime-10.0` 10.0.16-1.fc45, `sqlite-libs` 3.54.1-2.fc45,
`openssl` 4.0.4-1.fc45, `systemd` 262-3.fc45.

Проверьте фактические версии и доступность SQLite:

```sh
/usr/bin/dotnet --list-runtimes
openssl version
systemd-creds --version
rpm -q aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl systemd

python3 - <<'PY'
import ctypes
from pathlib import Path

path = Path('/usr/lib64/libsqlite3.so.0').resolve(strict=True)
library = ctypes.CDLL(str(path))
library.sqlite3_libversion.restype = ctypes.c_char_p
version = library.sqlite3_libversion().decode('ascii')
threadsafe = library.sqlite3_threadsafe()
print(f'SQLite {version}; threadsafe={threadsafe}; sqliteLibrary={path}')
if tuple(map(int, version.split('.'))) < (3, 54, 1) or not threadsafe:
    raise SystemExit('SQLite 3.54.1 or later with mutex support is required')
PY
```

В выводе `dotnet --list-runtimes` должны присутствовать
`Microsoft.NETCore.App` и `Microsoft.AspNetCore.App` требуемой версии 10.0.x.
Версия пакета `dotnet-host` сама по себе не подтверждает наличие этих сред.

Fedora 44 этим прогоном не проверялась: её стабильная SQLite 3.51.2 ниже
минимума Gateway. Приведённые команды не делают старую библиотеку совместимой.
Если системная SQLite недостаточна, порядок установки отдельной библиотеки
описан в [общем руководстве](DEPLOY.md).

## 2. Установить опубликованный архив

Из корня доверенной копии репозитория выпуска выполните:

```sh
sudo sh install.sh 4.0.1
/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll --version
```

Установщик выбирает архив x64 или ARM64, проверяет обе подписи `SHA384SUMS`
и SHA-384 архива, создаёт учётную запись службы и размещает конфигурацию
и unit-файлы. Ожидаемая версия приложения — `4.0.1`.

Проверьте `sqliteLibrary` в `/etc/blockpost-gateway/exchange.json`:
он должен указывать на текущий физический файл, показанный проверкой выше.
Если SQLite обновили уже после установки BlockPost и прежний файл удалён,
обновите этот путь через `sudoedit` перед `init` или перезапуском службы.

## 3. Учесть фильтр systemd для Fedora .NET

В проверенной Fedora 45 исходный init-unit 4.0.1 завершался сигналом
`SIGSYS`: фильтр запрещал `sched_setaffinity` процесса .NET. На x64 после
разрешения этого вызова следующим блокировался `sched_setscheduler`.
Для установленной Fedora-сборки .NET добавьте два исключения в **обе** службы:

```sh
for unit in blockpost-gateway-init.service blockpost-gateway.service; do
    sudo install -d -m 0755 "/etc/systemd/system/$unit.d"
    printf '[Service]\nSystemCallFilter=sched_setaffinity sched_setscheduler\n' |
        sudo tee "/etc/systemd/system/$unit.d/10-fedora-dotnet-compat.conf" >/dev/null
    sudo chmod 0644 "/etc/systemd/system/$unit.d/10-fedora-dotnet-compat.conf"
done

sudo restorecon -RF /etc/systemd/system/blockpost-gateway-init.service.d \
    /etc/systemd/system/blockpost-gateway.service.d
sudo systemctl daemon-reload
```

Эта строка добавляет два вызова к фильтру исходного unit-файла. Не добавляйте
пустой `SystemCallFilter=`: он сбросит фильтр. Остальные ограничения,
включая `NoNewPrivileges`, пустой набор capabilities и `RestrictRealtime`,
сохраняются. Отключение SELinux не требуется. Один
`SystemCallErrorNumber=EPERM` без этих исключений в проверке не помог:
CoreCLR завершился с `HRESULT 0x8007054F`.

## 4. Настроить и проверить шлюз

Продолжите по [общему руководству развёртывания](DEPLOY.md): настройте
локальные TCP-маршруты и доверенные идентичности, подготовьте зашифрованный
credential хранилища и выполните `blockpost-gateway-init.service`, затем
настройте прямые входы и запустите службу.

Для транспортного TLS используйте сертификат и ключ требуемого профиля
Gateway. Закрытый ключ должен принадлежать `blockpost-gateway`, быть обычным
файлом с режимом `0400` или `0600`; доступ для группы через `0640` не подходит.
`trust.json` должен читаться только учётной записью службы.

```sh
sudo systemctl is-active blockpost-gateway.service
sudo journalctl -u blockpost-gateway.service -n 50 --no-pager
getenforce
```

Ожидаются состояние `active`, запись `BLOCKPOST_GATEWAY_READY` и SELinux
`Enforcing`. Если служба завершилась `SYS`, проверьте оба drop-in файла
через `systemctl cat blockpost-gateway-init.service blockpost-gateway.service`.

После настройки проверьте [фирменную страницу HTTPS 403 без клиентского сертификата](DEPLOY.md#gateway-probe)
с доверием к серверному сертификату и новое аутентифицированное подключение
к вашему TCP-сервису через каждый включённый транспорт. QUIC проверяется
отдельно. При внешнем доступе разрешите в действующем межсетевом экране только
фактически настроенные адреса и порты; для QUIC нужен UDP, для WSS и TLS/TCP — TCP.

## Источники

- [Установка .NET в Fedora — Microsoft](https://learn.microsoft.com/en-us/dotnet/core/install/linux-fedora).
- [ASP.NET Core Runtime 10.0 — пакеты Fedora](https://packages.fedoraproject.org/pkgs/dotnet10.0/aspnetcore-runtime-10.0/).
- [SQLite — пакеты Fedora](https://packages.fedoraproject.org/pkgs/sqlite/sqlite-libs/).
- [SystemCallFilter — документация systemd 262](https://www.freedesktop.org/software/systemd/man/262/systemd.exec.html).
