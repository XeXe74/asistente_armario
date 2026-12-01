# Prueba con usuarios

Material para las sesiones de evaluación: preparación, consentimiento, tareas,
guion de quien observa, hoja de observación y cuestionario. Cada sesión dura
entre 10 y 15 minutos y hacen falta al menos 3 participantes que no sean del
grupo ni el profesor, mayores de edad.

## 1. Antes de cada sesión

- Ollama abierto y ningún juego ni vídeo usando la gráfica.
- Luz de frente y la cámara colocada para que se vea a la persona de cuerpo
  entero a unos dos metros. Marcar en el suelo dónde ponerse.
- Lanzar el asistente con el código del participante (P1, P2, P3...), nunca
  con su nombre:

  ```powershell
  .venv\Scripts\python.exe main.py --participante P1
  ```

- Esperar a que en la conversación aparezca LLM listo antes de empezar.
- Tener a mano la hoja de observación de ese participante y un cronómetro.

## 2. Consentimiento

Se lee en voz alta y el participante dice que sí antes de empezar. Se apunta
en su hoja.

> Vas a probar un asistente que te sugiere ropa mirándote con la cámara y
> escuchando lo que dices. Todo se procesa en este ordenador: no se guardan
> imágenes de la cámara ni grabaciones de tu voz. Solo se guarda el texto de lo
> que digas, identificado con un código y sin tu nombre, para analizar cómo
> funciona el sistema. Puedes parar cuando quieras. ¿Eres mayor de edad y
> aceptas participar?

## 3. Lo que se le dice al participante

Solo esto, sin explicar cómo se usa el asistente:

> Esto es un asistente de armario. El armario que conoce es el nuestro, así que
> imagina que es tu ropa. Te voy a dar unas tareas en un papel. No te puedo
> ayudar mientras las haces: haz lo que te parezca natural. Cuando creas que
> has terminado una, dímelo.

## 4. Tarjeta de tareas

Las tareas las hace el participante, no quien observa, y son las mismas para
todos. Encajan con el armario del catálogo (vaqueros, chinos, el cargo y dos
pantalones de traje). Se le entregan impresas o en el móvil, de una en una.

**Tarea 1.** Consigue que el asistente te proponga un pantalón que vaya con lo
que llevas puesto.

**Tarea 2.** Pídele una opción más elegante.

**Tarea 3.** Quédate con el pantalón que más te guste.

## 5. Guion de quien observa

- No ayudar ni explicar nada mientras dura la tarea, aunque el participante se
  atasque o pregunte. Como mucho, responder: haz lo que te parezca.
- Si pasan dos minutos sin ningún avance, se puede dar una sola pista (por
  ejemplo, puedes hablarle). Se apunta y esa tarea cuenta como completada con
  ayuda.
- Apuntar lo que el participante hace, no lo que creemos que piensa. Copiar
  sus frases tal cual cuando sean reveladoras.
- Fijarse sobre todo en:
  - Si descubre que puede hablar o si va directo a escribir o a los botones.
  - Qué hace cuando el asistente no le entiende o se equivoca de prenda.
  - Si entiende por qué le sugiere cada prenda.
  - Si se coloca bien para la cámara o hay que repetirle algo.
  - Momentos de duda, risa o frustración.
- Al terminar, cerrar la ventana del asistente. La terminal enseña el resumen
  de la sesión y lo guarda en `sesiones/`.

## 6. Hoja de observación

Una copia por participante.

```
Participante: P__        Fecha: ____        Observa: ____________
Consentimiento leído y aceptado: sí / no        Mayor de edad: sí / no
Edad aproximada: ____    ¿Ha usado asistentes de voz antes?: sí / no

TAREA 1  Tiempo: ____   Resultado: sola / con una pista / no lo consigue
Primera forma de interactuar: voz / escribir / botones
Lo que hizo:

Problemas del sistema y cómo reaccionó:

Frases literales:

TAREA 2  Tiempo: ____   Resultado: sola / con una pista / no lo consigue
Lo que hizo:

Problemas del sistema y cómo reaccionó:

Frases literales:

TAREA 3  Tiempo: ____   Resultado: sola / con una pista / no lo consigue
Lo que hizo:

Problemas del sistema y cómo reaccionó:

Observaciones generales:
```

## 7. Cuestionario final

Primero el SUS (System Usability Scale), en el que cada afirmación se puntúa
de 1 (totalmente en desacuerdo) a 5 (totalmente de acuerdo):

1. Creo que me gustaría utilizar este sistema con frecuencia.
2. Encontré el sistema innecesariamente complejo.
3. Pensé que el sistema era fácil de usar.
4. Creo que necesitaría el apoyo de un técnico para poder utilizar este sistema.
5. Encontré que las distintas funciones del sistema estaban bien integradas.
6. Pensé que había demasiada inconsistencia en este sistema.
7. Imagino que la mayoría de las personas aprenderían a utilizar este sistema muy rápidamente.
8. Encontré el sistema muy difícil de utilizar.
9. Me sentí muy seguro utilizando el sistema.
10. Necesité aprender muchas cosas antes de poder empezar a usar este sistema.

Después, tres preguntas abiertas:

- ¿Qué es lo que más te ha ayudado del asistente?
- ¿Qué te ha confundido o molestado?
- ¿Lo usarías? ¿Qué le cambiarías?

Las respuestas del SUS se pasan a `sesiones/cuestionarios.csv`, con la misma
cabecera que `docs/plantilla_cuestionarios.csv`, una fila por participante.

## 8. Después de las sesiones

```powershell
.venv\Scripts\python.exe scripts\resumen_sesiones.py
```

Saca una tabla con las métricas de cada participante (duración, turnos,
frases no entendidas, sugerencias, preguntas de la cámara, si aceptó prenda,
cómo interactuó y SUS), las medias y la lista de frases que el sistema no
entendió. Con eso y las hojas de observación:

1. Juntar los problemas que se repiten en varios participantes.
2. Decidir un cambio concreto para cada problema importante y hacerlo.
3. Apuntar en la memoria cada observación con su cambio y por qué.

Los registros de `sesiones/` no se suben al repositorio, porque contienen lo
que dijo cada participante. En la memoria solo van los resultados agregados y
frases sueltas sin identificar a nadie.
