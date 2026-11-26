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
- Para la versión final: webcam, micrófono y [Ollama](https://ollama.com) instalado.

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

La ventana muestra la cámara en espejo con la prenda detectada (caja verde
si la confianza supera `umbral_confirmacion`, naranja si no), una barra con
la confianza suavizada, la foto de la prenda sugerida con el motivo y la
conversación. Se puede escribir siempre en la caja de texto; con
`voz.modo: whisper` aparece además el botón «Hablar», que graba mientras
se mantiene pulsado.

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

### Voz real

En `config.yaml` pon `voz.modo: whisper`. Para hablar, pulsa Enter, di la
frase y vuelve a pulsar Enter. El audio solo se graba en memoria. La primera
vez se descarga el modelo de Whisper (`small`, unos 480 MB). Para probar la
transcripción sola:

```powershell
python -m asistente.voz.whisper --audio frase.wav   # ficheros de audio
python -m asistente.voz.whisper --microfono         # hasta decir «salir»
```

En macOS hay que dar permiso de micrófono a la aplicación del terminal.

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

Frases que entiende: peticiones ("¿qué pantalón va con esto?", "quiero una
camisa blanca"), matices ("más informal", "más elegante", "en negro"),
"otra", "sí"/"no", correcciones ("llevo una sudadera gris") y "salir".

## Pruebas

```powershell
python -m unittest -v
```

Recorren el escenario de la demo y cada rama de la política de fusión
(confianza baja, contradicción voz-visión, voz no entendida, sin prendas
compatibles) sin cámara ni micrófono.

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
                        color.py (k-means + HSV) · suavizado.py (votación por fotogramas)
  voz/                  base.py (interfaces) · simulada.py · whisper.py
                        interprete_reglas.py · interprete_llm.py
  nucleo/               maquina_estados.py (diagrama de flujo)
                        fusion.py (política visión-voz) · contexto.py
  recomendador/         reglas.py (zona, armonía de color, formalidad)
  presentacion/         ventana.py (Tkinter) · consola.py · tts.py
data/catalogo.json      armario de ejemplo
scripts/alta_prendas.py catalogación de prendas desde fotos
tests/                  pruebas unitarias y de flujo
main.py                 punto de entrada
```

### Política de fusión

| Situación | Qué hace el sistema |
|---|---|
| Visión con confianza < `umbral_confirmacion` | Pregunta "¿Llevas X?" y acepta sí / no / corrección por voz |
| No se detecta prenda | Pide al usuario que diga qué lleva |
| La voz contradice a la visión y la confianza visual ≥ `umbral_vision_gana` | Gana la visión y lo avisa; si el usuario insiste, se le hace caso |
| La voz contradice a la visión con confianza intermedia | Pide aclaración |
| Voz no entendida | Pide repetir; tras `max_fallos` intentos ofrece el teclado |
| Ninguna prenda cumple todo | Relaja restricciones (estilo → color → tipo → armonía) y lo dice |

## Estado de los módulos

| Módulo | Estado |
|---|---|
| Máquina de estados y fusión | Implementado |
| Recomendador por reglas | Implementado (falta el ranking por CLIP del matiz) |
| Intérprete por reglas | Implementado |
| TTS (`say` en macOS, pyttsx3 en Windows) | Implementado |
| Visión (YOLO + CLIP + k-means) | Implementado (umbrales por calibrar con la webcam) |
| Voz (ASR, faster-whisper) | Implementado (push-to-talk con Enter) |
| Intérprete LLM (Ollama) | Pendiente |
| Interfaz gráfica (Tkinter) | Implementado |
| Alta de prendas desde fotos | Implementado (formalidad por regla de tipo) |
