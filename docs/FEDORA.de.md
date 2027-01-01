# BlockPost Gateway unter Fedora

[Русский](FEDORA.md) · [English](FEDORA.en.md) · [Deutsch](FEDORA.de.md) · [Français](FEDORA.fr.md) · [Қазақша](FEDORA.kk.md) · [Татарча](FEDORA.tt.md) · [Türkçe](FEDORA.tr.md)

Am 01.01.2027 wurden die veröffentlichten Archive von **BlockPost 4.0.1** unter
Fedora Linux **45** Cloud Base geprüft: x64 mit WHPX-Hardwarevirtualisierung
und ARM64 unter QEMU TCG auf einem Windows-PC mit x64-Prozessor. Auf beiden
Architekturen waren Installation, systemd-Initialisierung, die HTTPS-403-Seite
mit BlockPost-Design und Zertifikatsprüfung sowie eine neue SSH-Verbindung über
TLS/TCP, WSS und QUIC erfolgreich. SELinux blieb im Modus Enforcing.

Verwenden Sie die üblichen [Linux-Archive für x64 und ARM64 aus Version 4.0.1](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1)
und `install.sh` aus einer vertrauenswürdigen Arbeitskopie dieser Version.
Installieren Sie Abhängigkeiten mit DNF aus den stabilen Fedora-Paketquellen.
Diese Anleitung gilt für die herkömmliche paketbasierte Fedora-Installation
mit systemd. Fedora Atomic, Silverblue und Kinoite wurden nicht geprüft.
Ein Test auf physischer Fedora-ARM64-Hardware ist in diesem Durchlauf nicht enthalten.

## 1. Abhängigkeiten installieren und aktualisieren

Gateway benötigt beide Laufzeitumgebungen für .NET und ASP.NET Core,
**Version 10.0.16 oder neuer aus dem stabilen 10.0-Zweig**, SQLite **ab 3.54.1**
mit Mutex-Unterstützung, systemd mit `systemd-creds` und OpenSSL **ab 3.5**
zur Prüfung der Release-Signaturen. Das native Hilfsprogramm im Archiv enthält
eine eigene statisch eingebundene OpenSSL-Version; die Systembibliothek ersetzt sie nicht.

```sh
sudo dnf --refresh install aspnetcore-runtime-10.0 sqlite-libs openssl systemd \
    /usr/bin/curl tar gzip coreutils findutils gawk grep sed util-linux shadow-utils python3

sudo dnf --refresh upgrade aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl
```

Das Paket `aspnetcore-runtime-10.0` installiert beide Laufzeitumgebungen.
Mit `/usr/bin/curl` kann DNF ein bereits installiertes `curl-minimal` oder ein
passendes `curl`-Paket verwenden.

**Überspringen Sie den zweiten Befehl nicht.** Das ursprüngliche Abbild
Fedora 45-1.4 enthielt SQLite 3.53.4; `dnf install` ließ diese Version unverändert.
Erst `dnf upgrade` installierte SQLite 3.54.1 aus den stabilen Aktualisierungen.
Führen Sie das Update **vor** dem BlockPost-Installationsprogramm aus:
Es speichert den aufgelösten physischen Bibliothekspfad in `exchange.json`.

In der geprüften Umgebung waren `aspnetcore-runtime-10.0` und
`dotnet-runtime-10.0` 10.0.16-1.fc45, `sqlite-libs` 3.54.1-2.fc45,
`openssl` 4.0.4-1.fc45 und `systemd` 262-3.fc45 installiert.

Prüfen Sie die tatsächlichen Versionen und die Verfügbarkeit von SQLite:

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

Die Ausgabe von `dotnet --list-runtimes` muss `Microsoft.NETCore.App` und
`Microsoft.AspNetCore.App` in der erforderlichen 10.0.x-Version enthalten.
Die Versionsnummer von `dotnet-host` allein belegt nicht, dass diese Laufzeiten vorhanden sind.

Fedora 44 wurde in diesem Durchlauf nicht geprüft: SQLite 3.51.2 aus seinen
stabilen Paketquellen liegt unter der Mindestversion von Gateway. Die gezeigten
Befehle machen eine ältere Bibliothek nicht kompatibel. Falls die Systemversion
zu alt ist, finden Sie die Installation einer separaten Bibliothek in der
[allgemeinen Anleitung auf Russisch](DEPLOY.md).

## 2. Das veröffentlichte Archiv installieren

Führen Sie im Stammverzeichnis einer vertrauenswürdigen Arbeitskopie der Version Folgendes aus:

```sh
sudo sh install.sh 4.0.1
/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll --version
```

Das Installationsprogramm wählt das Archiv für x64 oder ARM64, prüft beide
Signaturen von `SHA384SUMS` und die SHA-384-Prüfsumme des Archivs, erstellt das
Dienstkonto und installiert Konfiguration und Unit-Dateien. Die erwartete
Anwendungsversion ist `4.0.1`.

Prüfen Sie `sqliteLibrary` in `/etc/blockpost-gateway/exchange.json`:
Der Eintrag muss auf die aktuelle physische Datei aus der obigen Prüfung zeigen.
Wurde SQLite nach BlockPost aktualisiert und die bisherige Datei entfernt,
passen Sie den Pfad mit `sudoedit` an, bevor Sie `init` ausführen oder den Dienst neu starten.

## 3. Den systemd-Filter für den Fedora-.NET-Build anpassen

Unter dem geprüften Fedora 45 endete die ursprüngliche Init-Unit von 4.0.1
mit `SIGSYS`: Der Filter blockierte `sched_setaffinity` im .NET-Prozess.
Nachdem dieser Aufruf auf x64 erlaubt war, wurde als Nächstes
`sched_setscheduler` blockiert. Ergänzen Sie für den installierten Fedora-.NET-Build
zwei Ausnahmen in **beiden** Diensten:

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

Die Zeile ergänzt den Filter der ursprünglichen Unit um zwei Aufrufe.
Fügen Sie kein leeres `SystemCallFilter=` hinzu: Dies würde den Filter zurücksetzen.
Alle übrigen Einschränkungen bleiben erhalten, darunter `NoNewPrivileges`,
die leere Capability-Menge und `RestrictRealtime`. SELinux muss nicht deaktiviert
werden. Nur `SystemCallErrorNumber=EPERM` ohne diese Ausnahmen zu setzen,
hat im Test nicht funktioniert: CoreCLR scheiterte mit `HRESULT 0x8007054F`.

## 4. Gateway konfigurieren und prüfen

Fahren Sie mit der [allgemeinen Bereitstellungsanleitung auf Russisch](DEPLOY.md)
fort: Konfigurieren Sie lokale TCP-Routen und vertrauenswürdige Identitäten,
bereiten Sie das verschlüsselte Credential für den Schlüsselspeicher vor und
führen Sie `blockpost-gateway-init.service` aus. Konfigurieren Sie danach die
direkten Eingänge und starten Sie den Dienst.

Für Transport-TLS benötigen Sie Zertifikat und Schlüssel gemäß dem vorgeschriebenen
Gateway-Profil. Der private Schlüssel muss `blockpost-gateway` gehören und eine
reguläre Datei mit Modus `0400` oder `0600` sein; Gruppenzugriff mit `0640`
ist ungeeignet. `trust.json` darf nur für das Dienstkonto lesbar sein.

```sh
sudo systemctl is-active blockpost-gateway.service
sudo journalctl -u blockpost-gateway.service -n 50 --no-pager
getenforce
```

Erwartet werden der Zustand `active`, der Protokolleintrag
`BLOCKPOST_GATEWAY_READY` und SELinux `Enforcing`. Falls der Dienst mit `SYS`
beendet wurde, prüfen Sie beide Drop-ins mit
`systemctl cat blockpost-gateway-init.service blockpost-gateway.service`.

Prüfen Sie nach der Einrichtung die [HTTPS-403-Seite im BlockPost-Design ohne Clientzertifikat](DEPLOY.md#gateway-probe)
mit Vertrauen in das Serverzertifikat und dessen Prüfung. Stellen Sie über jeden
aktivierten Transport eine neue authentifizierte Verbindung zu Ihrem TCP-Dienst
her. Prüfen Sie QUIC separat. Erlauben Sie für externen Zugriff in der bestehenden
Firewall nur die tatsächlich konfigurierten Adressen und Ports: QUIC benötigt
UDP, WSS und TLS/TCP benötigen TCP.

## Quellen

- [.NET unter Fedora installieren — Microsoft](https://learn.microsoft.com/en-us/dotnet/core/install/linux-fedora).
- [ASP.NET Core Runtime 10.0 — Fedora-Pakete](https://packages.fedoraproject.org/pkgs/dotnet10.0/aspnetcore-runtime-10.0/).
- [SQLite — Fedora-Pakete](https://packages.fedoraproject.org/pkgs/sqlite/sqlite-libs/).
- [SystemCallFilter — Dokumentation zu systemd 262](https://www.freedesktop.org/software/systemd/man/262/systemd.exec.html).
