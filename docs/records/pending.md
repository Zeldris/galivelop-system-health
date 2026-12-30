# Pendientes

## Pendiente

- (2026-12-28) La subida a `main` pide `.claude/gw.local.json` con los nombres privados. Está hecho en la máquina de
  desarrollo; un worktree o un contenedor nuevo no lo tiene y lo recibe en `GW_LOCAL_JSON` (el JSON, no la ruta).
- (2026-12-29) Python 3.10 ya no tiene soporte (DDD §3): decidir con la persona si el mínimo sube antes de la `1.0`.
- (2026-12-29) El espacio `gvsh` no está en la tabla de `galivelop-artifacts` (`gart/namespaces.json`): pedido con
  `P-77zc2c`. Hasta su Entrega `gart --owner gvsh` falla; validar sin `--owner` funciona. Al llegar, comprobar el
  commit y `gvsd close P-77zc2c`.
- (2026-12-29) Los sensores del procesador y la GPU de la Deck (`k10temp`, `amdgpu`, `acpitz`) no dan su límite
  (`/sys/class/hwmon`, 2026-12-29), así que `gvsh check` dice su temperatura y no la juzga. Falta el límite del chip,
  con su fuente, en el adaptador `steamos`.
- (2026-12-29) Para SH-42, SH-43 y SH-11: `gvsh.report/0` aún no lleva los repos a los que afecta un hallazgo ni sus
  remedios (DDD §2), y `check` no admite `<repo>`.
- (2026-12-29) Leves de la revisión de SH-7: dos sensores con el mismo nombre se juzgan aparte, pero el texto de
  `check` no dice cuál es cuál (el JSON sí, por `source`); `gvsh -- check` funciona en Python 3.14 y es un error de uso
  en 3.10; una salida cerrada antes de tiempo (`gvsh check | true`) deja un `BrokenPipeError`; el error de orden no
  reconocida enseña la línea entera y no solo la orden.
- (2026-12-29) `gvsh check` sale siempre con 0, también con hallazgos críticos: decidir con la persona qué código da
  antes de que lo use un script.
- (2026-12-29) `gvsh space` deja sin clasificar el almacén de podman (14,5 GB en la máquina de desarrollo): mezcla
  imágenes, que se bajan otra vez, con contenedores y volúmenes, que no. Lo que cada parte ocupa lo dice podman aparte.
- (2026-12-29) `gvsh space` no dice si una zona está en uso ni cuándo se usó: hace falta antes de que un plan
  proponga borrar algo.
- (2026-12-29) El test de `gvsh space` en la máquina real solo corre en el CI, porque recorre todos los discos. En la
  Deck se comprobó a mano el 2026-12-29 con `gvsh space`: 44 s, y las zonas suman 191,5 de los 193,0 GB de `/home`.
- (2026-12-29) Para SH-11, condición del plan: `steamapps/common` sale como `downloadable`, pero algunos juegos guardan
  ahí partidas y mods. Antes de proponer borrarlo hay que buscarlos.
- (2026-12-29) Leves de la revisión de SH-8, en montajes: un disco montado sobre un sitio con dueño (`/nix`) pierde ese
  dueño, porque gana el patrón `{disk}`; el mismo disco montado por partes fuera de la carpeta personal no se dice;
  `/root` o `/srv` como subvolúmenes propios salen como discos de datos; un repo montado aparte dentro de otro toma la
  clase del catálogo; un disco local montado dentro de una carpeta en red se mira; no se ha probado con una microSD
  cifrada ni con varias particiones.
- (2026-12-29) Leves de la revisión de SH-8, en el recorrido: un archivo con enlaces duros cuenta en la primera zona que
  lo ve; no está escrito de dónde salen `WORKERS`, `BATCH` y `SHARE` (`areas/walk.py`); un worktree cuyo repo está en un
  NFS caído puede colgar la lectura; un `.git` que es un enlace simbólico no se ve, y ese repo dentro de `target` saldría
  como `regenerable` (arreglarlo antes de que SH-11 borre nada).
- (2026-12-29) Leves de la revisión de los arreglos de SH-8: Ctrl-C en los primeros 120 ms de `gvsh space`, mientras se
  crean sus procesos, puede dejar trazas o salir con 0 (bloquear SIGINT con `pthread_sigmask` en el primer `submit` lo
  arregla casi siempre), y durante el análisis de la orden da un traceback; si a un proceso del reparto lo matan justo
  al cerrar, `gvsh space` puede quedarse colgado (1 de 34 intentos); cada AppImage abierta añade una línea a lo que no
  se mira.
- (2026-12-29) Leves de la revisión de SH-8, en podman: no se lee el `graphroot` de `storage.conf`; uno antiguo, con
  BoltDB, sale como vacío; si no se ha usado desde el arranque, el motivo que se enseña («…/alive (no existe)») no se
  entiende; ningún test llama al podman real.
- (2026-12-29) Para SH-10: ningún test cubre el empaquetado (el punto de entrada y que el wheel lleve los JSON de `catalogs`, `locales` y
  `schemas`).
- (2026-12-29) `gmod` no está instalado en la máquina de desarrollo (`command -v gmod`), y `gmod inventory` aún no está en ninguna versión publicada de `galivelop-models`: hasta entonces `gvsh check` dice que no pudo mirar el hardware para modelos ni los modelos. Probado con su rama `claude/h23-inventory`. Instalarlo lo decide la persona.
- (2026-12-29) `gvsh` busca `gvrun` y `gmod` en el PATH. Un servicio de systemd puede no tener `~/.local/bin` en el suyo, y saldrían como que no existen: mirarlo en la vigilancia (`0.3`) y en SH-10.
- (2026-12-29) El test que pregunta a los `gvrun` y `gmod` instalados se salta, con su motivo, donde no están; `REVIEW.md` pide que uno así falle en el CI. Hacerlo cuando `gmod inventory` esté publicado y el CI pueda instalarlos.
- (2026-12-29) Sin comprobar: si `gvrun` puede apuntar a un Ollama de otra máquina. Entonces `gvsh check` usaría la red a través de él (invariante 1); preguntarlo a `galivelop-runtime`.
- (2026-12-29) Lo que el catálogo de necesidades (SH-20) aún no sabe decir: la RAM que pide cada carga (imagen 7000 MB, voz 4096 MB, música 4 GB; es de SH-18 y SH-42); los 500 MB libres en la microSD del generador de vídeo; el `numpy` y el `scipy` del de música; Vulkan y las bibliotecas compartidas; si el Chromium de Playwright es el de la versión que se usa (solo se mira su carpeta); un contenedor de Docker (solo se miran los de podman); un Ollama en otro puerto.
- (2026-12-29) `galivelop-image-generator` tiene en su copia local un instalador en Rust que no está en su `main`: al fusionarse, añadirle `rustup` y `cc` en `catalogs/needs.json`.
- (2026-12-29) SH-20: un `blender` de otra versión en el PATH taparía el de su carpeta en `gvsh needs`, que diría «otra versión»: `program` devuelve el primero que encuentra. Se deja así hasta que pase.
- (2026-12-29) SH-20, leve: `gvsh needs` no cuenta lo que hay tras un enlace simbólico dentro de la carpeta de un sitio (`Folder` los deja fuera): un modelo enlazado y sin espacio libre sale `missing`/`room` aunque ya esté. Arreglo: que `Folder` declare los enlaces y se cuente su destino o se responda `unknown`.
- (2026-12-29) Instalador del frente de `gvsh` (con SH-36): al instalar o actualizar un AppImage en `~/Desktop/galivelop-apps/`, escribir sus miniaturas freedesktop con el monograma en `~/.cache/thumbnails/{normal,large,x-large,xx-large}/<md5 de la URI file://>.png`, con `Thumb::URI`, `Thumb::MTime` y `Thumb::Size`, y quitarlas al desinstalar. Lo pide el Aviso `A-tcg67n`, que trae la referencia (`gvsd show A-tcg67n`).
- (2026-12-30) SH-42, leve: `History.append` mira el último byte y escribe sin bloqueo entre medias. Dos medidas guardándose a la vez, una de ellas cortada, pueden dejar la otra pegada a ese trozo. Arreglo: `fcntl.flock` tras abrir. Muy raro: `gvsh` no mide con la máquina ocupada.
- (2026-12-30) SH-42, leve: ningún test prueba el lanzador contra el `gvrun hold` real (opciones, 75, 125, 126, 127 y reenvío de señales); el de los tests es una imitación. Hacerlo en el CI con `true` y el estado en una carpeta temporal, cuando el CI pueda instalar `gvrun`.
- (2026-12-30) SH-42, leve: una plaza ocupada sin nombre puede quedar tapada por otra con nombre que pasa de una capacidad rebajada: `Resource` no las distingue y `alone` puede salir verdadero.
- (2026-12-30) SH-42, leve: si una carga con turno propio llama por dentro a `gvrun hold` (el anime lo hace para `ffmpeg` en `gvag/tandas.py`), al cortarla esa orden recibe el SIGINT dos veces.
- (2026-12-30) `test_nothing_outlives_the_main_process` (`tests/test_areas.py`) falló una vez con «a process is still there» y pasó al repetirlo: parece depender de la carga de la máquina. Mirarlo si se repite.
- (2026-12-30) La cuota de `/tmp`, que comparten todas las sesiones, tumbó el check de una subida (`Errno 122`, 16 tests). Mientras esté casi lleno, subir con `TMPDIR` en una carpeta propia de `/dev/shm` y borrarla después; bajo `/home` no vale, porque `test_places_of_the_catalog_under_a_network_share` (`tests/test_survey.py`) prohíbe leer ahí y falla. Leve: que ese test no dependa de dónde estén los temporales.
- Monograma de este proyecto (GV/SH) ya hecho, para usarlo donde el repo muestre el suyo y en el frente (SH-36): `galivelop-video-generator`, commit 8531993, `docs/research/monogramas/galivelop-system-health.svg` (SVG 128×128). Lo trae el Aviso `A-cseyfe`.
- (2026-12-30) SH-42, leve: `record.from_data` no mira los rangos de una línea dañada del historial: un `memory_least` de 10^400 corta `gvsh measure` con `OverflowError` en `brakes._free`, y unos `seconds: -5` pasan por buenos y rompen el esquema.
- (2026-12-30) SH-42, leve: `gvsh.measure.0.schema.json` repite las listas de `room`, `bottleneck` y `figure`, y solo `Obstacle` se compara con el código en un test; `tests/schemas.py` no mira `additionalProperties` cuando es un esquema.
- (2026-12-30) SH-42, leve: un clon con `core.worktree` a otra carpeta vale para `find` por la del `.git`, y git trabaja en la otra. Resolverlo desde la carpeta de git y, si no es la propia, no darlo por bueno (`workloads/checkout.py`).
- (2026-12-30) SH-42, leve: en `clones._address`, `#` y `?` se cortan también en rutas locales y `file://`, donde git los toma tal cual: `file:///srv/c#/tool` da el nombre `c`. No separarlos sin esquema de red.
- (2026-12-30) SH-42, leve: direcciones mal escritas que aún enseñan la contraseña en `Checkout.origin`: `https//u:P@host/…`, `//u:P@host/…`, `https://tok/en#x@host`, y `git@host:a@b/tool` enseña `b/tool`. Darlas por no entendidas (`clones._address`).
- (2026-12-30) SH-42, leve: `clones._guess` puede dar un trozo de la contraseña como nombre en `gvsh space` con `https://u:pa/ss#w@host/…` sin comillas, que git corta en `#`. Vacío si el host no es válido y no hay `@`.
- (2026-12-30) SH-42, leve: en `gvsh space`, los worktrees de un `tool/.bare` sin `origin` salen como `.bare`, y dos proyectos así comparten dueño. Si el nombre empieza por punto, usar el de la carpeta que lo contiene (`areas/walk.py`).
- (2026-12-30) SH-42, leve: la forma `[git@host:22]:tool` (scp con puerto) da el nombre `22]:tool`. Quitar los corchetes de fuera antes de separar el usuario (`clones._address`).
- (2026-12-30) SH-42, leve: si la salida falla al escribir (`> /dev/full`), `gvsh measure <repo>` sale con 120 y no con 1, porque Python vuelve a escribir lo pendiente al cerrar. Llevar ese descriptor a `/dev/null` tras el fallo y probarlo con un subproceso (`measure._show`).

## Decidido

- (2026-12-29) SH-20: en `catalogs/needs.json`, las necesidades de `galivelop-developer` llevan `source: null` porque el repo es privado: se dice qué pide, no en qué archivo.
- (2026-12-28) La persona confirma que el nombre `galivelop-developer` y su descripción del mapa del DDD son publicables.
