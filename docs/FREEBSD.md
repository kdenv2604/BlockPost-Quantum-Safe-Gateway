# BlockPost Quantum-Safe Gateway на FreeBSD

| Система | Архив BlockPost |
|---|---|
| FreeBSD 14.5-p5 i386 | `*-freebsd-i386.tar.gz` |
| FreeBSD 15.1 x64 (amd64) | `*-freebsd-x64.tar.gz` |
| FreeBSD 15.1 ARM64 | `*-freebsd-arm64.tar.gz` |
| FreeBSD 14.5 powerpc64le | `*-freebsd-powerpc64le-QEMU.tar.gz` |

Сборки BlockPost 4.0.1 и рантаймов r4 для powerpc64le проверены под QEMU. Проверка на оборудовании IBM POWER ещё предстоит.

## Установка на чистой машине

Установщик скачивает .NET и ASP.NET Core 10.0.16. Для i386, x64 и ARM64 используются архивы `r3`. Для powerpc64le используются архивы `r4` с отдельным комплектом нативных библиотек. Для офлайн-установки используйте файлы из [таблицы рантаймов](../deploy/freebsd/RUNTIME.md).

Возьмите `install-freebsd.sh`, `tools/release-verification.sh` и `release-keys/` из одной доверенной копии этого репозитория. Из её корня выполните от root:

```sh
sh install-freebsd.sh 4.0.1
```

Скрипт определит архитектуру, установит зависимости через `pkg`, проверит обе подписи `SHA384SUMS` и SHA‑384 архива BlockPost. Затем скачает .NET и ASP.NET Core 10.0.16 для выбранной платформы, сверит закреплённые SHA‑256 и установит рантаймы рядом со шлюзом. [Выпуск BlockPost 4.0.1](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1) · [Рантаймы .NET](https://github.com/kdenv2604/runtime/releases/tag/freebsd-v10.0.16)

На x64 и ARM64 установщик получает `libunwind-devel` из подписанного репозитория FreeBSD Latest, если пакета ещё нет. Остальные зависимости он устанавливает из настроенных системных репозиториев.

В архив входит нативная SQLite 3.55.0 с мьютексами. Установщик размещает её рядом со шлюзом. [Происхождение SQLite](../deploy/freebsd/SQLITE.md)

На FreeBSD ARM64 используйте системный размер TCP-буфера отправки. В проверке 4.0.0 на FreeBSD 15.1 ARM64 с системным `SO_SNDBUF` 49 032 байта обмен по 1 МиБ в обе стороны с обоими EOF занял 18 мс. С принудительным буфером 4 КиБ тот же loopback-тест занял 61,985 с. Минимальный рабочий буфер не измерялся.

Для установки без доступа к GitHub передайте каталог с нужным архивом BlockPost, `SHA384SUMS`, обеими подписями и архивами рантаймов. Для проверки подписей нужен OpenSSL 3.5 или новее. На i386, x64 и ARM64 заранее установите ICU и MIT Kerberos. На x64 и ARM64 нужен `libunwind-devel` с `libunwind.so.11`, на i386 нужны `libunwind` и `libinotify`. На powerpc64le положите рядом три архива r4. Установщик подключит ICU и Kerberos из архива зависимостей. [Имена файлов рантаймов](../deploy/freebsd/RUNTIME.md)

```sh
sh install-freebsd.sh 4.0.1 --from-directory /path/to/archives
```

Установщик готовит службу `blockpost_gateway`, ключ хранилища и базовую конфигурацию. При существующей установке он выдаст её путь. Для обслуживания FreeBSD запускайте и останавливайте шлюз через `service blockpost_gateway`. Перед обновлением сохраните `/var/db/blockpost-gateway` и `/usr/local/etc/blockpost-gateway` с исходными правами и владельцами. Защитите резервную копию `vault.key` так же, как ключ на исходном узле.

## Настроить маршруты и включить службу

1. В `/usr/local/etc/blockpost-gateway/exchange.json` замените пример `local-service` своим маршрутом. Для 64 туннелей задайте `"maximumConcurrentTunnels": 64`. [Лимиты шлюза](DEPLOY.md#gateway-capacity)
2. Для входящих соединений скопируйте `direct.json.example` в `direct.json`, укажите порты, доверенную цепочку сертификата имени шлюза и закрытый ключ с доступом только у пользователя службы. Пример использует TCP/UDP 9443 для WSS/QUIC и TCP 8444 для прямого TLS. Для публикации на 443 перенаправляйте TCP и UDP, оставляя TLS на Gateway.
3. Для исходящих CONNECT скопируйте `outbound.json.example` в `outbound.json` и укажите адреса, маршруты и проверенные идентификаторы соседей. Партнёров добавляют в `trust.json` либо через подтверждённое обучение. [Знакомство шлюзов и CONNECT](DEPLOY.md#gateway-learning)
4. Включите службу и проверьте её:

```sh
sysrc blockpost_gateway_enable=YES
service blockpost_gateway start
service blockpost_gateway status
su -m blockpost -c '/usr/local/libexec/blockpost-gateway/run-gateway.sh direction status'
```

Проверьте HTTPS 403 на WSS-порту без клиентского сертификата, затем свежий CONNECT через каждый включённый транспорт. При наличии QUIC проверьте UDP отдельно. Для HTTPS-проверки используйте клиент, который поддерживает TLS 1.3, `SecP384r1MLKEM1024` и ML‑DSA‑87 и доверяет цепочке шлюза. [Проверка HTTPS](DEPLOY.md#gateway-probe)

Приложение и рантаймы находятся в `/usr/local/libexec/blockpost-gateway`, настройки — в `/usr/local/etc/blockpost-gateway`, состояние — в `/var/db/blockpost-gateway`. Скрипт службы создаёт `/var/run/blockpost-gateway` при старте и запускает приложение от имени `blockpost`.
