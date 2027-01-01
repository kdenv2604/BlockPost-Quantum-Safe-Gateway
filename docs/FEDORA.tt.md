# Fedora системасында BlockPost Gateway

[Русский](FEDORA.md) · [English](FEDORA.en.md) · [Deutsch](FEDORA.de.md) · [Français](FEDORA.fr.md) · [Қазақша](FEDORA.kk.md) · [Татарча](FEDORA.tt.md) · [Türkçe](FEDORA.tr.md)

2027 елның 1 гыйнварында бастырылган **BlockPost 4.0.1** архивлары Fedora Linux
**45** Cloud Base системасында тикшерелде: x64 — WHPX аппарат виртуальләштерүе
белән, ARM64 — x64 Windows компьютерында QEMU TCG эмуляциясе аша. Ике
архитектурада да урнаштыру, systemd аша башлангыч көйләү, сертификатны тикшереп
BlockPost HTTPS 403 битен ачу һәм TLS/TCP, WSS, QUIC аша яңа SSH тоташуы
уңышлы үтте. SELinux Enforcing режимында калды.

[4.0.1 чыгарылышының Linux x64 һәм ARM64 өчен гадәти архивларын](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1)
һәм шул чыгарылыш репозиториеның ышанычлы күчермәсендәге `install.sh`
скриптын кулланыгыз. Бәйлелекләр Fedora-ның тотрыклы репозиторийларыннан
стандарт DNF аша урнаштырыла. Бу кулланма systemd кулланган гадәти пакетлы
Fedora өчен язылган. Fedora Atomic, Silverblue һәм Kinoite тикшерелмәде.
Бу сынауга Fedora ARM64 системасын чын аппарат җиһазында тикшерү керми.

## 1. Бәйлелекләрне урнаштыру һәм яңарту

Gateway өчен .NET һәм ASP.NET Core башкару мохитләренең икесе дә
**тотрыклы 10.0 тармагыннан 10.0.16 яки яңарак версиядә**, мьютексларны
хуплаган **SQLite 3.54.1 яки яңарак версия**, `systemd-creds` булган systemd
һәм чыгарылыш имзаларын тикшерү өчен **OpenSSL 3.5 яки яңарак версия** кирәк.
Архивтагы натив ярдәмче үзенә статик бәйләнгән OpenSSL күчермәсен тота;
система китапханәсе аны алмаштырмый.

```sh
sudo dnf --refresh install aspnetcore-runtime-10.0 sqlite-libs openssl systemd \
    /usr/bin/curl tar gzip coreutils findutils gawk grep sed util-linux shadow-utils python3

sudo dnf --refresh upgrade aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl
```

`aspnetcore-runtime-10.0` пакеты ике башкару мохитен дә урнаштыра.
`/usr/bin/curl` юлы DNF-кә инде урнаштырылган `curl-minimal` яки туры
килгән `curl` пакетын кулланырга мөмкинлек бирә.

**Икенче боерыкны калдырмагыз.** Башлангыч Fedora 45-1.4 образында
SQLite 3.53.4 бар иде; `dnf install` аны яңартмыйча калдырды. Аерым
`dnf upgrade` боерыгы тотрыклы яңартулардан SQLite 3.54.1 урнаштырды.
Яңартуны BlockPost урнаштыргычыннан **алдан** башкарыгыз: урнаштыргыч
`exchange.json` эчендә китапханәнең символик сылтамалары ачылган чын
физик юлын саклый.

Тикшерелгән мохиттә `aspnetcore-runtime-10.0` һәм `dotnet-runtime-10.0`
10.0.16-1.fc45, `sqlite-libs` 3.54.1-2.fc45, `openssl` 4.0.4-1.fc45
һәм `systemd` 262-3.fc45 урнаштырылган иде.

Чынлыкта урнаштырылган версияләрне һәм SQLite китапханәсенең барлыгын тикшерегез:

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

`dotnet --list-runtimes` чыгышында кирәкле 10.0.x версиясендәге
`Microsoft.NETCore.App` һәм `Microsoft.AspNetCore.App` булырга тиеш.
`dotnet-host` пакетының версиясе генә бу башкару мохитләренең барлыгын расламый.

Бу сынауда Fedora 44 тикшерелмәде: аның тотрыклы репозиторийларындагы
SQLite 3.51.2 Gateway таләбеннән түбән. Күрсәтелгән боерыклар иске
китапханәне яраклы итми. Системадагы SQLite артык иске булса, аерым
китапханә урнаштыру тәртибен [рус телендәге гомуми кулланмадан](DEPLOY.md) карагыз.

## 2. Бастырылган архивны урнаштыру

Чыгарылыш репозиториеның ышанычлы күчермәсенең төп каталогында башкарыгыз:

```sh
sudo sh install.sh 4.0.1
/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll --version
```

Урнаштыргыч x64 яки ARM64 архивын сайлый, `SHA384SUMS` файлының ике
имзасын һәм архивның SHA-384 контроль суммасын тикшерә, хезмәтнең хисап
язмасын төзи, конфигурацияне һәм systemd unit файлларын урнаштыра.
Кушымтаның көтелгән версиясе — `4.0.1`.

`/etc/blockpost-gateway/exchange.json` эчендәге `sqliteLibrary` кыйммәтен
тикшерегез: ул югарыдагы тикшерү күрсәткән хәзерге физик файлга күрсәтергә
тиеш. SQLite BlockPost урнаштырылганнан соң яңартылып, элекке файл
бетерелгән булса, `init` башкарганчы яки хезмәтне яңадан эшләткәнче,
бу юлны `sudoedit` аша яңартыгыз.

## 3. Fedora .NET җыелмасы өчен systemd фильтрын көйләү

Тикшерелгән Fedora 45 системасында 4.0.1 версиясенең башлангыч init unit
файлы `SIGSYS` сигналы белән туктады: фильтр .NET процессының
`sched_setaffinity` чакыруын тыйды. x64 системасында бу чакыруга рөхсәт
бирелгәч, аннан соң `sched_setscheduler` чакыруы тыелды. Урнаштырылган
Fedora .NET җыелмасы өчен **ике** хезмәткә дә түбәндәге ике искәрмәне өстәгез:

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

Бу юл башлангыч unit файлының фильтрына ике чакыру өсти. Буш
`SystemCallFilter=` юлын өстәмәгез: ул фильтрны чистартачак. Башка
чикләүләр, шул исәптән `NoNewPrivileges`, буш capabilities җыелмасы
һәм `RestrictRealtime`, саклана. SELinux-ны сүндерү кирәкми.
Бу искәрмәләрдән башка бары тик `SystemCallErrorNumber=EPERM` көйләү
сынауда ярдәм итмәде: CoreCLR `HRESULT 0x8007054F` хатасы белән тәмамланды.

## 4. Шлюзны көйләү һәм тикшерү

[Рус телендәге гомуми урнаштыру кулланмасы](DEPLOY.md) буенча дәвам итегез:
җирле TCP маршрутларын һәм ышанычлы идентификаторларны көйләгез,
ачкычлар саклагычы өчен шифрланган credential файлын әзерләп,
`blockpost-gateway-init.service` эшләтегез. Аннары туры керү нокталарын
көйләгез һәм хезмәтне эшләтеп җибәрегез.

Транспорт TLS өчен Gateway таләп иткән профильгә туры килгән сертификат
һәм ачкыч кулланыгыз. Ябык ачкыч `blockpost-gateway` хисап язмасына
карарга һәм `0400` яки `0600` режимындагы гадәти файл булырга тиеш;
төркемгә `0640` аша керү рөхсәте бирү ярамый. `trust.json` файлын
хезмәтнең хисап язмасы гына укый алырга тиеш.

```sh
sudo systemctl is-active blockpost-gateway.service
sudo journalctl -u blockpost-gateway.service -n 50 --no-pager
getenforce
```

Көтелгән нәтиҗә: `active` халәте, журналда `BLOCKPOST_GATEWAY_READY`
язмасы һәм SELinux `Enforcing` режимы. Хезмәт `SYS` белән туктаган булса,
ике drop-in файлын да түбәндәге боерык белән тикшерегез:
`systemctl cat blockpost-gateway-init.service blockpost-gateway.service`.

Көйләгәннән соң сервер сертификатына ышаныч белдереп һәм аны тикшереп,
[клиент сертификатыннан башка BlockPost HTTPS 403 битен](DEPLOY.md#gateway-probe)
тикшерегез. Һәр кабызылган транспорт аша TCP хезмәтегезгә яңа
аутентификацияләнгән тоташу ачыгыз. QUIC-ны аерым тикшерегез.
Тыштан керү өчен гамәлдәге челтәрара экранда чынлыкта көйләнгән
адресларга һәм портларга гына рөхсәт бирегез: QUIC өчен UDP,
ә WSS һәм TLS/TCP өчен TCP кирәк.

## Чыганаклар

- [Fedora системасына .NET урнаштыру — Microsoft](https://learn.microsoft.com/en-us/dotnet/core/install/linux-fedora).
- [ASP.NET Core Runtime 10.0 — Fedora пакетлары](https://packages.fedoraproject.org/pkgs/dotnet10.0/aspnetcore-runtime-10.0/).
- [SQLite — Fedora пакетлары](https://packages.fedoraproject.org/pkgs/sqlite/sqlite-libs/).
- [SystemCallFilter — systemd 262 документациясе](https://www.freedesktop.org/software/systemd/man/262/systemd.exec.html).
