<!-- galivelop-workflow v0.11.0 -->
# Glosario

Vocabulario de galivelop-system-health. Primero van los términos del flujo; el proyecto añade debajo los de su dominio y los
mantiene al día (skill `domain-modeling`). El flujo nunca sobrescribe este archivo una vez creado.

## Términos del flujo

- **Bitácora**: `docs/handoff.md`, el estado del trabajo para la siguiente sesión: rama, tarea en curso, siguiente paso,
  check.
- **Relevo**: una sesión que se acaba y otra que sigue desde la bitácora, sin preguntar por dónde iba.
- **Punto estable**: un estado con el check en verde, con commit y subido.
- **Check**: las órdenes del proyecto que tienen que pasar en cada commit que se sube: `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`, `PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .`.
- **Commit `WIP:`**: un commit subido con algo a medias o en rojo; la bitácora dice qué falla y por qué.
- **Rama protegida**: `main`, lo publicado; solo recibe trabajo revisado, con confirmación
  de la persona.
- **Marca de revisión**: `docs/records/reviewed.txt`, el archivo versionado con el sha del último commit revisado; los ganchos
  aceptan código hasta él.
- **Contenido frente a código**: el contenido (lo que casa con `content` de `.claude/gw.json`) no necesita revisión
  de código; todo lo demás es código.
- **Encargo a un subagente**: lo que recibe un subagente: objetivo, rutas, restricciones, el check que debe pasar y
  qué tiene que devolver.
- **Retro**: la retrospectiva de la sesión antes de ir a la rama protegida; sus propuestas se presentan a la persona y
  lo que confirme se aplica en la rama.
- **Propuesta (`.gw-new`)**: un archivo del flujo que la actualización no pudo aplicar sin perder cambios locales;
  se fusiona a mano y luego se borra.

## Términos del proyecto

Salen del [DDD §2](docs/ddd.md#2-lenguaje-del-dominio); si uno cambia, cambia en los dos sitios.

- **Sonda** (`Probe`): Lee una cosa de la máquina, sin cambiar nada.
- **Lectura** (`Reading`): Lo que devuelve una sonda: valor, unidad, hora y origen; o que no se pudo leer, y por qué.
- **Regla** (`Rule`): Compara lecturas con un umbral y decide si hay hallazgo.
- **Hallazgo** (`Finding`): Algo que conviene saber o arreglar: gravedad (`info`, `warning`, `critical`), lecturas que lo prueban, repos a los que afecta y remedios.
- **Informe** (`Report`): Los hallazgos y lecturas de un momento.
- **Remedio** (`Remedy`): Una forma conocida de arreglar o mejorar algo: qué hace, permiso, capa, cómo se comprueba y cómo se deshace.
- **Permiso** (`Permission`): Quién decide que un remedio se aplique: `auto` (beneficio seguro, va solo), `ask` (pide permiso), `root` (va al cuaderno de root) o `guided` (lo hace la persona a mano, con una guía).
- **Beneficio seguro** (`CertainBenefit`): Lo que cumple los cinco puntos del [§7](docs/ddd.md#7-permisos). Si uno falla o no se puede comprobar, no es seguro.
- **Cuaderno de root** (`RootLog`): El archivo Markdown con las órdenes que piden `sudo`: la persona las lanza y las marca como lanzadas.
- **Capa** (`Layer`): Dónde vive un cambio, y por tanto si sobrevive a una actualización ([§5](docs/ddd.md#5-capas-de-la-máquina)).
- **Plan** (`Plan`): Las acciones concretas que se harían ahora, con lo que ganan. No cambia nada.
- **Acción** (`Action`): Un remedio aplicado a un objetivo concreto.
- **Recibo** (`Receipt`): Lo que hizo una acción: estado anterior, resultado, comprobación y cómo deshacerla.
- **Zona** (`Area`): Una parte del disco con un dueño y una clase.
- **Clase** (`AreaClass`): `regenerable` (se rehace sola), `downloadable` (se puede volver a bajar), `output` (trabajo de un repo) o `personal`.
- **Dueño** (`Owner`): Quién decide sobre una zona: un repo, una app, el sistema o la persona.
- **Herramienta** (`Tool`): Algo instalable: versión fijada, origen, sha256, capa y cómo se comprueba.
- **Necesidad** (`Need`): Lo que un repo pide a la máquina: una herramienta, sitio libre, un servicio.
- **Ajuste** (`Setting`): Un valor del sistema que se puede cambiar: potencia, GPU, intercambio, servicio.
- **Perfil** (`Profile`): Un conjunto de ajustes con nombre para un uso: `balanced`, `ai-run`, `build`, `gaming`.
- **Capacidad** (`Capability`): Algo que una máquina ofrece o no, o no se sabe: batería, control de potencia, Steam, microSD. Sondas y remedios dicen cuáles necesitan.
- **Proceso parado** (`IdleProcess`): Un proceso abierto que no está trabajando, según el [§7](docs/ddd.md#7-permisos).
- **Carga** (`Workload`): Una tarea pesada típica de un repo (una imagen, una compilación, un render), con su medida de partida: tiempo, memoria, disco y temperatura.
- **Medida** (`Run`): Una ejecución medida de una carga. La de partida es la primera válida: acabó bien y nadie más tenía turno.
- **Freno** (`Bottleneck`): Lo que limita una carga: memoria, disco, `/tmp`, GPU, CPU, temperatura o una herramienta que falta.
- **Equipo** (`Equipment`): El hardware que la persona usa o tiene: lo que se detecta y lo que ella declara.
- **Ensayo** (`Trial`): Un ajuste aplicado por un tiempo, con medidas de antes y después; acaba en «se queda» o «se deshace».
