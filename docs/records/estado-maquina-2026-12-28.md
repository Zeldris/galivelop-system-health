# Estado de la máquina, 2026-12-28

Foto de partida del DDD, tomada en solo lectura con la máquina en uso (varias sesiones de trabajo abiertas). Un dato
suelto no es una tendencia: sirve para elegir qué mirar primero.

| Qué | Medida | Orden |
|---|---|---|
| Sistema | SteamOS 3.9.10, núcleo 7.2.15 (neptune), raíz en solo lectura | `/etc/os-release`, `uname -r`, `steamos-readonly status` |
| Memoria | 14 GiB visibles, 5,8 disponibles | `free -h` |
| Intercambio | zram de 7,2 GiB con 5,6 usados; archivo de 1 GiB casi vacío | `swapon --show` |
| Memoria de vídeo | 1 GiB reservado y hasta 8 GiB compartidos (GTT) | `mem_info_{vram,gtt}_total` |
| Falta de memoria | `earlyoom` activo, `systemd-oomd` parado | `systemctl is-active` |
| Disco interno | `/home` de 226 GB con 49 libres (79 %); `/` de 5 GB al 82 % | `df -hT` |
| microSD | 115 GB con 42 libres; 41 GB de juegos y 33 GB de los repos | `df -hT`, `du` |
| `/tmp` | en memoria, 7,3 GB, al 51 %, con cuota por usuario | `df -h /tmp`, `findmnt /tmp` |
| Temperatura | CPU a 84 °C con carga | `hwmon` |
| Potencia | límite de 15 W, GPU en `auto`, ventilador a cargo de SteamOS | `steamosctl` |
| Batería | capacidad al 89 % de la de fábrica; carga limitada al 80 % | `power_supply`, `steamosctl` |
| Unidades fallidas | 69, casi todas de `drkonqi` procesando volcados antiguos | `systemctl --failed` |

## Lo que más ocupa en `/home` (169 GB)

| Carpeta | Tamaño | Clase |
|---|---|---|
| `~/Desktop/Desarrollos` (repos) | unos 53 GB | mezcla: código, salidas y compilaciones |
| `~/.local/share/galivelop-voice` | 20 GB | modelos, motor y proyectos |
| `~/.local/share/Steam` | 18 GB | juegos y datos de Steam |
| `~/.local/share/containers` | 14 GB | contenedores en uso e imágenes |
| `~/.ollama` | 13 GB | modelos |
| `~/.local/share/gvig` | 8,5 GB | modelos y proyectos |
| `~/.cache` | 7,1 GB | en principio regenerable, sin comprobar entrada a entrada |
| Dos carpetas `target` de Rust | 4 GB cada una | regenerable |

Podman da por recuperables 5,9 GB de imágenes sin contenedor activo. No se ha borrado nada.

## Lo que permite SteamOS

- **`/` es de solo lectura** y cada actualización la sustituye entera: lo instalado ahí con `pacman` se pierde.
- **`/etc` se pierde al actualizar**, salvo la lista de `/usr/lib/rauc/atomic-update-keep.conf` (entre otros, los
  `*.service` y sus drop-ins de `/etc/systemd/system`, pero no los `*.timer`, `sysctl.d` ni `udev`) y lo que se añada
  en `/etc/atomic-update.conf.d/*.conf`. Antes guarda una copia en `/var/lib/steamos-atomupd/etc_backup`.
- **Sobreviven** `/home`, y con él las unidades de `systemd --user`, y las carpetas que SteamOS lleva a `/home`:
  Flatpak, `/opt`, `/nix`, `/root`, `/srv`, `/var/log` y `/var/tmp`.
- **`steamosctl`** lee y cambia el límite de potencia, el nivel de la GPU, el gobernador de la CPU y el tope de carga
  a través del servicio de SteamOS. Leer funciona sin root; cambiar no se ha probado.
- **`sudo` pide contraseña**, y los servicios de usuario siguen vivos sin sesión abierta (*linger* activo).
