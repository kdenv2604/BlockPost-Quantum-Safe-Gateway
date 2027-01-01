# Fedora жүйесіндегі BlockPost Gateway

[Русский](FEDORA.md) · [English](FEDORA.en.md) · [Deutsch](FEDORA.de.md) · [Français](FEDORA.fr.md) · [Қазақша](FEDORA.kk.md) · [Татарча](FEDORA.tt.md) · [Türkçe](FEDORA.tr.md)

2027 жылғы 1 қаңтарда жарияланған **BlockPost 4.0.1** архивтері Fedora Linux
**45** Cloud Base жүйесінде тексерілді: x64 нұсқасы WHPX аппараттық
виртуалдандыруымен, ал ARM64 нұсқасы x64 Windows компьютерінде QEMU TCG
эмуляциясымен сыналды. Екі архитектурада да орнату, systemd арқылы бастапқы
баптау, сертификатты тексеретін BlockPost HTTPS 403 беті және TLS/TCP, WSS,
QUIC арқылы жаңа SSH қосылымы сәтті өтті. SELinux Enforcing режимінде қалды.

[4.0.1 шығарылымының Linux x64 және ARM64 үшін әдеттегі архивтерін](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1)
және сол шығарылым репозиторийінің сенімді көшірмесіндегі `install.sh`
скриптін пайдаланыңыз. Тәуелділіктер Fedora-ның тұрақты репозиторийлерінен
стандартты DNF арқылы орнатылады. Нұсқаулық systemd қолданатын кәдімгі
пакеттік Fedora жүйесіне арналған. Fedora Atomic, Silverblue және Kinoite
тексерілген жоқ. Бұл сынаққа Fedora ARM64 жүйесін нақты аппараттық жабдықта
тексеру кірмейді.

## 1. Тәуелділіктерді орнату және жаңарту

Gateway үшін .NET және ASP.NET Core орындалу орталарының екеуі де
**тұрақты 10.0 тармағындағы 10.0.16 немесе жаңарақ нұсқада**, мьютекстерді
қолдайтын **SQLite 3.54.1 немесе жаңарақ нұсқа**, `systemd-creds` бар systemd
және шығарылым қолтаңбаларын тексеру үшін **OpenSSL 3.5 немесе жаңарақ нұсқа**
қажет. Архивтегі нативті көмекші өзіне статикалық байланыстырылған OpenSSL
көшірмесін қамтиды; жүйелік кітапхана оның орнын алмастырмайды.

```sh
sudo dnf --refresh install aspnetcore-runtime-10.0 sqlite-libs openssl systemd \
    /usr/bin/curl tar gzip coreutils findutils gawk grep sed util-linux shadow-utils python3

sudo dnf --refresh upgrade aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl
```

`aspnetcore-runtime-10.0` пакеті екі орындалу ортасын да орнатады.
`/usr/bin/curl` жолы DNF-ке бұрыннан орнатылған `curl-minimal` немесе
сәйкес `curl` пакетін пайдалануға мүмкіндік береді.

**Екінші пәрменді өткізіп алмаңыз.** Бастапқы Fedora 45-1.4 бейнесінде
SQLite 3.53.4 болды; `dnf install` оны жаңартпай қалдырды. Бөлек
`dnf upgrade` пәрмені тұрақты жаңартулардан SQLite 3.54.1 нұсқасын орнатты.
Жаңартуды BlockPost орнатқышынан **бұрын** орындаңыз: орнатқыш
`exchange.json` ішінде кітапхананың символдық сілтемелері шешілген нақты
физикалық жолын сақтайды.

Тексерілген ортада `aspnetcore-runtime-10.0` және `dotnet-runtime-10.0`
10.0.16-1.fc45, `sqlite-libs` 3.54.1-2.fc45, `openssl` 4.0.4-1.fc45
және `systemd` 262-3.fc45 орнатылған.

Нақты орнатылған нұсқаларды және SQLite қолжетімділігін тексеріңіз:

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

`dotnet --list-runtimes` шығысында қажетті 10.0.x нұсқасындағы
`Microsoft.NETCore.App` және `Microsoft.AspNetCore.App` болуы керек.
`dotnet-host` пакетінің нұсқасы ғана осы орындалу орталарының бар екенін
растамайды.

Бұл сынақта Fedora 44 тексерілмеді: оның тұрақты репозиторийлеріндегі
SQLite 3.51.2 нұсқасы Gateway талабынан төмен. Көрсетілген пәрмендер ескі
кітапхананы үйлесімді етпейді. Жүйелік SQLite тым ескі болса, бөлек
кітапхананы орнату тәртібін [орыс тіліндегі жалпы нұсқаулықтан](DEPLOY.md) қараңыз.

## 2. Жарияланған архивті орнату

Шығарылым репозиторийінің сенімді көшірмесінің түбірінен орындаңыз:

```sh
sudo sh install.sh 4.0.1
/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll --version
```

Орнатқыш x64 немесе ARM64 архивін таңдайды, `SHA384SUMS` файлының екі
қолтаңбасын және архивтің SHA-384 бақылау сомасын тексереді, қызметтің
тіркелгісін жасайды, конфигурацияны және systemd unit файлдарын орнатады.
Қолданбаның күтілетін нұсқасы — `4.0.1`.

`/etc/blockpost-gateway/exchange.json` ішіндегі `sqliteLibrary` мәнін
тексеріңіз: ол жоғарыдағы тексеруде көрсетілген қазіргі физикалық файлға
сілтеуі керек. SQLite BlockPost орнатылғаннан кейін жаңартылып, бұрынғы
файл жойылса, `init` орындамас немесе қызметті қайта іске қоспас бұрын
осы жолды `sudoedit` арқылы жаңартыңыз.

## 3. Fedora .NET жинағына systemd сүзгісін бейімдеу

Тексерілген Fedora 45 жүйесінде 4.0.1 нұсқасының бастапқы init unit файлы
`SIGSYS` сигналымен тоқтады: сүзгі .NET процесінің `sched_setaffinity`
шақыруын бұғаттады. x64 жүйесінде бұл шақыруға рұқсат берілгеннен кейін
келесі `sched_setscheduler` шақыруы бұғатталды. Орнатылған Fedora .NET
жинағы үшін **екі** қызметке де мына екі ерекшелікті қосыңыз:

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

Бұл жол бастапқы unit файлының сүзгісіне екі шақыруды қосады. Бос
`SystemCallFilter=` жолын қоспаңыз: ол сүзгіні бастапқы бос күйіне түсіреді.
`NoNewPrivileges`, бос capabilities жиыны және `RestrictRealtime` қоса
алғанда, қалған шектеулер сақталады. SELinux-ті өшіру қажет емес.
Осы ерекшеліктерсіз тек `SystemCallErrorNumber=EPERM` орнату сынақта
көмектеспеді: CoreCLR `HRESULT 0x8007054F` қатесімен аяқталды.

## 4. Шлюзді баптау және тексеру

[Орыс тіліндегі жалпы орналастыру нұсқаулығын](DEPLOY.md) жалғастырыңыз:
жергілікті TCP маршруттарын және сенімді сәйкестіктерді баптаңыз,
кілттер қоймасына арналған шифрланған credential файлын дайындап,
`blockpost-gateway-init.service` іске қосыңыз. Одан кейін тікелей кіріс
нүктелерін баптап, қызметті іске қосыңыз.

Тасымал TLS үшін Gateway талап ететін профильге сай сертификат пен кілтті
пайдаланыңыз. Жабық кілт `blockpost-gateway` иелігінде болып, `0400` немесе
`0600` режиміндегі кәдімгі файл болуы керек; топқа `0640` арқылы қолжетімділік
беру жарамайды. `trust.json` файлын тек қызмет тіркелгісі оқуы керек.

```sh
sudo systemctl is-active blockpost-gateway.service
sudo journalctl -u blockpost-gateway.service -n 50 --no-pager
getenforce
```

Күтілетін нәтиже: `active` күйі, журналдағы `BLOCKPOST_GATEWAY_READY` жазбасы
және SELinux `Enforcing` режимі. Қызмет `SYS` арқылы тоқтаса, екі drop-in
файлын мына пәрменмен тексеріңіз:
`systemctl cat blockpost-gateway-init.service blockpost-gateway.service`.

Баптағаннан кейін сервер сертификатына сенім білдіріп, оны тексере отырып,
[клиент сертификатынсыз BlockPost HTTPS 403 бетін](DEPLOY.md#gateway-probe)
тексеріңіз. Әр қосылған тасымал арқылы TCP қызметіңізге жаңа
аутентификацияланған қосылым орнатыңыз. QUIC-ті бөлек тексеріңіз.
Сырттан кіру үшін қолданыстағы желіаралық экранда тек нақты бапталған
мекенжайлар мен порттарға рұқсат беріңіз: QUIC үшін UDP, ал WSS және
TLS/TCP үшін TCP қажет.

## Дереккөздер

- [Fedora жүйесіне .NET орнату — Microsoft](https://learn.microsoft.com/en-us/dotnet/core/install/linux-fedora).
- [ASP.NET Core Runtime 10.0 — Fedora пакеттері](https://packages.fedoraproject.org/pkgs/dotnet10.0/aspnetcore-runtime-10.0/).
- [SQLite — Fedora пакеттері](https://packages.fedoraproject.org/pkgs/sqlite/sqlite-libs/).
- [SystemCallFilter — systemd 262 құжаттамасы](https://www.freedesktop.org/software/systemd/man/262/systemd.exec.html).
