# Fedora üzerinde BlockPost Gateway

[Русский](FEDORA.md) · [English](FEDORA.en.md) · [Deutsch](FEDORA.de.md) · [Français](FEDORA.fr.md) · [Қазақша](FEDORA.kk.md) · [Татарча](FEDORA.tt.md) · [Türkçe](FEDORA.tr.md)

Yayımlanmış **BlockPost 4.0.1** arşivleri, 1 Ocak 2027 tarihinde Fedora Linux
**45** Cloud Base üzerinde test edildi: x64, WHPX donanım sanallaştırmasıyla;
ARM64 ise x64 Windows bilgisayarda QEMU TCG emülasyonuyla çalıştırıldı.
Her iki mimaride de kurulum, systemd ile ilk hazırlık, sertifika doğrulamalı
BlockPost HTTPS 403 sayfası ve TLS/TCP, WSS, QUIC üzerinden yeni bir SSH
bağlantısı başarılı oldu. SELinux Enforcing modunda kaldı.

[4.0.1 sürümünün standart Linux x64 ve ARM64 arşivlerini](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1)
ve bu sürümün güvenilir depo kopyasındaki `install.sh` betiğini kullanın.
Bağımlılıklar, Fedora'nın kararlı depolarından standart DNF ile kurulur.
Bu kılavuz, systemd kullanan geleneksel paket tabanlı Fedora içindir.
Fedora Atomic, Silverblue ve Kinoite test edilmedi. Bu test çalışması,
fiziksel Fedora ARM64 donanımı üzerinde doğrulama içermez.

## 1. Bağımlılıkları kurma ve güncelleme

Gateway için .NET ve ASP.NET Core çalışma zamanlarının ikisi de
**kararlı 10.0 dalından 10.0.16 veya üzeri** olmalıdır. Ayrıca mutex
desteği olan **SQLite 3.54.1 veya üzeri**, `systemd-creds` içeren systemd
ve sürüm imzalarını doğrulamak için **OpenSSL 3.5 veya üzeri** gerekir.
Arşivdeki yerel yardımcı program, statik olarak bağlanmış kendi OpenSSL
kopyasını içerir; sistem kitaplığı bu kopyanın yerine geçmez.

```sh
sudo dnf --refresh install aspnetcore-runtime-10.0 sqlite-libs openssl systemd \
    /usr/bin/curl tar gzip coreutils findutils gawk grep sed util-linux shadow-utils python3

sudo dnf --refresh upgrade aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl
```

`aspnetcore-runtime-10.0` paketi her iki çalışma zamanını da kurar.
`/usr/bin/curl` belirtildiğinde DNF, önceden kurulu `curl-minimal`
veya uygun bir `curl` paketini kullanabilir.

**İkinci komutu atlamayın.** İlk Fedora 45-1.4 kalıbında SQLite 3.53.4
vardı; `dnf install` bu sürümü değiştirmedi. Ayrı bir `dnf upgrade`
komutu, kararlı güncellemelerden SQLite 3.54.1 sürümünü kurdu.
Güncellemeyi BlockPost kurucusundan **önce** çalıştırın: kurucu,
kitaplığın sembolik bağlantıları çözülmüş fiziksel yolunu `exchange.json`
dosyasına kaydeder.

Test ortamında `aspnetcore-runtime-10.0` ve `dotnet-runtime-10.0`
10.0.16-1.fc45, `sqlite-libs` 3.54.1-2.fc45, `openssl` 4.0.4-1.fc45
ve `systemd` 262-3.fc45 kuruluydu.

Gerçekte kurulu sürümleri ve SQLite'ın kullanılabilirliğini denetleyin:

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

`dotnet --list-runtimes` çıktısında gerekli 10.0.x sürümündeki
`Microsoft.NETCore.App` ve `Microsoft.AspNetCore.App` bulunmalıdır.
Yalnızca `dotnet-host` paketinin sürümü, bu çalışma zamanlarının kurulu
olduğunu kanıtlamaz.

Fedora 44 bu çalışmada test edilmedi: kararlı depolarındaki SQLite 3.51.2,
Gateway'in gerektirdiği en düşük sürümün altındadır. Yukarıdaki komutlar
eski bir kitaplığı uyumlu hâle getirmez. Sistemdeki SQLite çok eskiyse,
ayrı kitaplık kurulumunu [Rusça genel kılavuzdan](DEPLOY.md) inceleyin.

## 2. Yayımlanmış arşivi kurma

Sürüm deposunun güvenilir bir kopyasının kök dizininde çalıştırın:

```sh
sudo sh install.sh 4.0.1
/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll --version
```

Kurucu, x64 veya ARM64 arşivini seçer, `SHA384SUMS` dosyasının iki
imzasını ve arşivin SHA-384 özetini doğrular, hizmet hesabını oluşturur,
yapılandırmayı ve unit dosyalarını kurar. Beklenen uygulama sürümü `4.0.1`'dir.

`/etc/blockpost-gateway/exchange.json` içindeki `sqliteLibrary` değerini
kontrol edin: yukarıdaki denetimin gösterdiği güncel fiziksel dosyayı
göstermelidir. SQLite, BlockPost kurulduktan sonra güncellendiyse ve
önceki dosya kaldırıldıysa, `init` çalıştırmadan veya hizmeti yeniden
başlatmadan önce bu yolu `sudoedit` ile güncelleyin.

## 3. systemd filtresini Fedora'nın .NET derlemesine uyarlama

Test edilen Fedora 45 ortamında, 4.0.1 sürümünün özgün init unit dosyası
`SIGSYS` ile sonlandı: filtre, .NET sürecinin `sched_setaffinity`
çağrısını engelledi. x64 üzerinde bu çağrıya izin verildikten sonra
engellenen sonraki çağrı `sched_setscheduler` oldu. Kurulu Fedora .NET
derlemesi için **her iki** hizmete de şu iki istisnayı ekleyin:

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

Bu satır, özgün unit dosyasının filtresine iki çağrı ekler. Boş bir
`SystemCallFilter=` satırı eklemeyin: filtreyi sıfırlar. `NoNewPrivileges`,
boş capability kümesi ve `RestrictRealtime` dâhil diğer kısıtlamalar
korunur. SELinux'u devre dışı bırakmak gerekmez. Bu istisnalar olmadan
yalnızca `SystemCallErrorNumber=EPERM` ayarı testte işe yaramadı:
CoreCLR, `HRESULT 0x8007054F` ile başarısız oldu.

## 4. Ağ geçidini yapılandırma ve doğrulama

[Rusça genel dağıtım kılavuzuyla](DEPLOY.md) devam edin: yerel TCP
rotalarını ve güvenilir kimlikleri yapılandırın, anahtar kasası için
şifrelenmiş credential dosyasını hazırlayın ve
`blockpost-gateway-init.service` hizmetini çalıştırın. Ardından doğrudan
giriş noktalarını yapılandırıp hizmeti başlatın.

Taşıma TLS'i için Gateway'in gerektirdiği profile uygun bir sertifika ve
anahtar kullanın. Özel anahtarın sahibi `blockpost-gateway` olmalı ve
anahtar, `0400` veya `0600` modunda normal bir dosya olmalıdır; `0640`
ile grup erişimi uygun değildir. `trust.json` dosyasını yalnızca hizmet
hesabı okuyabilmelidir.

```sh
sudo systemctl is-active blockpost-gateway.service
sudo journalctl -u blockpost-gateway.service -n 50 --no-pager
getenforce
```

Beklenen sonuçlar: `active` durumu, günlükte `BLOCKPOST_GATEWAY_READY`
kaydı ve SELinux `Enforcing` modu. Hizmet `SYS` ile sonlandıysa,
iki ek yapılandırma dosyasını da şu komutla inceleyin:
`systemctl cat blockpost-gateway-init.service blockpost-gateway.service`.

Yapılandırmadan sonra sunucu sertifikasına güvenerek ve sertifikayı
doğrulayarak [istemci sertifikası olmadan BlockPost HTTPS 403 sayfasını](DEPLOY.md#gateway-probe)
denetleyin. Etkin her taşıma üzerinden TCP hizmetinize kimliği doğrulanmış
yeni bir bağlantı açın. QUIC'i ayrı denetleyin. Dış erişim için mevcut
güvenlik duvarında yalnızca gerçekte yapılandırılmış adreslere ve portlara
izin verin: QUIC için UDP, WSS ve TLS/TCP için TCP gerekir.

## Kaynaklar

- [Fedora üzerinde .NET kurulumu — Microsoft](https://learn.microsoft.com/en-us/dotnet/core/install/linux-fedora).
- [ASP.NET Core Runtime 10.0 — Fedora paketleri](https://packages.fedoraproject.org/pkgs/dotnet10.0/aspnetcore-runtime-10.0/).
- [SQLite — Fedora paketleri](https://packages.fedoraproject.org/pkgs/sqlite/sqlite-libs/).
- [SystemCallFilter — systemd 262 belgeleri](https://www.freedesktop.org/software/systemd/man/262/systemd.exec.html).
