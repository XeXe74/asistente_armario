"""Interfaz gráfica con Tkinter.
Muestra la cámara con la prenda detectada, la conversación y la foto de la prenda sugerida.
La ventana ocupa el hilo principal (obligatorio en macOS) y el diálogo corre en un hilo aparte.
"""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

from ..modelos import ObservacionVisual, Prenda, Sugerencia
from ..vocabulario import NOMBRES_FORMALIDAD, describir

log = logging.getLogger(__name__)

ANCHO_CAMARA, ALTO_CAMARA = 560, 420
LADO_FOTO = 260
FUENTE = "Helvetica"

PALETA = {
    "fondo": "#f3f1ec",
    "panel": "#ffffff",
    "borde": "#dcd8cf",
    "texto": "#1f1f1f",
    "suave": "#6b6b6b",
    "acento": "#2f5d8a",
    "bien": "#2e7d32",
    "duda": "#d98200",
    "vacio": "#e9e6df",
}

# Color de muestra de cada color del vocabulario, para cuando no hay foto
MUESTRAS = {
    "negro": "#222222", "blanco": "#f7f7f7", "gris": "#8a8a8a", "beige": "#d8c7a3",
    "marino": "#1f2a50", "azul": "#2f6fd6", "rojo": "#c62828", "verde": "#2e7d32",
    "amarillo": "#f2c84b", "marron": "#6d4c41", "rosa": "#f06292", "morado": "#7b1fa2",
    "naranja": "#ef6c00",
}


class Ventana:
    def __init__(
        self,
        vision,
        carpeta_imagenes: Path | None = None,
        motor_tts=None,
        umbral_confirmacion: float = 0.6,
        push_to_talk: bool = False,
    ):
        """Crea la ventana; el diálogo empieza con `ejecutar`."""
        self._vision = vision
        self._carpeta = carpeta_imagenes
        self._tts = motor_tts
        self._umbral = umbral_confirmacion
        self._push_to_talk = push_to_talk

        # Comunicación entre hilos: tareas para la ventana y eventos del usuario para el diálogo
        self._tareas: queue.Queue = queue.Queue()
        self._eventos: queue.Queue = queue.Queue()
        self._soltado = threading.Event()
        self._hilo: threading.Thread | None = None
        self._cerrando = False

        self._raiz = tk.Tk()
        self._raiz.title("Asistente de armario")
        self._raiz.configure(bg=PALETA["fondo"])
        self._raiz.minsize(860, 640)
        self._raiz.protocol("WM_DELETE_WINDOW", self._cerrar)
        self._letra = ImageFont.load_default(size=20)
        self._letra_caja = ImageFont.load_default(size=16)
        self._construir()

    # Salida: la llama el hilo del diálogo

    def decir(self, texto: str) -> None:
        """Mensaje del asistente: se muestra y se lee en voz alta."""
        self._en_ventana(self._anadir, "Asistente", texto, "asistente")
        if self._tts is None or self._cerrando:
            return
        try:
            self._tts.decir(texto)
        except Exception as e:
            log.warning("Fallo del TTS (%s); se desactiva la voz.", e)
            self._tts = None

    def aviso(self, texto: str) -> None:
        """Información secundaria en gris."""
        self._en_ventana(self._anadir, None, texto, "aviso")

    def mostrar_sugerencia(self, sugerencia: Sugerencia) -> None:
        """Enseña la foto y el motivo de la prenda sugerida."""
        self._en_ventana(self._pintar_sugerencia, sugerencia)

    def mostrar_usuario(self, texto: str) -> None:
        """Añade a la conversación lo que ha dicho el usuario."""
        self._en_ventana(self._anadir, "Tú", texto, "usuario")

    # Entrada: el hilo del diálogo espera aquí lo que hace el usuario

    def esperar_evento(self, solo_texto: bool = False) -> tuple[str, str | None]:
        """Espera a que el usuario escriba algo o pulse el botón de hablar."""
        if solo_texto or not self._push_to_talk:
            ayuda = "Escribe tu respuesta y pulsa Enter."
        else:
            ayuda = "Te escucho: mantén pulsado «Hablar» o escribe y pulsa Enter."
        self._en_ventana(self._poner_estado, ayuda)

        while True:
            tipo, dato = self._eventos.get()
            if tipo == "texto" or not solo_texto:
                return tipo, dato

    def leer_texto(self, _prompt: str = "") -> str:
        """Respaldo por teclado cuando la voz falla varias veces."""
        return self.esperar_evento(solo_texto=True)[1] or ""

    def esperar_soltar(self, maximo: float) -> None:
        """Bloquea mientras el botón de hablar siga pulsado (como mucho `maximo` segundos)."""
        self._soltado.wait(maximo)

    # Ciclo de vida

    def ejecutar(self, maquina) -> None:
        """Arranca el diálogo en otro hilo y la ventana en este."""
        def dialogo():
            """Hilo del diálogo: la máquina de estados completa."""
            try:
                maquina.ejecutar()
            except Exception as e:
                log.exception("El diálogo ha terminado con un error")
                self._en_ventana(self._anadir, "Error", str(e), "aviso")

        self._hilo = threading.Thread(target=dialogo, name="dialogo", daemon=True)
        self._hilo.start()

        self._raiz.after(50, self._procesar_tareas)
        self._raiz.after(66, self._refrescar_camara)
        self._raiz.after(500, self._vigilar_dialogo)
        self._entrada.focus_set()
        self._raiz.mainloop()

    def _en_ventana(self, funcion, *args) -> None:
        """Encarga una función al hilo de la ventana (Tkinter no admite otros hilos)."""
        self._tareas.put((funcion, args))

    def _procesar_tareas(self) -> None:
        """Ejecuta lo que ha encargado el diálogo."""
        while True:
            try:
                funcion, args = self._tareas.get_nowait()
            except queue.Empty:
                break
            funcion(*args)
        self._raiz.after(50, self._procesar_tareas)

    def _vigilar_dialogo(self) -> None:
        """Cierra la ventana poco después de que el usuario diga «salir»."""
        if self._hilo is not None and self._hilo.is_alive():
            self._raiz.after(500, self._vigilar_dialogo)
        elif not self._cerrando:
            self._poner_estado("Conversación terminada.")
            self._raiz.after(2500, self._raiz.destroy)

    def _cerrar(self) -> None:
        """Al cerrar la ventana se despide el diálogo y se libera la cámara."""
        self._cerrando = True
        self._soltado.set()
        self._eventos.put(("texto", "salir"))
        self._esperar_cierre(30)

    def _esperar_cierre(self, intentos: int) -> None:
        """Da unos segundos al diálogo para terminar y destruye la ventana."""
        if self._hilo is not None and self._hilo.is_alive() and intentos > 0:
            self._raiz.after(100, self._esperar_cierre, intentos - 1)
        else:
            self._raiz.destroy()

    # Construcción

    def _construir(self) -> None:
        """Coloca los paneles: cámara, sugerencia, conversación y entrada."""
        raiz = self._raiz
        raiz.columnconfigure(0, weight=3)
        raiz.columnconfigure(1, weight=2)
        raiz.rowconfigure(1, weight=1)

        # Cámara con la prenda detectada y su confianza
        camara = self._panel("Lo que veo")
        camara.master.grid(row=0, column=0, sticky="nsew", padx=(16, 8), pady=(16, 8))
        self._imagen_camara = ImageTk.PhotoImage(self._aviso_camara("Preparando la cámara..."))
        self._camara = tk.Label(camara, image=self._imagen_camara, bg=PALETA["vacio"])
        self._camara.pack()
        self._observacion = self._texto(camara, "", 13)
        self._observacion.pack(fill="x", pady=(8, 4))
        self._barra = tk.Canvas(camara, height=8, bg=PALETA["vacio"], highlightthickness=0)
        self._barra.pack(fill="x")

        # Prenda sugerida
        sugerencia = self._panel("Te sugiero")
        sugerencia.master.grid(row=0, column=1, sticky="nsew", padx=(8, 16), pady=(16, 8))
        self._foto = tk.Label(sugerencia, bg=PALETA["panel"])
        self._foto.pack()
        self._titulo = self._texto(sugerencia, "Todavía nada", 16, negrita=True)
        self._titulo.pack(fill="x", pady=(10, 2))
        self._detalle = self._texto(sugerencia, "Pídeme algo que combine con lo que llevas.", 12, suave=True)
        self._detalle.pack(fill="x")
        self._pintar_foto(self._muestra(None, "sin sugerencia"))

        # Conversación
        conversacion = self._panel("Conversación")
        conversacion.master.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=16, pady=8)
        barra = tk.Scrollbar(conversacion)
        barra.pack(side="right", fill="y")
        self._conversacion = tk.Text(
            conversacion, height=8, wrap="word", state="disabled", relief="flat",
            bg=PALETA["panel"], fg=PALETA["texto"], font=(FUENTE, 13), yscrollcommand=barra.set,
            highlightthickness=0, padx=4, pady=4,
        )
        self._conversacion.pack(side="left", fill="both", expand=True)
        barra.configure(command=self._conversacion.yview)
        self._conversacion.tag_configure("asistente", foreground=PALETA["acento"])
        self._conversacion.tag_configure("usuario", foreground=PALETA["texto"])
        self._conversacion.tag_configure("aviso", foreground=PALETA["suave"], font=(FUENTE, 12, "italic"))
        self._conversacion.tag_configure("nombre", font=(FUENTE, 13, "bold"))

        # Entrada: texto y, con Whisper, botón de mantener para hablar
        fila = tk.Frame(raiz, bg=PALETA["fondo"])
        fila.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16)
        self._entrada = tk.Entry(
            fila, font=(FUENTE, 14), relief="flat", highlightthickness=1,
            highlightbackground=PALETA["borde"], highlightcolor=PALETA["acento"],
        )
        self._entrada.pack(side="left", fill="x", expand=True, ipady=6)
        self._entrada.bind("<Return>", self._enviar)
        tk.Button(fila, text="Enviar", font=(FUENTE, 13), command=self._enviar).pack(side="left", padx=(8, 0))
        if self._push_to_talk:
            hablar = tk.Button(fila, text="Hablar (mantén pulsado)", font=(FUENTE, 13))
            hablar.pack(side="left", padx=(8, 0))
            hablar.bind("<ButtonPress-1>", self._pulsar)
            hablar.bind("<ButtonRelease-1>", self._soltar)

        self._estado = tk.Label(raiz, text="", anchor="w", bg=PALETA["fondo"], fg=PALETA["suave"], font=(FUENTE, 12))
        self._estado.grid(row=3, column=0, columnspan=2, sticky="ew", padx=16, pady=(4, 12))

    def _panel(self, titulo: str) -> tk.Frame:
        """Marco blanco con título; devuelve el interior."""
        marco = tk.Frame(self._raiz, bg=PALETA["panel"], highlightthickness=1, highlightbackground=PALETA["borde"])
        tk.Label(
            marco, text=titulo.upper(), anchor="w", bg=PALETA["panel"], fg=PALETA["suave"], font=(FUENTE, 11, "bold"),
        ).pack(fill="x", padx=12, pady=(10, 6))
        interior = tk.Frame(marco, bg=PALETA["panel"])
        interior.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        return interior

    def _texto(self, padre, texto: str, tamano: int, negrita: bool = False, suave: bool = False) -> tk.Label:
        """Etiqueta de texto con el estilo de la ventana."""
        return tk.Label(
            padre, text=texto, anchor="w", justify="left", wraplength=LADO_FOTO + 40, bg=PALETA["panel"],
            fg=PALETA["suave"] if suave else PALETA["texto"],
            font=(FUENTE, tamano, "bold") if negrita else (FUENTE, tamano),
        )

    # Acciones del usuario (hilo de la ventana)

    def _enviar(self, _evento=None) -> None:
        """Manda al diálogo lo escrito en la caja de texto."""
        texto = self._entrada.get().strip()
        if not texto:
            return
        self._entrada.delete(0, "end")
        self._anadir("Tú", texto, "usuario")
        self._eventos.put(("texto", texto))

    def _pulsar(self, _evento=None) -> None:
        """Empieza a grabar mientras el botón siga pulsado."""
        self._soltado.clear()
        self._eventos.put(("hablar", None))
        self._poner_estado("Escuchando... suelta el botón al terminar.")

    def _soltar(self, _evento=None) -> None:
        """Termina la grabación."""
        self._soltado.set()
        self._poner_estado("Transcribiendo...")

    # Pintado (hilo de la ventana)

    def _anadir(self, quien: str | None, texto: str, etiqueta: str) -> None:
        """Añade una línea a la conversación."""
        self._conversacion.configure(state="normal")
        if quien:
            self._conversacion.insert("end", f"{quien}: ", (etiqueta, "nombre"))
        self._conversacion.insert("end", texto + "\n", etiqueta)
        self._conversacion.configure(state="disabled")
        self._conversacion.see("end")

    def _poner_estado(self, texto: str) -> None:
        """Línea de estado bajo la caja de texto."""
        self._estado.configure(text=texto)

    def _refrescar_camara(self) -> None:
        """Pinta el último fotograma con la detección y la observación suavizada."""
        fotograma, lectura = None, None
        if hasattr(self._vision, "ultimo_fotograma"):
            fotograma, lectura = self._vision.ultimo_fotograma()

        if fotograma is not None:
            imagen = self._fotograma_con_caja(fotograma, lectura)
        elif hasattr(self._vision, "ultimo_fotograma"):
            imagen = self._aviso_camara("Abriendo la cámara...")
        else:
            imagen = self._aviso_camara("Cámara simulada (vision.modo: simulada)")

        self._imagen_camara = ImageTk.PhotoImage(imagen)
        self._camara.configure(image=self._imagen_camara)
        self._pintar_observacion(self._vision.observacion_actual())

        if not self._cerrando:
            self._raiz.after(66, self._refrescar_camara)

    def _fotograma_con_caja(self, fotograma, lectura) -> Image.Image:
        """Fotograma en espejo con la caja de la prenda detectada."""
        import cv2

        original = Image.fromarray(cv2.cvtColor(fotograma, cv2.COLOR_BGR2RGB))
        imagen = ImageOps.contain(ImageOps.mirror(original), (ANCHO_CAMARA, ALTO_CAMARA))
        escala = imagen.width / original.width

        # La caja se escala y se refleja para que coincida con la imagen en espejo
        if lectura is not None and lectura.caja is not None:
            x1, y1, x2, y2 = (round(v * escala) for v in lectura.caja)
            ancho = imagen.width
            caja = (ancho - x2, y1, ancho - x1, y2)
            color = PALETA["bien"] if lectura.confianza >= self._umbral else PALETA["duda"]
            dibujo = ImageDraw.Draw(imagen)
            dibujo.rectangle(caja, outline=color, width=3)

            # Etiqueta encima de la caja, o dentro si no cabe arriba
            etiqueta = f" {describir(lectura.tipo, lectura.color)} {lectura.confianza:.0%} "
            _, _, largo, alto = dibujo.textbbox((0, 0), etiqueta, font=self._letra_caja)
            alto += 8
            x = max(0, min(caja[0], ancho - largo))
            y = caja[1] - alto if caja[1] >= alto else caja[1]
            dibujo.rectangle((x, y, x + largo, y + alto), fill=color)
            dibujo.text((x, y + 4), etiqueta, fill="white", font=self._letra_caja)

        return ImageOps.pad(imagen, (ANCHO_CAMARA, ALTO_CAMARA), color=PALETA["vacio"])

    def _aviso_camara(self, texto: str) -> Image.Image:
        """Recuadro gris con un mensaje cuando no hay imagen de cámara."""
        imagen = Image.new("RGB", (ANCHO_CAMARA, ALTO_CAMARA), PALETA["vacio"])
        ImageDraw.Draw(imagen).text(
            (ANCHO_CAMARA // 2, ALTO_CAMARA // 2), texto, fill=PALETA["suave"], font=self._letra, anchor="mm",
        )
        return imagen

    def _pintar_observacion(self, obs: ObservacionVisual | None) -> None:
        """Texto y barra de confianza de lo que cree la visión que llevas."""
        self._barra.delete("all")
        if obs is None:
            self._observacion.configure(text="No veo ninguna prenda. Ponte delante de la cámara.")
            return

        self._observacion.configure(text=f"Llevas {describir(obs.tipo, obs.color)} · confianza {obs.confianza:.0%}")
        ancho = self._barra.winfo_width()
        color = PALETA["bien"] if obs.confianza >= self._umbral else PALETA["duda"]
        self._barra.create_rectangle(0, 0, ancho * obs.confianza, 8, fill=color, width=0)

        # Marca del umbral a partir del cual no se pide confirmación
        x = ancho * self._umbral
        self._barra.create_line(x, 0, x, 8, fill=PALETA["texto"], width=2)

    def _pintar_sugerencia(self, sugerencia: Sugerencia) -> None:
        """Foto, nombre y motivo de la prenda sugerida."""
        prenda = sugerencia.prenda
        self._pintar_foto(self._foto_prenda(prenda))
        self._titulo.configure(text=describir(prenda.tipo, prenda.color).capitalize())

        detalle = f"Estilo {NOMBRES_FORMALIDAD[prenda.formalidad]} · {prenda.id}\n\n{sugerencia.motivo}"
        if sugerencia.restricciones_relajadas:
            detalle += "\n\nNo había ninguna que cumpliera todo: he relajado " + ", ".join(sugerencia.restricciones_relajadas) + "."
        self._detalle.configure(text=detalle)

    def _pintar_foto(self, imagen: Image.Image) -> None:
        """Coloca una imagen en el hueco de la foto de la sugerencia."""
        self._imagen_foto = ImageTk.PhotoImage(imagen)
        self._foto.configure(image=self._imagen_foto)

    def _foto_prenda(self, prenda: Prenda) -> Image.Image:
        """Foto del catálogo o, si no está, una muestra de su color."""
        if prenda.imagen and self._carpeta is not None:
            ruta = self._carpeta / prenda.imagen
            if ruta.is_file():
                try:
                    with Image.open(ruta) as foto:
                        foto = ImageOps.exif_transpose(foto).convert("RGB")
                        return ImageOps.pad(foto, (LADO_FOTO, LADO_FOTO), color=PALETA["panel"])
                except OSError as e:
                    log.warning("No se puede abrir %s (%s)", ruta, e)
        return self._muestra(prenda.color, "sin foto")

    def _muestra(self, color: str | None, texto: str) -> Image.Image:
        """Cuadrado con el color de la prenda y un texto."""
        imagen = Image.new("RGB", (LADO_FOTO, LADO_FOTO), PALETA["panel"])
        dibujo = ImageDraw.Draw(imagen)
        relleno = MUESTRAS.get(color or "", PALETA["vacio"])
        dibujo.rounded_rectangle((10, 10, LADO_FOTO - 10, LADO_FOTO - 10), radius=18, fill=relleno, outline=PALETA["borde"])

        # Texto claro sobre colores oscuros y oscuro sobre claros
        r, g, b = Image.new("RGB", (1, 1), relleno).getpixel((0, 0))
        tinta = "white" if r * 0.299 + g * 0.587 + b * 0.114 < 140 else PALETA["texto"]
        dibujo.text((LADO_FOTO // 2, LADO_FOTO // 2), texto, fill=tinta, font=self._letra, anchor="mm")
        return imagen


class VozVentana:
    def __init__(self, ventana: Ventana, whisper=None):
        """Entrada del usuario desde la ventana: lo que escribe o lo que dice con el botón."""
        self._ventana = ventana
        self._whisper = whisper

    def escuchar(self) -> str | None:
        """Espera a que el usuario escriba o hable y devuelve el texto."""
        tipo, texto = self._ventana.esperar_evento()
        if tipo == "texto":
            return texto
        if self._whisper is None:
            return None

        # Mantener pulsado para hablar: se graba hasta soltar el botón
        audio = self._whisper.grabar(self._ventana.esperar_soltar)
        texto = self._whisper.transcribir(audio) if audio is not None else None
        self._ventana.mostrar_usuario(texto or "(no te he oído)")
        return texto
