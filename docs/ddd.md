# DDD: galivelop-system-health

> **Estado:** aprobado por la persona el 2026-12-28, con la prioridad de D-12. Sus respuestas están integradas como
> [decisiones](#decisiones). Las medidas citadas salen de
> [la foto del 2026-12-28](records/estado-maquina-2026-12-28.md).

Repositorio: `galivelop-system-health`. Orden y paquete: `gvsh`. Espacio de artefactos: `gvsh`.

## 1. Propósito

**Que la máquina sea lo más útil posible para los repos Galivelop.** Eso es lo prioritario: que cada repo tenga la memoria,
el sitio, la potencia y las herramientas que necesita, y que sus tareas pesadas acaben antes y sin cuelgues. Tener la
máquina sana, limpia y al día es el medio.

Hoy es una Steam Deck con SteamOS que hace a la vez de consola, puesto de desarrollo y servidor de IA local. El MVP cubre
la Deck y Linux; el diseño no cierra la puerta a ninguna otra máquina (D-1).

**Cómo se decide qué va primero (D-12):**

1. lo que desbloquea a un repo que hoy no puede trabajar;
2. lo que mejora una carga real de un repo, medida; antes, si ayuda a varios;
3. lo que mejora la máquina en general;
4. lo demás: juegos, comodidad, estética.

Si una mejora general perjudica a un repo, no se hace. Mientras la persona juega, manda el perfil de juego.

**Por qué hace falta.** Los repos Galivelop ya se topan con los límites de la máquina, y cada uno los esquiva por su
cuenta:

- **Disco:** la Deck se llenó con 40 GB de una sola carpeta de compilación. Hay al menos tres limpiadores distintos, y
  ninguno ve la máquina entera.
- **`/tmp`:** su cuota ha tumbado subidas y tests en varios repos, que lo tomaron por fallos de su código.
- **Memoria:** cuelgues al cargar dos modelos a la vez, y pruebas que arrancan con el intercambio ya casi lleno.
- **Herramientas:** contenedores de compilación casi iguales creados a mano, tres copias de Ollama y bibliotecas que
  SteamOS no trae.
- **Actualizaciones:** SteamOS borra lo que se instala fuera de los sitios que conserva, y nadie comprueba después qué
  falta.

**Éxito:**

- las cargas de los repos acaban antes, o caben donde no cabían, y lo demuestra una medida contra la de partida;
- una orden dice en menos de un minuto cómo está la máquina, qué frena a cada repo y qué se puede hacer;
- ningún repo vuelve a fallar por disco o `/tmp` llenos sin un aviso antes;
- tras una actualización de SteamOS, una orden dice qué falta y otra lo repone;
- cada mejora de rendimiento se queda solo si una medida de antes y después la respalda.

## 2. Lenguaje del dominio

| Término | Código | Significado |
|---|---|---|
| Sonda | `Probe` | Lee una cosa de la máquina, sin cambiar nada |
| Lectura | `Reading` | Lo que devuelve una sonda: valor, unidad, hora y origen; o que no se pudo leer, y por qué |
| Regla | `Rule` | Compara lecturas con un umbral y decide si hay hallazgo |
| Hallazgo | `Finding` | Algo que conviene saber o arreglar: gravedad (`info`, `warning`, `critical`), lecturas que lo prueban, repos a los que afecta y remedios |
| Informe | `Report` | Los hallazgos y lecturas de un momento |
| Remedio | `Remedy` | Una forma conocida de arreglar o mejorar algo: qué hace, permiso, capa, cómo se comprueba y cómo se deshace |
| Permiso | `Permission` | Quién decide que un remedio se aplique: `auto` (beneficio seguro, va solo), `ask` (pide permiso), `root` (va al cuaderno de root) o `guided` (lo hace la persona a mano, con una guía) |
| Beneficio seguro | `CertainBenefit` | Lo que cumple los cinco puntos del [§7](#7-permisos). Si uno falla o no se puede comprobar, no es seguro |
| Cuaderno de root | `RootLog` | El archivo Markdown con las órdenes que piden `sudo`: la persona las lanza y las marca como lanzadas |
| Capa | `Layer` | Dónde vive un cambio, y por tanto si sobrevive a una actualización ([§5](#5-capas-de-la-máquina)) |
| Plan | `Plan` | Las acciones concretas que se harían ahora, con lo que ganan. No cambia nada |
| Acción | `Action` | Un remedio aplicado a un objetivo concreto |
| Recibo | `Receipt` | Lo que hizo una acción: estado anterior, resultado, comprobación y cómo deshacerla |
| Zona | `Area` | Una parte del disco con un dueño y una clase |
| Clase | `AreaClass` | `regenerable` (se rehace sola), `downloadable` (se puede volver a bajar), `output` (trabajo de un repo) o `personal` |
| Dueño | `Owner` | Quién decide sobre una zona: un repo, una app, el sistema o la persona |
| Herramienta | `Tool` | Algo instalable: versión fijada, origen, sha256, capa y cómo se comprueba |
| Necesidad | `Need` | Lo que un repo pide a la máquina: una herramienta, sitio libre, un servicio |
| Ajuste | `Setting` | Un valor del sistema que se puede cambiar: potencia, GPU, intercambio, servicio |
| Perfil | `Profile` | Un conjunto de ajustes con nombre para un uso: `balanced`, `ai-run`, `build`, `gaming` |
| Capacidad | `Capability` | Algo que una máquina ofrece o no, o no se sabe: batería, control de potencia, Steam, microSD. Sondas y remedios dicen cuáles necesitan |
| Proceso parado | `IdleProcess` | Un proceso abierto que no está trabajando, según el [§7](#7-permisos) |
| Carga | `Workload` | Una tarea pesada típica de un repo (una imagen, una compilación, un render), con su medida de partida: tiempo, memoria, disco y temperatura |
| Medida | `Run` | Una ejecución medida de una carga. La **de partida** es la primera válida: acabó bien y nadie más tenía turno |
| Freno | `Bottleneck` | Lo que limita una carga: memoria, disco, `/tmp`, GPU, CPU, temperatura o una herramienta que falta |
| Equipo | `Equipment` | El hardware que la persona usa o tiene: lo que se detecta y lo que ella declara |
| Ensayo | `Trial` | Un ajuste aplicado por un tiempo, con medidas de antes y después; acaba en «se queda» o «se deshace» |

**Términos que se evitan.** «Optimizar» no es una acción: es un ajuste con su ensayo. «Parche» se separa en remedio
(cambia la máquina) y herramienta (instala algo). «Limpiar» siempre dice qué zona y de qué clase.

## 3. Contextos acotados

1. **Diagnóstico (núcleo).** Sondas, reglas, hallazgos e informe. Solo lee, no usa la red y no pide root.
2. **Cuidado (núcleo).** Remedios, planes, acciones y recibos. Es la única puerta por la que se cambia algo: los
   contextos 3, 4 y 5 proponen acciones y este las ejecuta.
3. **Espacio.** Zonas, dueños y clases: disco interno, microSD, `/tmp`, contenedores y Flatpak. Dice quién ocupa qué,
   cuánto se puede recuperar y qué conviene mover. Cada carpeta se cuenta una vez, aunque su disco esté montado en
   varios sitios; un montaje que no se mira (en red, por ejemplo) sale como no mirado. Ante la duda, una zona no sale
   como `regenerable` ni `downloadable`.
4. **Aprovisionamiento.** Herramientas y necesidades. Compara lo que los repos piden con lo que hay, instala lo que
   falta y lo repone tras una actualización de SteamOS. El catálogo de necesidades vive en este repo (D-5).
5. **Optimización (núcleo).** Cargas, frenos, perfiles y ensayos: qué limita a cada repo y qué ajuste lo mejora de
   verdad (memoria, intercambio, GPU, CPU, potencia, servicios de fondo, suspensión). El catálogo de cargas dice la
   orden de cada repo, o por qué no tiene carga pesada (D-15). Se mide la máquina y no el proceso, porque hay cargas que
   corren en un contenedor o las hace un servicio: tiempo, memoria libre mínima, intercambio, disco, `/tmp`,
   temperatura, uso de la GPU y lo que las tareas esperan por CPU, disco y memoria según el kernel. De ahí sale el freno.
6. **Vigilancia.** Repite el diagnóstico cada cierto tiempo, guarda el historial, avisa y cierra procesos parados.
7. **Juegos.** Todo lo de jugar en la Deck: biblioteca y en qué disco va cada juego, cachés de shaders, versiones de
   Proton, perfil por juego y copia de las partidas (D-10).
8. **Equipo.** El hardware que la persona usa o tiene, su estado y sus mejoras: disco, microSD, batería, refrigeración,
   base, mandos, BIOS. Da guías con compatibilidad, fecha y fuente (D-8).
9. **Plataforma.** Los adaptadores: `steamos` y `linux` en el MVP. Cada uno declara sus capacidades, y los demás
   contextos hablan con él, no con `/sys` ni con `steamosctl`. Otra máquina es otro adaptador.

**Piezas del producto:** el motor es la orden `gvsh`, en Python ≥ 3.10 y solo con la biblioteca estándar, porque corre en
el SteamOS de solo lectura. El rango que prueba el CI es `ciPython` de `.claude/gw.json`; la 3.10 dejó de tener soporte
el 2026-10-01 ([versiones de Python](https://devguide.python.org/versions/), 2026-12-29). El **frente propio** será una
aplicación en Freya, entregada como AppImage. No decide nada: llama a `gvsh` y pinta su JSON, igual que harán GVTerm y
galivelop-ade (D-9).

## 4. Mapa con los demás repos

La regla: **si un repo ya es dueño de algo, `gvsh` lo lee o se lo pide; no lo rehace.** Lee por sus órdenes con `--json`, no por
sus archivos; si la herramienta no está o no contesta con el contrato conocido, el informe lo dice.

| Repo | De qué es dueño | Qué hace `gvsh` |
|---|---|---|
| `galivelop-runtime` (`gvrun`) | Turnos de GPU y CPU, cola, espera de memoria, descarga de modelos de Ollama | Lee `gvrun status --json` y coge turno para lo pesado. Nunca crea otro bloqueo |
| `galivelop-models` (`gmod`) | Descripción del hardware, qué modelo cabe, inventario de modelos y repetidos | Consume `gmod detect` y `gmod inventory`. Con archivos de modelos repetidos da un hallazgo; no los borra |
| `galivelop-marketplace` (`gvmarket`) | Instalar, actualizar y quitar productos Galivelop | Lo usa. `gvsh` instala lo que va debajo: compiladores, motores, contenedores |
| `galivelop-terminal` (GVTerm) | Panel en vivo y limpieza diaria (`limpiar.py`) | Le da datos en JSON para el panel. La limpieza pasa a `gvsh` cuando la suya funcione; hasta entonces sigue la de GVTerm (D-4) |
| `galivelop-watch` (`gvwatch`) | Análisis de los registros del agente de código | No lo toca |
| `galivelop-developer` | Vigilante de temperatura y memoria de sus propias tareas, y el servicio de Ollama | No lo sustituye; no arranca otro Ollama |
| `galivelop-ade` | Vista de servicios, bloqueos y sesiones (prevista) | Le ofrece informe, planes y avisos en JSON, para que los pinte y lance las mismas órdenes |
| Generadores (imagen, voz, música, vídeo, animación) | Sus modelos, proyectos y entregas | Mide sus zonas y avisa; borrar lo decide cada uno |
| `galivelop-artifacts` (`gart`) | Formato y validador de los esquemas | Publica los suyos como `gvsh.*` |
| `galivelop-shared-dealer` (`gvsd`) | Mensajes entre repos | Por ahí se habla con todos: pedir cambios, avisar y pedir que alguien pare una tarea (D-5, D-7) |

## 5. Capas de la máquina

Cada cambio dice en qué capa vive. Se elige la primera que sirva.

| Capa | Dónde | ¿Sobrevive a una actualización? | Uso |
|---|---|---|---|
| `home` | `~/.local`, `systemd --user` | Sí | La preferida: binarios con versión fijada y sha256 |
| `flatpak` | Flatpak | Sí | Aplicaciones de escritorio y SDK |
| `box` | Contenedor de distrobox o podman | Sí | Compiladores y bibliotecas que SteamOS no trae |
| `etc-kept` | `/etc`, dentro de lo que SteamOS conserva | Sí, si está en su lista | Pide root: al cuaderno |
| `rootfs` | `/usr`, con `pacman` | **No** | Prohibida |
| `firmware` | BIOS | Sí | Solo `guided`: lo hace la persona |

Un binario hecho en un contenedor puede no arrancar en SteamOS si su glibc es más nueva: toda herramienta se comprueba
en la capa donde se va a usar. En un Linux que no sea SteamOS, el adaptador dice qué capas tiene y cuáles
sobreviven.

## 6. Modelo

- **Raíces de agregado:** `Report` (inmutable), `Plan` (con sus `Action`), `Receipt` (inmutable), `Trial`.
- **Catálogos con versión, en este repo:** reglas, remedios, herramientas, zonas conocidas, necesidades y perfiles. Son
  datos: añadir una herramienta o una zona no toca código.
- **Flujo:** `Probe` → `Reading` → `Rule` → `Finding` → `Remedy` → `Plan` → permiso → `Action` → comprobación →
  `Receipt`.
- **Estado local:** `~/.local/state/gvsh/` (historial, medidas, recibos, ensayos, equipo declarado y
  cuaderno de root). Nada de la máquina va al repo.

**Órdenes previstas:**

| Orden | Qué hace |
|---|---|
| `gvsh check [<repo>] [--json]` | Diagnostica la máquina, o lo que frena a un repo. Ordena por lo que más ayuda a los repos |
| `gvsh space [--json]` | Quién ocupa qué, por dueño y clase |
| `gvsh plan [<hallazgo>]` | Enseña lo que haría |
| `gvsh apply <plan>` | Lo hace, con el permiso que pida cada acción, y deja recibo |
| `gvsh undo <recibo>` | Lo deshace |
| `gvsh needs [<repo>]` | Qué le falta a la máquina para ese repo |
| `gvsh measure [<repo>]` | Lanza la carga de un repo con turno de `gvrun`, la mide y dice su freno. Sin repo, enseña lo ya medido y no lanza nada |
| `gvsh ready [<repo>]` | ¿Se puede lanzar ahora algo pesado? Sitio, memoria, `/tmp`, temperatura |
| `gvsh root` | Lo que hay en el cuaderno de root, y si lo marcado como lanzado surtió efecto |
| `gvsh profile <nombre>` | Aplica un perfil |
| `gvsh games` | Juegos: sitio, disco, Proton y partidas sin copia |
| `gvsh gear` | Equipo: estado y mejoras posibles |

**Artefactos:** `gvsh.report/0`, `gvsh.space/0`, `gvsh.plan/0`, `gvsh.receipt/0`, `gvsh.need/0`, `gvsh.measure/0`.
Provisionales hasta que un repo los consuma.
`gvsh.measure/0` es la salida de `gvsh measure --json`: de cada repo, sus medidas con su freno y cuál es la de partida, o por
qué no tiene carga pesada. Con `<repo>` trae solo la recién hecha, o por qué no se midió. Lleva los valores que dio la
persona, que pueden ser rutas: es para la propia máquina.
`gvsh.need/0` es la salida de `gvsh needs --json`. Una necesidad puede admitir alternativas a la herramienta: una
carpeta que la sustituye o un contenedor donde puede estar, que no se mira por dentro. Con una versión pedida vale
cualquiera de las instaladas, en PATH o en los sitios del catálogo. De un sitio, `there` dice los bytes que hay.

## 7. Permisos

**`auto`: beneficio seguro (D-2).** `gvsh` lo hace solo y lo cuenta después. Tienen que cumplirse los cinco puntos, y
comprobarse en ese momento:

1. no se pierde nada que no se rehaga solo;
2. el dueño se conoce y no lo está usando;
3. no empeora otra cosa: ni rendimiento, ni batería, ni el trabajo de otro repo;
4. no pide root ni toca datos personales;
5. se puede comprobar después que ha ido bien.

El catálogo dice qué remedios pueden ser `auto`, y esa lista la aprueba la persona al fusionar la versión que los trae.
**Con cualquier duda, es `ask`.**

**`root`: el cuaderno (D-3).** Cada entrada lleva qué hace, por qué, la orden exacta, cómo se deshace y una casilla. La
persona la lanza cuando quiere y la marca; después `gvsh` comprueba si surtió efecto. Lo urgente, además, se pide en el
momento. Hasta que exista `gvsh`, el cuaderno es [`docs/sudo.md`](sudo.md).

**Medir una carga (D-13).** `gvsh measure <repo>` ejecuta la orden del propio repo, que deja allí lo suyo (su `target`, una
imagen de prueba). Siempre es `ask`: enseña la orden, la carpeta y el turno, y pide un sí cada vez. Usa la variante corta
si la hay.

- **Uso:** `gvsh measure <repo> [--value NOMBRE=VALOR]… [--folder CARPETA] [--limit MINUTOS] [--json]`. `--value` da lo que
  pide el catálogo (`values`); sin `--limit`, 60 minutos. Estas opciones sin repo son un error de uso.
- **Carpeta:** la de `--folder`; si no, el clon donde se está; si no, los clones que hay a su lado. Su `origin` tiene que ser el
  del repo. Con varios que valen no se elige: se dicen y se pide `--folder`. Si no se sabe de quién es la carpeta donde se está,
  o la dada, tampoco se busca otra: se dice y no se mide.
- **Permiso:** antes de lanzar enseña las órdenes (también las de `before`), la carpeta con su `origin` sin credenciales, lo
  que no se pudo mirar a su lado, el turno, el tiempo máximo, lo que cambia fuera de lo normal y los avisos. Lee la respuesta
  de la entrada estándar; sin respuesta, es que no. No hay opción para saltárselo. Con `--json`, lo que enseña y la pregunta
  van por la salida de errores.
- **Resultado:** toda medida se guarda, también la que falla o se corta por tiempo, que no vale como partida. Dice el freno, lo
  que no se pudo leer o juzgar, dónde quedó la salida y, si la carga falló, si un disco o `/tmp` ya estaban llenos antes.
- **Código de salida:** 0, medida y acabó bien, o el repo no tiene carga pesada; 1, no se midió, la carga falló o no se pudo
  guardar; 2, error de uso; 130, interrumpida.

**Procesos (D-7).** Uno está **parado** si no tiene turno en `gvrun`, no ha gastado CPU, GPU ni disco durante un rato, no
atiende a nadie y el catálogo lo marca como cerrable. Entonces `gvsh` puede cerrarlo, pidiéndole que termine y sin
forzarlo. Si está **trabajando**, nunca lo cierra: pide por `gvsd` al repo dueño que pare. Un mensaje de `gvsd` no es
inmediato, así que en un caso crítico avisa a la vez a la persona en la pantalla.

## 8. Invariantes (cada una con su test)

1. **Diagnosticar no cambia nada:** ni archivos fuera de su estado local, ni ajustes, ni red. Preguntar a un servicio de
   la propia máquina (`gvrun status` lo hace con Ollama) no es usar la red. Excepción (D-16): podman, al decir cuánto
   guarda, reescribe una marca y unos cierres suyos; solo se le pregunta si ya está en uso. `gvsh measure <repo>` no es
   diagnosticar.
2. **Nada cambia sin permiso:** o es un beneficio seguro con sus cinco puntos comprobados, o la persona dijo que sí a ese
   plan.
3. **Solo se borra sin preguntar lo `regenerable`**, con dueño conocido. Lo que no se reconoce se cuenta como desconocido
   y no se toca.
4. **`output` y `personal` nunca se borran** desde `gvsh`, tampoco las partidas guardadas. Moverlos o copiarlos es `ask`.
5. **Antes de borrar o cerrar se vuelve a mirar:** si algo cambió desde el plan, está en uso o es un enlace simbólico, la
   acción se cancela.
6. **Toda acción deja recibo**, también las `auto`, y se puede deshacer, o dice antes que no se puede.
7. **`gvsh` no ejecuta `sudo` ni guarda contraseñas.** Solo la persona marca una entrada del cuaderno como lanzada.
8. **Nada se instala en `rootfs`.**
9. **Toda descarga lleva versión fijada, origen y sha256.** Si no coincide, no se instala.
10. **Una lectura que falla no es un «bien»:** el informe dice qué no se pudo mirar. Una capacidad que la máquina no tiene
    sale como «no aplica».
11. **No se toca una máquina ocupada:** con un turno de `gvrun` cogido, no se cambian ajustes ni se hace trabajo pesado,
    tampoco medir una carga.
12. **Un proceso que trabaja no se cierra nunca.**
13. **Un ajuste no se queda sin ensayo** con la carga de un repo, o con un juego si es del perfil de juego. Si esa carga
    mejora pero otra empeora, no se queda para todas: va a un perfil. Nunca sale del rango que da el sistema.
14. **Ningún otro repo se modifica desde `gvsh`:** se le pide por `gvsd`. Excepción (D-13): lo que escribe la orden de un
    repo al medir su carga, con el sí de la persona.
15. **Fuera de Plataforma no se nombra SteamOS:** los demás contextos pasan sus tests con los dos adaptadores.
16. **El orden de los hallazgos sigue la prioridad del [§1](#1-propósito):** uno que bloquea a un repo sale antes que
    cualquier mejora general de su misma gravedad.

**Escenarios que lo ponen a prueba:**

- *Disco al 95 % a mitad de un render.* El hallazgo es crítico, pero con el turno de GPU cogido solo se propone recuperar
  lo regenerable que no esté en uso; los modelos ni se mencionan como borrables.
- *SteamOS se actualiza de noche.* El siguiente diagnóstico ve otra versión del sistema, compara necesidades y propone
  un único plan para reponer lo que falte.
- *Una carpeta `target` de 40 GB mientras cargo compila.* Está en uso: no se toca, y el informe dice cuánto se
  recuperaría después.
- *La microSD no está puesta.* Sus zonas salen como «no se pudo mirar», no como vacías.
- *Ollama lleva una hora cargado sin que nadie le pregunte y falta memoria.* Está parado: se pide que lo suelte. Si un
  generador lo está usando, se avisa a ese repo.
- *Un juego ocupa 40 GB y no se abre desde hace un año.* Se puede volver a bajar, pero cuesta tiempo y red: es `ask`, y
  antes se mira si sus partidas tienen copia.
- *Dos repos piden versiones distintas de Node.* Son dos necesidades; se instalan las dos en `home`, sin elegir una global.

## 9. Versiones

El reparto en tareas está en el [roadmap](roadmap.md); aquí, el orden y qué cierra cada una.

| Versión | Qué | Se cierra cuando |
|---|---|---|
| `0.0` Diseño | DDD, roadmap y forma de trabajo | La persona da por bueno el DDD |
| `0.1` Ver | `check`, `space`, `needs`, `measure` y `ready`: cómo está la máquina y qué frena a cada repo, con los adaptadores `steamos` y `linux` | Cada repo con carga pesada la tiene medida y con su freno, y de los demás se dice por qué no; nada cambia al mirar |
| `0.2` Liberar | `plan`, `apply`, `undo`, permisos y cuaderno de root; recuperar disco, `/tmp` y memoria de procesos parados | Los intentos de saltarse las invariantes 2 a 7 fallan; GVTerm puede retirar su limpieza |
| `0.3` Optimizar | Ensayos y perfiles por tipo de carga: IA, compilación, render | Cada ajuste que se queda mejora la carga de un repo, con su medida |
| `0.4` Preparar | Instalar lo que piden los repos y reponerlo tras actualizar SteamOS | Un repo se prepara desde cero; probado con una actualización real |
| `0.5` Vigilar | Temporizador, historial y avisos | Avisa antes de que un repo se quede sin sitio o memoria |
| `0.6` Juegos | `games`: discos, shaders, Proton, perfiles y partidas | Un juego cambia de disco sin perder nada |
| `0.7` Equipo | `gear`: estado del hardware y guías de mejora | Cada guía casa con algo que la persona usa o tiene |
| `0.8` Frente | Aplicación en Freya y AppImage; datos para galivelop-ade y GVTerm | Todo lo de la terminal se puede hacer desde la ventana |
| `1.0` MVP | Deck y Linux, con los esquemas en `/1` y alta en el marketplace | Un mes de uso en la Deck sin perder un dato, y probado en otro Linux |
| `2.0` Cualquier máquina | Más adaptadores | Después del MVP |

El orden sigue la prioridad de D-12: primero saber qué frena a cada repo, luego liberar lo que ocupa sitio y memoria,
después optimizar sus cargas e instalar lo que les falta. Juegos y equipo van detrás. El JSON existe desde `0.1`, así que
los repos, galivelop-ade y GVTerm no esperan al frente propio.

**Fuera hasta después del MVP:** Windows y macOS, y administrar otras máquinas a distancia. **Fuera siempre:** medir la
calidad de modelos, que es del evaluador, y cambiar la BIOS, el voltaje o las frecuencias fuera de rango sin la persona:
de eso solo hay guías.

## Decisiones

Respuestas de la persona del 2026-12-28 ([`docs/questions.md`](questions.md)).

- **D-1 (Q-1):** el MVP es la Steam Deck y Linux; en el futuro, cualquier máquina.
- **D-2 (Q-2):** lo que beneficia a la máquina con certeza absoluta se hace solo; lo demás depende del permiso de la persona.
- **D-3 (Q-3):** lo que pide `sudo` se pide o se apunta en un Markdown, que la persona lanza y marca.
- **D-4 (Q-4):** la limpieza general será de `gvsh`; la de GVTerm sigue hasta que funcione.
- **D-5 (Q-5):** las necesidades de los repos se declaran aquí; con ellos se habla por `gvsd`.
- **D-6 (Q-6):** se instala en `home`, luego Flatpak y luego contenedor; nunca con `pacman` en la raíz.
- **D-7 (Q-7):** se cierran procesos solo si están parados; a los que trabajan se les pide por `gvsd` que paren.
- **D-8 (Q-8):** el hardware llega hasta donde se pueda, para lo que la persona usa o tiene.
- **D-9 (Q-9):** terminal y JSON, pensados también para galivelop-ade, y un frente propio que acaba en AppImage con Freya.
- **D-10 (Q-10):** los juegos entran enteros: también partidas y Proton.
- **D-11 (persona, 2026-12-28):** el trabajo se reparte en versiones, con el flujo rama de trabajo → PR → rama de versión
  → PR → `main`.
- **D-12 (persona, 2026-12-28):** lo prioritario es optimizar la máquina para que sea lo más útil posible a los repos
  Galivelop. Ordena los hallazgos, las versiones y qué se programa antes.

Respuestas de la persona del 2026-12-29.

- **D-13 (Q-12, Q-13):** la medida de una carga la hace `gvsh measure`, que lanza la orden del propio repo con turno de
  `gvrun` y con confirmación cada vez. No se leen las medidas que guardan los repos.
- **D-14 (Q-14):** las primeras medidas en la Deck las lanza la sesión, una a una y con la máquina libre, con la lista
  aprobada antes por la persona.
- **D-15 (Q-15):** un repo sin tarea pesada sale en el catálogo como «sin carga pesada», con su motivo, y cuenta como
  cerrado para la `0.1`.
- **D-16 (Q-11):** preguntar a podman cuánto guarda es una excepción aceptada a la invariante 1.
