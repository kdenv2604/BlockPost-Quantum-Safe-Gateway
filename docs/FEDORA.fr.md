# BlockPost Gateway sur Fedora

[Русский](FEDORA.md) · [English](FEDORA.en.md) · [Deutsch](FEDORA.de.md) · [Français](FEDORA.fr.md) · [Қазақша](FEDORA.kk.md) · [Татарча](FEDORA.tt.md) · [Türkçe](FEDORA.tr.md)

Le 01/01/2027, les archives publiées de **BlockPost 4.0.1** ont été testées sur
Fedora Linux **45** Cloud Base : x64 avec la virtualisation matérielle WHPX,
et ARM64 sous QEMU TCG sur un PC Windows x64. Sur les deux architectures,
l'installation, l'initialisation systemd, la page HTTPS 403 aux couleurs de
BlockPost avec vérification du certificat et une nouvelle connexion SSH via
TLS/TCP, WSS et QUIC ont réussi. SELinux est resté en mode Enforcing.

Utilisez les [archives Linux x64 et ARM64 habituelles de la version 4.0.1](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1)
et `install.sh` depuis une copie de confiance du dépôt correspondant à cette
version. Installez les dépendances avec DNF depuis les dépôts stables de Fedora.
Ce guide concerne Fedora classique, avec gestion des paquets et systemd.
Fedora Atomic, Silverblue et Kinoite n'ont pas été testées. Cette campagne ne
comprend pas de test sur du matériel physique exécutant Fedora ARM64.

## 1. Installer et mettre à jour les dépendances

Gateway nécessite les deux environnements d'exécution .NET et ASP.NET Core,
en version **10.0.16 ou ultérieure de la branche stable 10.0**, SQLite
**3.54.1 ou ultérieure** avec prise en charge des mutex, systemd avec
`systemd-creds` et OpenSSL **3.5 ou ultérieure** pour vérifier les signatures
de la version publiée. L'outil auxiliaire natif de l'archive contient sa propre
copie d'OpenSSL liée statiquement ; la bibliothèque système ne la remplace pas.

```sh
sudo dnf --refresh install aspnetcore-runtime-10.0 sqlite-libs openssl systemd \
    /usr/bin/curl tar gzip coreutils findutils gawk grep sed util-linux shadow-utils python3

sudo dnf --refresh upgrade aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl
```

Le paquet `aspnetcore-runtime-10.0` installe les deux environnements d'exécution.
Le chemin `/usr/bin/curl` permet à DNF d'utiliser `curl-minimal` s'il est déjà
installé, ou un paquet `curl` approprié.

**Ne sautez pas la deuxième commande.** L'image initiale Fedora 45-1.4 contenait
SQLite 3.53.4, que `dnf install` a conservée. Une commande `dnf upgrade`
distincte a installé SQLite 3.54.1 depuis les mises à jour stables. Effectuez
cette mise à jour **avant** l'installateur BlockPost : celui-ci enregistre le
chemin physique résolu de la bibliothèque dans `exchange.json`.

Dans l'environnement testé, `aspnetcore-runtime-10.0` et `dotnet-runtime-10.0`
étaient en version 10.0.16-1.fc45, `sqlite-libs` en 3.54.1-2.fc45,
`openssl` en 4.0.4-1.fc45 et `systemd` en 262-3.fc45.

Vérifiez les versions réellement installées et la disponibilité de SQLite :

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

La sortie de `dotnet --list-runtimes` doit contenir `Microsoft.NETCore.App`
et `Microsoft.AspNetCore.App` dans la version 10.0.x requise. La version du
seul paquet `dotnet-host` ne prouve pas la présence de ces environnements.

Fedora 44 n'a pas été testée dans cette campagne : SQLite 3.51.2 de ses dépôts
stables est inférieure au minimum requis par Gateway. Les commandes ci-dessus
ne rendent pas une ancienne bibliothèque compatible. Si la SQLite système est
trop ancienne, consultez la procédure d'installation d'une bibliothèque séparée
dans le [guide général en russe](DEPLOY.md).

## 2. Installer l'archive publiée

Depuis la racine d'une copie de confiance du dépôt correspondant à la version, exécutez :

```sh
sudo sh install.sh 4.0.1
/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll --version
```

L'installateur choisit l'archive x64 ou ARM64, vérifie les deux signatures de
`SHA384SUMS` et l'empreinte SHA-384 de l'archive, crée le compte du service et
installe la configuration et les fichiers d'unité. La version attendue de
l'application est `4.0.1`.

Vérifiez `sqliteLibrary` dans `/etc/blockpost-gateway/exchange.json` : ce champ
doit pointer vers le fichier physique actuel indiqué par la vérification
ci-dessus. Si SQLite a été mise à jour après BlockPost et que l'ancien fichier
a été supprimé, corrigez ce chemin avec `sudoedit` avant `init` ou le
redémarrage du service.

## 3. Adapter le filtre systemd à la version Fedora de .NET

Sur Fedora 45 dans l'environnement testé, l'unité d'initialisation d'origine
de la version 4.0.1 s'arrêtait avec `SIGSYS` : le filtre bloquait l'appel
`sched_setaffinity` du processus .NET. Après autorisation de cet appel sur x64,
le suivant à être bloqué était `sched_setscheduler`. Pour la version Fedora
de .NET installée, ajoutez ces deux exceptions aux **deux** services :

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

Cette ligne ajoute deux appels au filtre de l'unité d'origine. N'ajoutez pas
de directive `SystemCallFilter=` vide : elle réinitialiserait le filtre.
Les autres restrictions, notamment `NoNewPrivileges`, l'ensemble vide de
capabilities et `RestrictRealtime`, restent actives. Il n'est pas nécessaire
de désactiver SELinux. Le seul réglage `SystemCallErrorNumber=EPERM`, sans
ces exceptions, n'a pas fonctionné lors du test : CoreCLR a échoué avec
`HRESULT 0x8007054F`.

## 4. Configurer et vérifier la passerelle

Poursuivez avec le [guide général de déploiement en russe](DEPLOY.md) :
configurez les routes TCP locales et les identités de confiance, préparez
le credential chiffré du coffre de clés et lancez
`blockpost-gateway-init.service`. Configurez ensuite les points d'entrée
directs et démarrez le service.

Pour le TLS de transport, utilisez un certificat et une clé conformes au
profil requis par Gateway. La clé privée doit appartenir à `blockpost-gateway`
et être un fichier ordinaire en mode `0400` ou `0600` ; un accès de groupe
en mode `0640` ne convient pas. Seul le compte du service doit pouvoir lire
`trust.json`.

```sh
sudo systemctl is-active blockpost-gateway.service
sudo journalctl -u blockpost-gateway.service -n 50 --no-pager
getenforce
```

Les résultats attendus sont l'état `active`, une entrée
`BLOCKPOST_GATEWAY_READY` dans le journal et SELinux `Enforcing`. Si le service
s'est arrêté avec `SYS`, examinez les deux fichiers de surcharge avec
`systemctl cat blockpost-gateway-init.service blockpost-gateway.service`.

Après configuration, vérifiez la [page HTTPS 403 BlockPost sans certificat client](DEPLOY.md#gateway-probe)
en accordant votre confiance au certificat serveur et en le vérifiant.
Ouvrez une nouvelle connexion authentifiée vers votre service TCP via chaque
transport activé. Vérifiez QUIC séparément. Pour les accès externes, n'autorisez
dans le pare-feu existant que les adresses et ports réellement configurés :
QUIC nécessite UDP, tandis que WSS et TLS/TCP nécessitent TCP.

## Sources

- [Installer .NET sur Fedora — Microsoft](https://learn.microsoft.com/en-us/dotnet/core/install/linux-fedora).
- [ASP.NET Core Runtime 10.0 — paquets Fedora](https://packages.fedoraproject.org/pkgs/dotnet10.0/aspnetcore-runtime-10.0/).
- [SQLite — paquets Fedora](https://packages.fedoraproject.org/pkgs/sqlite/sqlite-libs/).
- [SystemCallFilter — documentation systemd 262](https://www.freedesktop.org/software/systemd/man/262/systemd.exec.html).
