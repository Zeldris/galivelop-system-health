# DDD: galivelop-system-health

> **Estado:** borrador 1 (2026-12-28), sin revisar con la persona. Las preguntas abiertas están en el
> [§9](#9-preguntas-abiertas); lo que dependa de una lleva su número. Las medidas citadas salen de
> [la foto del 2026-12-28](records/estado-maquina-2026-12-28.md).

Repositorio: `galivelop-system-health`. Orden y paquete: `gvsh`. Espacio de artefactos: `gvsh`.

## 1. Propósito

Que la máquina de trabajo esté **sana, con sitio, bien ajustada y con todo lo que los repos necesitan**, y que cada
cambio se entienda, se confirme y se pueda deshacer. Hoy la máquina es una Steam Deck con SteamOS que hace a la vez de
consola, puesto de desarrollo y servidor de IA local.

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

- una orden dice en menos de un minuto cómo está la máquina, qué le pasa y qué se puede hacer;
- ningún repo vuelve a fallar por disco o `/tmp` llenos sin un aviso antes;
- tras una actualización de SteamOS, una orden dice qué falta y otra lo repone;
- cada mejora de rendimiento se queda solo si una medida de antes y después la respalda.

## 2. Lenguaje del dominio

| Término | Código | Significado |
|---|---|---|
| Sonda | `Probe` | Lee una cosa de la máquina, sin cambiar nada |
| Lectura | `Reading` | Lo que devuelve una sonda: valor, unidad, hora y origen; o que no se pudo leer, y por qué |
| Regla | `Rule` | Compara lecturas con un umbral y decide si hay hallazgo |
| Hallazgo | `Finding` | Algo que conviene saber o arreglar: gravedad (`info`, `warning`, `critical`), lecturas que lo prueban y remedios |
| Informe | `Report` | Los hallazgos y lecturas de un momento |
| Remedio | `Remedy` | Una forma conocida de arreglar o mejorar algo: qué hace, riesgo, capa, cómo se comprueba y cómo se deshace |
| Riesgo | `Risk` | `safe` (solo toca lo regenerable), `confirm` (pide confirmación) o `guided` (lo hace la persona con instrucciones) |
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
| Ensayo | `Trial` | Un ajuste aplicado por un tiempo, con medidas de antes y después; acaba en «se queda» o «se deshace» |

**Términos que se evitan.** «Optimizar» no es una acción: es un ajuste con su ensayo. «Parche» se separa en remedio
(cambia la máquina) y herramienta (instala algo). «Limpiar» siempre dice qué zona y de qué clase.

## 3. Contextos acotados

1. **Diagnóstico (núcleo).** Sondas, reglas, hallazgos e informe. Solo lee, no usa la red y no pide root.
2. **Cuidado (núcleo).** Remedios, planes, acciones y recibos. Es la única puerta por la que se cambia algo: los
   contextos 3, 4 y 5 proponen acciones y este las ejecuta.
3. **Espacio.** Zonas, dueños y clases: disco interno, microSD, `/tmp`, contenedores y Flatpak. Dice quién ocupa qué,
   cuánto se puede recuperar y qué conviene mover.
4. **Aprovisionamiento.** Herramientas y necesidades. Compara lo que los repos piden con lo que hay, instala lo que
   falta y lo repone tras una actualización de SteamOS.
5. **Ajustes.** Perfiles y ensayos: potencia, GPU, CPU, intercambio, servicios de fondo, suspensión.
6. **Vigilancia.** Repite el diagnóstico cada cierto tiempo, guarda el historial y avisa. No cierra procesos (Q-7).
7. **Plataforma.** El adaptador que sabe de SteamOS y de la Deck. Los demás contextos hablan con él, no con `/sys` ni
   con `steamosctl`. Otra máquina sería otro adaptador (Q-1).

El **hardware** (disco mayor, microSD, refrigeración, batería, base) no es un contexto: son remedios `guided` que salen
de un hallazgo. Por ejemplo, un disco lleno sin nada más que recuperar lleva a «disco mayor», con la compatibilidad, la
fecha y la fuente (Q-8).

## 4. Mapa con los demás repos

La regla: **si un repo ya es dueño de algo, `gvsh` lo lee o se lo pide; no lo rehace.**

| Repo | De qué es dueño | Qué hace `gvsh` |
|---|---|---|
| `galivelop-runtime` (`gvrun`) | Turnos de GPU y CPU, cola, espera de memoria, descarga de modelos de Ollama | Lee `gvrun status --json` y coge turno para lo pesado. Nunca crea otro bloqueo |
| `galivelop-models` (`gmod`) | Descripción del hardware, qué modelo cabe, inventario de modelos y repetidos | Consume `gmod detect` y `gmod inventory` |
| `galivelop-marketplace` (`gvmarket`) | Instalar, actualizar y quitar productos Galivelop | Lo usa. `gvsh` instala lo que va debajo: compiladores, motores, contenedores |
| `galivelop-terminal` (GVTerm) | Panel en vivo y limpieza diaria (`limpiar.py`) | Le da datos en JSON para el panel; la limpieza, a decidir (Q-4) |
| `galivelop-watch` (`gvwatch`) | Análisis de los registros del agente de código | No lo toca |
| `galivelop-developer` | Vigilante de temperatura y memoria de sus propias tareas, y el servicio de Ollama | No lo sustituye; no arranca otro Ollama |
| `galivelop-ade` | Vista de servicios, bloqueos y sesiones (prevista) | Le ofrece el informe en JSON |
| Generadores (imagen, voz, música, vídeo, animación) | Sus modelos, proyectos y entregas | Mide sus zonas y avisa; borrar lo decide cada uno |
| `galivelop-artifacts` (`gart`) | Formato y validador de los esquemas | Publica los suyos como `gvsh.*` |
| `galivelop-shared-dealer` (`gvsd`) | Mensajes entre repos | Por ahí pide cambios y avisa |

## 5. Capas de la máquina

Cada cambio dice en qué capa vive. Se elige la primera que sirva.

| Capa | Dónde | ¿Sobrevive a una actualización? | Uso |
|---|---|---|---|
| `home` | `~/.local`, `systemd --user` | Sí | La preferida: binarios con versión fijada y sha256 |
| `flatpak` | Flatpak | Sí | Aplicaciones de escritorio y SDK |
| `box` | Contenedor de distrobox o podman | Sí | Compiladores y bibliotecas que SteamOS no trae |
| `etc-kept` | `/etc`, dentro de lo que SteamOS conserva | Sí, si está en su lista | Pide root: `guided` |
| `rootfs` | `/usr`, con `pacman` | **No** | Prohibida |
| `firmware` | BIOS | Sí | Fuera de la v1 (Q-8) |

Un binario hecho en un contenedor puede no arrancar en SteamOS si su glibc es más nueva: toda herramienta se comprueba
en la capa donde se va a usar.

## 6. Modelo

- **Raíces de agregado:** `Report` (inmutable), `Plan` (con sus `Action`), `Receipt` (inmutable), `Trial`.
- **Catálogos con versión, en este repo:** reglas, remedios, herramientas, zonas conocidas, necesidades y perfiles. Son
  datos: añadir una herramienta o una zona no toca código.
- **Flujo:** `Probe` → `Reading` → `Rule` → `Finding` → `Remedy` → `Plan` → confirmación → `Action` → comprobación →
  `Receipt`.
- **Estado local:** `~/.local/state/gvsh/` (historial, recibos, ensayos). Nada de la máquina va al repo.

**Órdenes previstas:**

| Orden | Qué hace |
|---|---|
| `gvsh check [--json]` | Diagnostica |
| `gvsh space [--json]` | Quién ocupa qué, por dueño y clase |
| `gvsh plan [<hallazgo>]` | Enseña lo que haría |
| `gvsh apply <plan>` | Lo hace, tras confirmar, y deja recibo |
| `gvsh undo <recibo>` | Lo deshace |
| `gvsh needs [<repo>]` | Qué le falta a la máquina para ese repo |
| `gvsh ready [<repo>]` | ¿Se puede lanzar ahora algo pesado? Sitio, memoria, `/tmp`, temperatura |
| `gvsh profile <nombre>` | Aplica un perfil |

**Artefactos:** `gvsh.report/0`, `gvsh.plan/0`, `gvsh.receipt/0`, `gvsh.need/0`. Provisionales hasta que un repo los
consuma.

## 7. Invariantes (cada una con su test)

1. **Diagnosticar no cambia nada:** ni archivos fuera de su estado local, ni ajustes, ni red.
2. **Nada cambia sin un plan que se haya enseñado.** Solo lo `safe` puede ir sin confirmación, y solo si la persona lo
   activó (Q-2).
3. **Solo se borra lo `regenerable`**, con dueño conocido. Lo que no se reconoce se cuenta como desconocido y no se toca.
4. **`output` y `personal` nunca se borran ni se mueven** desde `gvsh`: se avisa al dueño.
5. **Antes de borrar se vuelve a mirar:** si la zona cambió desde el plan, está en uso o es un enlace simbólico, la
   acción se cancela.
6. **Toda acción deja recibo** y se puede deshacer, o dice antes de confirmar que no se puede.
7. **`gvsh` no ejecuta `sudo` ni guarda contraseñas** (Q-3).
8. **Nada se instala en `rootfs`.**
9. **Toda descarga lleva versión fijada, origen y sha256.** Si no coincide, no se instala.
10. **Una lectura que falla no es un «bien»:** el informe dice qué no se pudo mirar.
11. **No se toca una máquina ocupada:** con un turno de `gvrun` cogido, no se cambian ajustes ni se hace trabajo pesado.
12. **Un ajuste no se queda sin ensayo**, y nunca sale del rango que da el sistema.
13. **Ningún otro repo se modifica desde `gvsh`.**

**Escenarios que lo ponen a prueba:**

- *Disco al 95 % a mitad de un render.* El hallazgo es crítico, pero con el turno de GPU cogido solo se propone recuperar
  lo regenerable que no esté en uso; los modelos ni se mencionan como borrables.
- *SteamOS se actualiza de noche.* El siguiente diagnóstico ve otra versión del sistema, compara necesidades y propone
  un único plan para reponer lo que falte.
- *Una carpeta `target` de 40 GB mientras cargo compila.* Está en uso: no se toca, y el informe dice cuánto se
  recuperaría después.
- *La microSD no está puesta.* Sus zonas salen como «no se pudo mirar», no como vacías.
- *Dos repos piden versiones distintas de Node.* Son dos necesidades; se instalan las dos en `home`, sin elegir una global.

## 8. Escalera de hitos

| Hito | Qué | Lo decide |
|---|---|---|
| H1 | Esqueleto y `gvsh check`: disco, `/tmp`, memoria, intercambio, temperatura, batería, servicios fallidos, versión de SteamOS | Tests con `/proc` y `/sys` simulados; prueba en la Deck; invariantes 1 y 10 |
| H2 | `gvsh space`: zonas, dueños y clases | Casi todo `/home` tiene dueño; lo desconocido se ve |
| H3 | `plan`, `apply`, `undo` y recibos, con limpieza de lo `regenerable` | Invariantes 2 a 6, con intentos de saltárselas |
| H4 | `gvsh ready`: comprobación antes de una tarea pesada | Un repo la usa antes de lanzar |
| H5 | `gvsh needs` e instalación en `home`, `flatpak` y `box` | Un repo se prepara desde cero; invariantes 8 y 9 |
| H6 | Reponer tras una actualización de SteamOS | Prueba con una actualización real |
| H7 | Vigilancia: temporizador, historial y avisos | Avisa antes de que se llene el disco en una simulación |
| H8 | Perfiles y ensayos: potencia, GPU, intercambio | Cada ajuste que se queda tiene su medida |
| H9 | Datos para el panel de GVTerm y guías de hardware | Petición aceptada por `gvsd` |

El orden es a propósito: primero ver, luego limpiar con seguridad, después instalar, y ajustar al final, cuando ya hay
historial con el que comparar.

**Fuera de la v1:** overclock, undervolt y BIOS; cerrar procesos; copias de seguridad (`gvsh` avisa de lo que no tiene
copia, pero no las hace); Windows y macOS; administrar otras máquinas a distancia; medir la calidad de modelos, que es
del evaluador.

## 9. Preguntas abiertas

Con su recomendación en [`docs/questions.md`](questions.md), Q-1 a Q-10.
