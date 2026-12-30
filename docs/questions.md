# Questions

Questions for the user, one entry each; `python3 .claude/gw/scripts/questions.py` reads and rewrites this
file (format: header of scripts/questions.py). Answer by number: `questions.py answer "5. a, 6. ok"`.

## Q-1
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Para qué máquinas es gvsh?
- Recommendation: Solo la Steam Deck con SteamOS, con lo específico aislado en el contexto Plataforma para poder añadir otro Linux después
- Answer: Deck y Linux de momento (es el MVP); en el futuro, cualquier máquina
- Answered: 2026-12-28

## Q-2
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Qué puede hacer gvsh solo, sin preguntarte?
- Recommendation: Solo lo safe (regenerable, sin uso y con dueño conocido), y solo si activas el temporizador; todo lo demás pide confirmación
- Answer: Todo lo que beneficie a la máquina con certeza absoluta puede hacerlo solo; si no hay certeza, consulta a la persona y depende de su permiso
- Answered: 2026-12-28

## Q-3
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Cómo se hace lo que necesita root?
- Recommendation: gvsh nunca ejecuta sudo: deja un script corto y explicado, y lo lanzas tú
- Answer: Lo que pida sudo se le pide a la persona o se deja apuntado en un md, para que lo lance habitualmente y lo marque como lanzado
- Answered: 2026-12-28

## Q-4
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: GVTerm ya limpia el disco cada día (limpiar.py). ¿Quién se queda la limpieza?
- Recommendation: gvsh se queda la limpieza general y se le pide a GVTerm por gvsd que retire la suya cuando H3 funcione; hasta entonces sigue la de GVTerm
- Answer: ok
- Answered: 2026-12-28

## Q-5
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Dónde se declara lo que cada repo necesita de la máquina?
- Recommendation: Primero un catálogo central en este repo, que no obliga a tocar los demás; cuando el formato esté probado, un archivo en cada repo
- Answer: Aquí, en este repo; las comunicaciones con los demás, por gvsd
- Answered: 2026-12-28

## Q-6
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Con qué se instalan las herramientas?
- Recommendation: home, luego flatpak y luego contenedor; nunca pacman sobre la raíz, y sin Nix para no mantener otro gestor
- Answer: ok
- Answered: 2026-12-28

## Q-7
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Puede la vigilancia cerrar procesos cuando falta memoria o sube la temperatura?
- Recommendation: En la v1 solo avisa. Parar algo se estudia después, a través de gvrun
- Answer: Sí, siempre que no se estén ejecutando; si se están ejecutando, avisa por gvsd a quien tenga que parar sus tareas
- Answered: 2026-12-28

## Q-8
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Hasta dónde llega con las mejoras de hardware?
- Recommendation: Solo guías con compatibilidad, fecha y fuente, a partir de un hallazgo; sin BIOS, overclock ni undervolt
- Answer: Hasta donde se pueda, siempre que sea algo que la persona usa o tiene
- Answered: 2026-12-28

## Q-9
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Qué interfaz tiene?
- Recommendation: Orden de terminal y JSON primero; el panel lo pinta GVTerm; ventana propia solo si se echa en falta
- Answer: ok, pensando también en galivelop-ade y en un frente propio, que acabará siendo un AppImage en Freya
- Answered: 2026-12-28

## Q-10
- Refs: SH-1
- Status: answered
- Asked: 2026-12-28
- Question: ¿Entra la parte de juegos de la Deck?
- Recommendation: Sí a medir lo que ocupan y al perfil gaming; no a tocar partidas, bibliotecas de Steam ni versiones de Proton
- Answer: Sí, todo
- Answered: 2026-12-28

## Q-11
- Refs: SH-8
- Status: answered
- Asked: 2026-12-29
- Question: `gvsh space` pregunta a podman cuánto guarda, y podman, al responder, reescribe una marca y unos cierres suyos (invariante 1: diagnosticar no cambia nada). Solo se le pregunta si ya está en uso. 1: aceptarlo en el diseño como excepción; 2: no preguntarle nunca, y que su almacén salga solo por su tamaño.
- Recommendation: 1: aceptarlo en el diseño como excepción
- Answer: ok
- Answered: 2026-12-29

## Q-12
- Refs: SH-42
- Status: answered
- Asked: 2026-12-29
- Question: ¿Cómo consigue gvsh la medida de partida de una carga? 1: una orden nueva, `gvsh measure <repo>`, que lanza la carga con turno de gvrun y mide la máquina mientras corre; 2: leer lo que ya guardan los repos, que solo tienen unos pocos, cada uno con su formato, y va contra la regla de no leer sus archivos (DDD §4).
- Recommendation: 1: orden nueva `gvsh measure <repo>`
- Answer: ok
- Answered: 2026-12-29

## Q-13
- Refs: SH-42
- Status: answered
- Asked: 2026-12-29
- Question: Medir una carga ejecuta la orden de otro repo, que escribe ahí lo suyo (la carpeta `target`, una imagen de prueba). La invariante 14 dice que gvsh no modifica otros repos. 1: permitirlo, solo con la orden del propio repo, en su variante corta si la hay, y pidiendo confirmación cada vez; 2: medir en una copia aparte del repo, que ocupa más disco y obliga a compilar desde cero.
- Recommendation: 1: permitirlo con confirmación cada vez
- Answer: ok
- Answered: 2026-12-29

## Q-14
- Refs: SH-42
- Status: answered
- Asked: 2026-12-29
- Question: ¿Quién lanza las primeras medidas en la Deck, cuando la orden esté hecha? 1: la sesión, una a una y con la máquina libre, después de enseñarte la lista y que la apruebes; 2: tú, con las órdenes que te deje preparadas.
- Recommendation: 1: la sesión, con la lista aprobada antes
- Answer: ok
- Answered: 2026-12-29

## Q-15
- Refs: SH-42
- Status: answered
- Asked: 2026-12-29
- Question: La 0.1 se cierra cuando «cada repo tiene su carga medida», pero 8 de los 20 no tienen hoy ninguna tarea pesada (solo tests, o aún sin hacer). 1: el catálogo dice «sin carga pesada», con su motivo, y cuentan como cerrados; 2: medir también sus tests.
- Recommendation: 1: «sin carga pesada» cuenta como cerrado
- Answer: ok
- Answered: 2026-12-29

## Q-16
- Refs: SH-14
- Status: answered
- Asked: 2026-12-30
- Question: Petición P-n4kfc5 de galivelop-brain: que gvsh limpie los temporales de /tmp y /var/tmp de toda la máquina (scratchpads de Claude, restos de tempfile y gw-*) con 2 días sin cambios y sin procesos que los usen, avisando y sin borrar si hay trabajo de git dentro. a) aceptar para 0.2; b) aceptar y adelantar SH-14 a justo después de SH-42; c) rechazar
- Recommendation: a. Aceptarla para 0.2, dentro de SH-14, y decir en el hilo que va para largo, para que el arreglo provisional de GVTerm siga adelante
- Answer: a
- Answered: 2026-12-30

## Q-17
- Refs: SH-42
- Status: answered
- Asked: 2026-12-30
- Question: Lista de las primeras medidas en la Deck (D-14), una a una y con la máquina libre, parando si quedan menos de 15 GB de disco: 1 Galivelop-workflow (su check), 2 galivelop-shared-dealer, 3 galivelop-terminal, 4 galivelop-marketplace, 5 galivelop-ade (compilar desde cero), 6 galivelop-voice-generator, 7 galivelop-music-generator (pisa la copia de trabajo de la muestra), 8 galivelop-anime-generator, 9 galivelop-video-generator con la pieza 2026-12-25/01-muestra-esquemas (cambia dos archivos versionados), 10 galivelop-image-generator con examples/order.json (vacía la cola entera; falta el proyecto). ¿Se aprueba?
- Recommendation: sí a las 1 a 9; la 10, solo con la cola de imagen vacía y el proyecto que diga la persona; galivelop-worlds y galivelop-developer, cuando haya Ollama en marcha
- Answer: sí a las medidas 1 a 9, una a una y con la máquina libre; la 10 queda fuera hasta que la persona diga el proyecto de imagen
- Answered: 2026-12-30
