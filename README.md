# Asistente de armario

Asistente conversacional que combina **visión** y **voz**: la cámara reconoce
la prenda que llevas puesta (tipo y color), le pides por voz algo que combine
("¿qué pantalón va con esto?", "algo más informal", "otra") y el sistema te
sugiere una prenda de tu armario catalogado explicando el motivo.

Todo se ejecuta en local: ninguna imagen ni audio sale del ordenador y los
fotogramas de la cámara no se guardan.

> **Estado actual:** el bucle de interacción completo funciona con la visión
> real (YOLO + CLIP) o simulada y con la voz real (Whisper) o simulada por
> teclado (ver [Estado de los módulos](#estado-de-los-módulos)).

## Requisitos

- Windows 10/11 (probado en Windows 11) o macOS (probado en Apple Silicon).
- Python 3.14 (en macOS también funciona con 3.13).
- Para la versión final: webcam, micrófono y [Ollama](https://ollama.com) instalado
  con el modelo `qwen2.5:3b`.

## Instalación

```powershell
git clone https://github.com/XeXe74/asistente_armario.git
cd asistente_armario
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Ejecución

```powershell
python main.py              # ventana con voz sintetizada
python main.py --sin-tts    # sin leer las respuestas en voz alta
python main.py --consola    # sin ventana, todo por la terminal
```

La ventana se abre maximizada con un tema oscuro. A la izquierda está la
cámara en espejo con una caja por cada prenda detectada (verde si la confianza
supera `umbral_confirmacion`, ámbar si no) y, debajo, una fila para la prenda
de arriba y otra para la de abajo con una muestra de su color y su barra de
confianza. A la derecha aparecen la foto de la prenda sugerida, con su estilo
y el motivo, y la conversación en burbujas, donde los avisos en pequeño dicen
qué ha visto la cámara y quién ha entendido cada frase. En la cabecera, un
indicador cambia de color según el asistente esté escuchando, oyendo o
transcribiendo. Abajo hay atajos con las frases típicas, que se mandan con un
clic, y la caja de texto. Con `voz.modo: whisper` basta con hablar.

En macOS con el Python de Homebrew, Tkinter va aparte:
`brew install python-tk@3.13`. En Windows viene incluido.

Con la voz simulada, escribe lo que dirías en voz alta. Ejemplo en la consola:

```
Asistente: Veo que llevas camiseta de color rojo. ¿Qué quieres que te busque?
[voz] tú > ¿qué pantalón va con esto?
Asistente: Te sugiero esta prenda: vaquero de color azul. Va con tu camiseta de color rojo: un vaquero va con casi todo. Su estilo es intermedio. ¿Te vale, quieres otra o algo distinto?
[voz] tú > algo más informal
...
[voz] tú > sí, me lo quedo
```

### Visión real

En `config.yaml` pon `vision.modo: yolo_clip`. La primera vez se descargan
los pesos de YOLO (DeepFashion2, unos 24 MB) en `pesos/` y los de CLIP en la
caché de Hugging Face. Para probar la visión sola, sin el diálogo:

```powershell
python -m asistente.vision.yolo_clip --imagen foto.jpg   # una foto
python -m asistente.vision.yolo_clip --camara            # observación suavizada cada segundo
```

En macOS hay que dar permiso de cámara a la aplicación del terminal
(Ajustes del Sistema > Privacidad y seguridad > Cámara).

La cámara sigue a la vez la prenda de arriba y la de abajo, cada una con su
propio suavizado y su propia confianza. Lo que se pide por voz decide con cuál
se combina: si pides un pantalón, la referencia es lo que llevas arriba, y si
pides una camiseta, lo que llevas abajo. Si la petición no dice zona se usa la
prenda que mejor se ve, con `zona_preferida` para deshacer empates. Al
principio solo se observaba la prenda de arriba, pero entonces pedir una
camiseta la comparaba con la sudadera que llevabas puesta, lo que no tiene
sentido, y hemos preferido que la voz elija a qué parte de lo que ve la cámara se
refiere. Además, describir lo de abajo (llevo un chino beige) ya no choca con
lo que se ve arriba, sino con lo que se ve abajo. Para que la cámara vea el
pantalón hay que alejarse lo bastante como para salir de cuerpo entero; si no
lo ve, el asistente pregunta qué llevas en lugar de suponerlo.

Para saber con qué prenda combinar, el asistente solo trabaja con dos cosas: lo
que ve la cámara (este pantalón, esta sudadera) y lo que acaba de sugerir (ese
pantalón, esa camiseta). Al principio también recordaba lo que el usuario había
dicho varias peticiones atrás y usaba la última sugerencia aunque no se
nombrara, pero en las pruebas eso daba respuestas difíciles de entender, como
combinar con un pantalón que ya no salía en pantalla. Lo que el usuario corrige
se mantiene solo mientras la cámara siga viendo esa misma prenda, para no
volver al error de la cámara, o durante la petición en curso si la cámara no la
ve.

### Voz real

En `config.yaml` pon `voz.modo: whisper`. Con `voz.whisper.activacion:
automatica` el asistente escucha solo cuando ha terminado de hablar y detecta
el principio y el final de la frase por la energía del sonido frente al ruido
de fondo, medido al empezar a escuchar. Al principio usábamos pulsar para hablar,
pero obligaba a ir al ratón con cada frase y lo hemos cambiado. Los ruidos de
menos de 0,3 s y lo que Whisper no convierte en palabras se ignoran. Con
`activacion: boton` se vuelve a pulsar para hablar (mantener el botón en la
ventana, o Enter en la consola), útil en sitios ruidosos. El audio solo se
graba en memoria. La primera vez se descarga el modelo de Whisper (`small`,
unos 480 MB). Para probar la transcripción sola:

```powershell
python -m asistente.voz.whisper --audio frase.wav   # ficheros de audio
python -m asistente.voz.whisper --microfono         # hasta decir «salir»
```

En macOS hay que dar permiso de micrófono a la aplicación del terminal.

### Intérprete con LLM

Con `voz.interprete: llm` (el valor por defecto) las frases que no son
órdenes cortas pasan por un LLM local (Qwen2.5 3B en
[Ollama](https://ollama.com)), que las convierte en un JSON con campos fijos y
valores limitados al vocabulario del sistema. Así se entienden frases abiertas
como *tengo una boda, ¿qué me pongo abajo?* o *algo para ir al gimnasio*. Hemos
decidido que el LLM nunca elija prendas, solo restricciones, para que no pueda
proponer algo que no está en el armario.

Además, lo que devuelve el LLM se contrasta con la frase: el tipo y el color
solo se aceptan si aparecen en ella, y salir o aceptar una prenda, que cierran
la conversación, solo si la frase lo dice con claridad. Cuando las reglas
reconocen restricciones concretas mandan ellas y el LLM solo añade la ocasión
y el matiz, porque en las pruebas el modelo tendía a inventarse un estilo
intermedio. Las órdenes cortas (sí, no, otra, salir) van directamente por
reglas, y si Ollama no está en marcha, tarda más de `timeout_s` o devuelve
algo inválido, se usan también las reglas.

Las acciones que cierran la conversación tienen un trato aparte, porque la
escucha automática también oye lo que el usuario le dice a otra persona. En
una prueba, una frase en gallego dirigida a otra persona llevaba un si y el
asistente la tomó como me lo quedo. Ahora una palabra suelta (sí, vale, claro,
salir) solo cuenta en frases de hasta tres palabras. En frases más largas las
reglas exigen una expresión inequívoca (me lo quedo, me quedo con, hasta
luego, adiós) y el LLM solo puede confirmar si además la frase empieza
afirmando, con un sí con tilde, porque el si sin tilde del principio suele
ser condicional. Por otro lado, el botón Pausar micro de la ventana deja de
escuchar mientras se habla con otras personas, por ejemplo durante la
exposición.

Hemos elegido el modelo de 3B frente al de 7B porque responde en torno a 1 s
frente a 4 s en una GTX 1660 Super, y con las comprobaciones anteriores la
diferencia de acierto es pequeña.

Para medir el intérprete hay 43 frases en `docs/evaluacion/frases_interprete.json`,
entre ellas frases reales de las pruebas con erratas y errores de Whisper, y
`python scripts/evaluar_interprete.py` compara las reglas solas, el LLM solo y
la combinación. Con el primer conjunto, de 40 frases, el LLM solo acertaba 25 y
la combinación 33:
el modelo veía peticiones en casi cualquier frase (mañana tengo examen) y a
veces tomaba por despedidas frases que no tenían nada que ver con la ropa. Los
ejemplos tenían la culpa en parte, porque el único con llevo era una petición
y no había ninguno de corrección, así que los equilibramos con uno de cada
acción. Además, la combinación sigue ahora este orden:

1. Confirmar y salir detectados por las reglas mandan, porque las reglas ya son estrictas con ellos.
2. Si el LLM ve una petición pero la frase no habla de ropa, no se le hace caso.
3. Si las reglas ven una corrección (llevo una camiseta negra) y no hay verbo de petición, mandan las reglas.
4. Si las reglas ven restricciones o un verbo de petición, mandan en la acción y el LLM rellena lo que falte.

Además añadimos tres frases más, dos de ellas sacadas de los fallos de las
pruebas con usuarios, hasta llegar a 43. Sobre esas 43, el LLM solo acierta 32
y la combinación, todas, pero esa
cifra es optimista porque ajustamos el sistema con esas mismas frases. Por eso
escribimos después 15 frases nuevas (`frases_interprete_nuevas.json`) y las medimos
una sola vez: la combinación acertó 12 de 15, el 80 %. Corregimos los tres fallos
(faltaban palabras como pásame o deporte, menos arreglado se leía como más
formal y la zona dicha tras un con se perdía), así que tampoco ese conjunto
sirve ya como control limpio.

```powershell
ollama pull qwen2.5:3b     # una sola vez, unos 2 GB
python main.py
```

Por otro lado, cuando el usuario describe un aspecto que no cabe en tipo, color o
estilo (*de rayas*, *algo más oscuro*), el LLM lo resume en inglés y CLIP lo
compara con la foto de cada prenda candidata para ordenarlas
(`recomendador.matiz_clip`). CLIP solo ordena prendas que ya cumplen las
reglas de combinación.

### Catalogar tu armario

Haz una foto de cada prenda (puesta, colgada o sobre la cama, una por foto)
y pásalas por el script de alta. Usa la misma visión que la cámara en vivo,
así las etiquetas del catálogo coinciden con lo que se detecta después:

```powershell
python scripts/alta_prendas.py ruta/a/fotos/ --nuevo   # sustituye el catálogo de ejemplo
python scripts/alta_prendas.py mas_fotos/              # añade al catálogo actual
```

Copia las fotos a `data/imagenes/` con el id como nombre (`sup-01.jpg`,
`inf-01.jpg`...) y escribe `data/catalogo.json` con una prenda por línea. La
formalidad sale de una regla por tipo. Las prendas con confianza baja, o en
las que YOLO no vio nada y se usó CLIP sobre la foto entera, llevan
`"revisar": true`: corrígelas a mano y borra la marca. Las fotos repetidas
se saltan.

Para revisar el catálogo de un vistazo, `scripts/ver_catalogo.py` genera una
imagen con la foto y la etiqueta de cada prenda, y en rojo lo que dijo la
visión cuando no coincide con lo corregido a mano:

```powershell
# Frente a las etiquetas del alta (color por reglas)
python scripts/ver_catalogo.py --automatico docs/evaluacion/alta_automatica.json
# Volviendo a pasar las fotos por la visión actual (color por CLIP)
python scripts/ver_catalogo.py --analizar docs/evaluacion/vision_clip.json --salida docs/evaluacion/hoja_catalogo_clip.jpg
```

Con nuestras 22 prendas la visión acertó el tipo en 15 y la zona en todas.
Las etiquetas tal como salieron en el alta están en
`docs/evaluacion/alta_automatica.json` y las corregidas a mano en
`data/catalogo.json`. El estilo de cada prenda no lo decide la visión sino una
regla por tipo, y lo ajustamos al criterio de quien lleva la ropa: los vaqueros y
el cargo son informales y el chino, formal. Además, en la sesión piloto el
cargo salía como chino, porque el vocabulario no tenía ese tipo, y al pedir
algo más informal la respuesta confundía; por eso añadimos el tipo pantalón
cargo. Con él la visión actual acierta 16 tipos: reconoce el cargo, pero ahora
toma el vaquero negro por un cargo.

El color es lo que más ha cambiado. Al principio salía del grupo de píxeles
más grande traducido a un nombre con reglas en HSV, y acertaba 14 de 22: los
beiges salían blancos y los grises claros y oscuros, blancos y negros. Ajustamos
dos reglas (un neutro con tono cálido es beige y un rojo oscuro que tira a
magenta es rojo) y subió a 18, aunque medido sobre las mismas fotos con las
que las ajustamos. Después probamos a preguntar el color a CLIP igual que el tipo
(a photo of a grey sweater frente a a photo of a white sweater), y sin ajustar
nada acertó 19. Además, cada método fallaba en prendas distintas y CLIP, cuando
fallaba, dudaba entre dos colores. Por eso nos hemos quedado con una combinación:
decide CLIP y, si su mejor color no llega al 60 % y las reglas eligen uno de
sus dos mejores, deciden las reglas. Así acierta 21 de 22 sin tardar más,
porque reutiliza la imagen que CLIP ya ha procesado para el tipo. El único
fallo es un jersey azul marino leído como azul. Con `metodo_color: reglas` se
vuelve al método anterior para compararlos.

| Color | Aciertos (22 prendas) |
|---|---|
| Reglas HSV iniciales | 14 |
| Reglas HSV ajustadas con estas fotos | 18 |
| CLIP sin ajustar | 19 |
| CLIP con desempate por reglas | 21 |

Frases que entiende: peticiones ("¿qué pantalón va con esto?", "quiero una
camisa blanca"), matices ("más informal", "más elegante", "en negro", "que no
sea negro"), "otra", "sí"/"no", correcciones ("llevo una sudadera gris") y
"salir". Con el intérprete LLM, además, frases libres sobre la ocasión o el
aspecto.

## Pruebas

```powershell
python -m unittest -v
```

Recorren el escenario de la demo y cada rama de la política de fusión
(confianza baja, contradicción voz-visión, voz no entendida, sin prendas
compatibles) sin cámara, micrófono ni Ollama: el LLM se sustituye por un
cliente falso que también prueba los respaldos (error, JSON inválido y
campos que la frase no respalda).

## Prueba con usuarios

El material de las sesiones (consentimiento, tareas, guion de quien observa,
hoja de observación y cuestionario SUS) está en `docs/prueba_usuarios.md`.
Con `--participante` el asistente guarda en `sesiones/` el texto de cada turno
(lo que se dijo, cómo se entendió, si llegó por voz, escrito o con un botón de
atajo) y al cerrar enseña un resumen. No guarda imágenes ni audio, y la
carpeta no se sube al repositorio.

```powershell
python main.py --participante P1
python scripts/resumen_sesiones.py   # tabla de todas las sesiones, SUS y frases que fallaron
```

## Configuración

Todo lo ajustable está en [`config.yaml`](config.yaml), fuera del código:
modo de cada módulo (simulado o real), umbrales de confianza, cámara, TTS y
rutas del catálogo. En `vision.yolo_clip` están los modelos, el
dispositivo (`auto` usa la GPU de Apple o NVIDIA si la hay), los análisis
por segundo y la ventana de suavizado. Para probar las ramas alternativas con la visión
simulada, cambia `vision.simulada.confianza` (p. ej. `0.4` para que pida
confirmación) o pon `tipo: null` para que no detecte nada.

## Arquitectura

Cuatro capas que solo se comunican mediante las estructuras de
[`asistente/modelos.py`](asistente/modelos.py) (`ObservacionVisual`,
`Intencion`, `Peticion`, `Prenda`, `Sugerencia`):

```
percepción  ──>  diálogo y fusión  ──>  recomendación  ──>  presentación
(visión, voz)    (máquina de estados)    (reglas + CLIP)     (texto, TTS, imagen)
```

```
asistente/
  modelos.py            contratos de datos compartidos
  vocabulario.py        tipos y colores comunes a todos los módulos
  catalogo.py           carga y validación del catálogo JSON
  config.py             lectura de config.yaml
  vision/               base.py (interfaz) · simulada.py · yolo_clip.py
                        color.py (CLIP + k-means y HSV) · suavizado.py (votación por fotogramas)
  voz/                  base.py (interfaces) · simulada.py · whisper.py
                        interprete_reglas.py · interprete_llm.py
  nucleo/               maquina_estados.py (diagrama de flujo)
                        fusion.py (política visión-voz) · contexto.py
  recomendador/         reglas.py (zona, armonía de color, formalidad)
                        matiz_clip.py (parecido entre el matiz pedido y la foto)
  presentacion/         ventana.py (Tkinter) · consola.py · tts.py
data/catalogo.json      nuestro armario (22 prendas con foto)
docs/evaluacion/        etiquetas automáticas del alta, para medir la visión
scripts/alta_prendas.py catalogación de prendas desde fotos
tests/                  pruebas unitarias y de flujo (con su propio catálogo fijo)
main.py                 punto de entrada
```

### Política de fusión

| Situación | Qué hace el sistema |
|---|---|
| Visión con confianza < `umbral_confirmacion` | Pregunta "¿Llevas X?" y acepta sí / no / corrección por voz |
| No se detecta prenda | Pide al usuario que diga qué lleva |
| La voz contradice a la visión y la confianza visual ≥ `umbral_vision_gana` | Gana la visión y lo avisa; si el usuario insiste, se le hace caso |
| La voz contradice a la visión con confianza intermedia | Pide aclaración |
| El usuario describe la prenda de la otra zona | La compara con lo que se ve en esa zona, no con la referencia |
| Se pide una prenda de una zona | Se combina con lo que lleva en la zona contraria según la cámara, o según su corrección mientras siga valiendo |
| No se sabe qué lleva en la zona contraria (no se ve, o se ve con confianza baja) | Lo pregunta (si duda, ¿llevas X?) y retoma la petición; nunca combina dos prendas de la misma zona |
| La frase señala lo sugerido con ese o esa (y con ese pantalón, ¿qué me pongo arriba?) | Se combina con la prenda que se acaba de sugerir, para ir montando el conjunto |
| La voz y la cámara no coinciden en la prenda | Pregunta cuál de las dos es (¿el chino o el chándal?) sin mezclar lo que dijo cada uno |
| Al arrancar, el usuario aún se está colocando | Se esperan hasta 8 s a ver la prenda con seguridad antes de preguntar |
| Voz no entendida | Pide repetir; tras `max_fallos` intentos ofrece el teclado |
| Ninguna prenda cumple todo | Relaja restricciones (estilo → color → tipo → armonía) y lo dice |

## Estado de los módulos

| Módulo | Estado |
|---|---|
| Máquina de estados y fusión | Implementado |
| Recomendador por reglas | Implementado, con orden por CLIP del matiz pedido |
| Intérprete por reglas | Implementado |
| TTS (`say` en macOS, pyttsx3 en Windows) | Implementado |
| Visión (YOLO + CLIP, color con CLIP y desempate por k-means) | Implementado, falta medirla en vivo con usuarios |
| Voz (ASR, faster-whisper) | Implementado (escucha automática o botón) |
| Intérprete LLM (Ollama) | Implementado, con respaldo por reglas |
| Interfaz gráfica (Tkinter) | Implementado |
| Alta de prendas desde fotos | Implementado (formalidad por regla de tipo) |
