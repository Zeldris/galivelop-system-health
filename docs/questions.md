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
- Status: open
- Asked: 2026-12-29
- Question: `gvsh space` pregunta a podman cuánto guarda, y podman, al responder, reescribe una marca y unos cierres suyos (invariante 1: diagnosticar no cambia nada). Solo se le pregunta si ya está en uso. 1: aceptarlo en el diseño como excepción; 2: no preguntarle nunca, y que su almacén salga solo por su tamaño.
- Recommendation: 1: aceptarlo en el diseño como excepción
