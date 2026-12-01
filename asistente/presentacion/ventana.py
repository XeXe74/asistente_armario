"""Interfaz gráfica con Tkinter.
Muestra la cámara con las prendas detectadas, la prenda sugerida y la conversación en burbujas.
Tkinter no trae esquinas redondeadas ni botones con estilo, así que tarjetas y botones se dibujan en lienzos.
La ventana ocupa el hilo principal (obligatorio en macOS) y el diálogo corre en un hilo aparte.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

from ..modelos import ObservacionVisual, Prenda, Sugerencia, Zona
from ..vocabulario import NOMBRES_FORMALIDAD, describir

log = logging.getLogger(__name__)

# La cámara crece con la pantalla entre estos altos, siempre en 4:3
ALTO_CAMARA_MIN, ALTO_CAMARA_MAX = 300, 540
LADO_FOTO = 210
FUENTES = ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Helvetica", "Arial")

PALETA = {
    "fondo": "#11131b",
    "cabecera": "#171a25",
    "tarjeta": "#1c2030",
    "elevado": "#262b3e",
    "borde": "#30364c",
    "texto": "#eceef6",
    "suave": "#a0a7bd",
    "tenue": "#6b7390",
    "acento": "#8b7cf6",
    "acento_claro": "#a497ff",
    "coral": "#ff8a65",
    "bien": "#34d399",
    "duda": "#fbbf24",
    "mal": "#f87171",
    "vacio": "#151824",
}

# Color de la etiqueta de estilo de cada formalidad
COLOR_ESTILO = {1: "#34d399", 2: "#60a5fa", 3: "#c084fc"}

# Color de muestra de cada color del vocabulario
MUESTRAS = {
    "negro": "#222222", "blanco": "#f7f7f7", "gris": "#8a8a8a", "beige": "#d8c7a3",
    "marino": "#1f2a50", "azul": "#2f6fd6", "rojo": "#c62828", "verde": "#2e7d32",
    "amarillo": "#f2c84b", "marron": "#6d4c41", "rosa": "#f06292", "morado": "#7b1fa2",
    "naranja": "#ef6c00",
}

# Frases típicas que se pueden mandar con un clic
ATAJOS = (
    "¿Qué pantalón va con esto?",
    "¿Qué me pongo arriba?",
    "Otra",
    "Algo más informal",
    "Algo más elegante",
    "Me lo quedo",
)


def rectangulo_redondeado(lienzo: tk.Canvas, x1, y1, x2, y2, radio, **opciones) -> int:
    """Dibuja un rectángulo con esquinas redondeadas en un lienzo."""
    r = max(0, min(radio, (x2 - x1) / 2, (y2 - y1) / 2))
    puntos = (
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
        x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    )
    return lienzo.create_polygon(puntos, smooth=True, **opciones)


def redondear(imagen: Image.Image, radio: int, fondo: str) -> Image.Image:
    """Recorta las esquinas de una imagen y las rellena con el color de fondo."""
    mascara = Image.new("L", imagen.size, 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, *imagen.size), radius=radio, fill=255)
    resultado = Image.new("RGB", imagen.size, fondo)
    resultado.paste(imagen, (0, 0), mascara)
    return resultado


def fuente_pil(tamano: int, negrita: bool = False):
    """Fuente para dibujar sobre imágenes: la del sistema si existe, si no la de Pillow."""
    for nombre in (("segoeuib.ttf", "Arial Bold.ttf") if negrita else ("segoeui.ttf", "Arial.ttf")):
        try:
            return ImageFont.truetype(nombre, tamano)
        except OSError:
            continue
    return ImageFont.load_default(size=tamano)


class Tarjeta(tk.Canvas):
    """Panel con fondo redondeado; el contenido va en `interior`."""

    def __init__(self, padre, titulo: str | None = None, radio: int = 18, margen: int = 16,
                 relleno: str = PALETA["tarjeta"], fondo: str = PALETA["fondo"], letra=None):
        super().__init__(padre, bg=fondo, highlightthickness=0, bd=0)
        self._radio, self._margen, self._relleno = radio, margen, relleno
        self.interior = tk.Frame(self, bg=relleno)
        if titulo:
            tk.Label(
                self.interior, text=titulo.upper(), bg=relleno, fg=PALETA["tenue"], font=letra, anchor="w",
            ).pack(fill="x", pady=(0, 8))
        self._hueco = self.create_window(margen, margen, window=self.interior, anchor="nw")
        self.bind("<Configure>", self._redibujar)

    def ajustar(self) -> None:
        """Pide el tamaño justo para el contenido (después la rejilla puede agrandarla)."""
        self.interior.update_idletasks()
        self.configure(
            width=self.interior.winfo_reqwidth() + 2 * self._margen,
            height=self.interior.winfo_reqheight() + 2 * self._margen,
        )

    def _redibujar(self, evento) -> None:
        """Repinta el fondo y estira el contenido al tamaño de la tarjeta."""
        self.delete("fondo")
        rectangulo_redondeado(self, 1, 1, evento.width - 1, evento.height - 1, self._radio,
                              fill=self._relleno, outline=PALETA["borde"], tags="fondo")
        self.tag_lower("fondo")
        self.itemconfigure(self._hueco, width=evento.width - 2 * self._margen,
                           height=evento.height - 2 * self._margen)


class Boton(tk.Canvas):
    """Botón redondeado con cambio de color al pasar el ratón."""

    def __init__(self, padre, texto: str, comando=None, letra=None, alto: int = 40,
                 relleno: str = PALETA["acento"], encima: str = PALETA["acento_claro"],
                 tinta: str = "white", fondo: str = PALETA["tarjeta"]):
        super().__init__(padre, height=alto, bg=fondo, highlightthickness=0, bd=0, cursor="hand2")
        self._letra, self._alto, self._tinta, self._comando = letra, alto, tinta, comando
        self.poner(texto, relleno, encima)
        self.bind("<Enter>", lambda _e: self.itemconfigure(self._forma, fill=self._encima, outline=self._encima))
        self.bind("<Leave>", lambda _e: self.itemconfigure(self._forma, fill=self._relleno, outline=self._relleno))
        if comando is not None:
            self.bind("<ButtonRelease-1>", lambda _e: self._comando())

    def poner(self, texto: str, relleno: str, encima: str) -> None:
        """Cambia el texto y los colores del botón."""
        ancho = tkfont.Font(font=self._letra).measure(texto) + self._alto
        self._relleno, self._encima = relleno, encima
        self.delete("all")
        self.configure(width=ancho)
        self._forma = rectangulo_redondeado(self, 0, 0, ancho, self._alto, self._alto / 2, fill=relleno, outline=relleno)
        self.create_text(ancho / 2, self._alto / 2, text=texto, fill=self._tinta, font=self._letra)


class Pastilla(tk.Canvas):
    """Indicador redondeado con un punto de color y un texto, para el estado."""

    def __init__(self, padre, letra, fondo: str):
        super().__init__(padre, height=34, width=10, bg=fondo, highlightthickness=0, bd=0)
        self._letra = letra
        self.poner("Preparando...", PALETA["tenue"])

    def poner(self, texto: str, color: str) -> None:
        """Cambia el texto y el color del punto."""
        ancho = tkfont.Font(font=self._letra).measure(texto) + 50
        self.delete("all")
        self.configure(width=ancho)
        rectangulo_redondeado(self, 0, 0, ancho, 34, 17, fill=PALETA["elevado"], outline=PALETA["borde"])
        self.create_oval(14, 12, 24, 22, fill=color, outline=color)
        self.create_text(34, 17, text=texto, fill=PALETA["texto"], font=self._letra, anchor="w")


class FilaPrenda(tk.Frame):
    """Lo que ve la cámara en una zona: muestra de color, prenda y barra de confianza."""

    def __init__(self, padre, zona: str, umbral: float, letras: dict):
        super().__init__(padre, bg=PALETA["tarjeta"])
        self._umbral = umbral
        self._ultimo = None
        tk.Label(self, text=zona.upper(), width=7, anchor="w", bg=PALETA["tarjeta"], fg=PALETA["tenue"],
                 font=letras["mini"]).pack(side="left")
        self._muestra = tk.Canvas(self, width=22, height=22, bg=PALETA["tarjeta"], highlightthickness=0)
        self._muestra.pack(side="left", padx=(0, 10))
        self._nombre = tk.Label(self, anchor="w", width=24, bg=PALETA["tarjeta"], fg=PALETA["texto"],
                                font=letras["normal"])
        self._nombre.pack(side="left")
        self._porcentaje = tk.Label(self, width=5, anchor="e", bg=PALETA["tarjeta"], fg=PALETA["suave"],
                                    font=letras["normal_negrita"])
        self._porcentaje.pack(side="right")
        self._barra = tk.Canvas(self, height=8, bg=PALETA["tarjeta"], highlightthickness=0)
        self._barra.pack(side="left", fill="x", expand=True, padx=(4, 8))
        self._barra.bind("<Configure>", lambda _e: self._pintar(self._ultimo, forzar=True))
        self._pintar(None, forzar=True)

    def mostrar(self, obs: ObservacionVisual | None) -> None:
        """Actualiza la fila con la observación suavizada de su zona."""
        self._pintar(obs)

    def _pintar(self, obs: ObservacionVisual | None, forzar: bool = False) -> None:
        """Repinta solo si ha cambiado algo, porque se llama varias veces por segundo."""
        clave = (obs.tipo, obs.color, round(obs.confianza, 2)) if obs else None
        if clave == self._ultimo and not forzar:
            return
        self._ultimo = clave
        self._muestra.delete("all")
        self._barra.delete("all")
        ancho = self._barra.winfo_width()
        rectangulo_redondeado(self._barra, 0, 0, ancho, 8, 4, fill=PALETA["elevado"], outline=PALETA["elevado"])

        if obs is None:
            self._muestra.create_oval(3, 3, 19, 19, outline=PALETA["tenue"], dash=(2, 2))
            self._nombre.configure(text="no la veo", fg=PALETA["tenue"])
            self._porcentaje.configure(text="")
            return

        relleno = MUESTRAS.get(obs.color or "", PALETA["tenue"])
        self._muestra.create_oval(2, 2, 20, 20, fill=relleno, outline=PALETA["borde"], width=2)
        self._nombre.configure(text=describir(obs.tipo, obs.color), fg=PALETA["texto"])
        color = PALETA["bien"] if obs.confianza >= self._umbral else PALETA["duda"]
        self._porcentaje.configure(text=f"{obs.confianza:.0%}", fg=color)
        rectangulo_redondeado(self._barra, 0, 0, max(8, ancho * obs.confianza), 8, 4, fill=color, outline=color)

        # Marca del umbral a partir del cual no se pide confirmación
        x = ancho * self._umbral
        self._barra.create_line(x, 0, x, 8, fill=PALETA["texto"], width=2)


class Conversacion(tk.Frame):
    """Conversación en burbujas con desplazamiento por rueda del ratón."""

    def __init__(self, padre, letras: dict):
        super().__init__(padre, bg=PALETA["tarjeta"])
        self._letras = letras
        self._burbujas: list[tk.Label] = []
        self._lienzo = tk.Canvas(self, bg=PALETA["tarjeta"], highlightthickness=0, bd=0)
        self._lienzo.pack(fill="both", expand=True)
        self._interior = tk.Frame(self._lienzo, bg=PALETA["tarjeta"])
        self._hueco = self._lienzo.create_window(0, 0, window=self._interior, anchor="nw")
        self._interior.bind("<Configure>", lambda _e: self._lienzo.configure(scrollregion=self._lienzo.bbox("all")))
        self._lienzo.bind("<Configure>", self._ajustar_ancho)

        # La rueda solo desplaza la conversación mientras el ratón está encima
        self._lienzo.bind("<Enter>", lambda _e: self._lienzo.bind_all("<MouseWheel>", self._rueda))
        self._lienzo.bind("<Leave>", lambda _e: self._lienzo.unbind_all("<MouseWheel>"))

    def anadir(self, quien: str | None, texto: str, etiqueta: str) -> None:
        """Añade una burbuja: el asistente a la izquierda, el usuario a la derecha y los avisos en pequeño."""
        fila = tk.Frame(self._interior, bg=PALETA["tarjeta"])
        fila.pack(fill="x", padx=4, pady=3)
        ancho = self._ancho_burbuja()

        if etiqueta == "aviso" and quien is None:
            aviso = tk.Label(fila, text=texto, bg=PALETA["tarjeta"], fg=PALETA["tenue"], font=self._letras["mini"],
                             wraplength=ancho, justify="center")
            aviso.pack(anchor="center", pady=1)
            self._burbujas.append(aviso)
        else:
            usuario = etiqueta == "usuario"
            relleno = {"usuario": PALETA["acento"], "asistente": PALETA["elevado"]}.get(etiqueta, PALETA["mal"])
            lado = "e" if usuario else "w"
            tk.Label(fila, text=quien or "", bg=PALETA["tarjeta"], fg=PALETA["acento_claro"] if usuario else PALETA["coral"],
                     font=self._letras["mini_negrita"]).pack(anchor=lado, padx=6)
            burbuja = tk.Label(fila, text=texto, bg=relleno, fg="white" if usuario else PALETA["texto"],
                               font=self._letras["normal"], wraplength=ancho, justify="left", padx=14, pady=9)
            burbuja.pack(anchor=lado)
            self._burbujas.append(burbuja)

        # Siempre se ve el último mensaje
        self._interior.update_idletasks()
        self._lienzo.configure(scrollregion=self._lienzo.bbox("all"))
        self._lienzo.yview_moveto(1.0)

    def _ancho_burbuja(self) -> int:
        """Ancho máximo del texto de una burbuja: tres cuartos de la conversación."""
        return max(240, int(self._lienzo.winfo_width() * 0.75))

    def _ajustar_ancho(self, evento) -> None:
        """Al cambiar el tamaño, las burbujas se reajustan al nuevo ancho."""
        self._lienzo.itemconfigure(self._hueco, width=evento.width)
        ancho = self._ancho_burbuja()
        for burbuja in self._burbujas:
            burbuja.configure(wraplength=ancho)

    def _rueda(self, evento) -> None:
        """Desplaza la conversación con la rueda (Windows da saltos de 120, macOS de 1)."""
        paso = -evento.delta // 120 if abs(evento.delta) >= 120 else -evento.delta
        self._lienzo.yview_scroll(paso, "units")


class Ventana:
    def __init__(
        self,
        vision,
        carpeta_imagenes: Path | None = None,
        motor_tts=None,
        umbral_confirmacion: float = 0.6,
        push_to_talk: bool = False,
        escucha_automatica: bool = False,
    ):
        """Crea la ventana; el diálogo empieza con `ejecutar`."""
        self._vision = vision
        self._carpeta = carpeta_imagenes
        self._tts = motor_tts
        self._umbral = umbral_confirmacion
        self._push_to_talk = push_to_talk and not escucha_automatica
        self._automatica = escucha_automatica

        # Comunicación entre hilos: tareas para la ventana y eventos del usuario para el diálogo
        self._tareas: queue.Queue = queue.Queue()
        self._eventos: queue.Queue = queue.Queue()
        self._soltado = threading.Event()
        # Con la escucha automática el micrófono se puede pausar para hablar con otras personas
        self._microfono = threading.Event()
        self._microfono.set()
        # Cómo llegó la última frase (voz, escrito o atajo), para el registro de la prueba con usuarios
        self.ultima_entrada: str | None = None
        self._hilo: threading.Thread | None = None
        self._cerrando = False

        self._raiz = tk.Tk()
        self._raiz.title("Asistente de armario")
        self._raiz.configure(bg=PALETA["fondo"])
        self._raiz.minsize(1100, 720)
        self._raiz.protocol("WM_DELETE_WINDOW", self._cerrar)
        self._maximizar()

        # La cámara ocupa lo que deja libre el resto de la ventana en la altura de la pantalla
        libre = self._raiz.winfo_screenheight() - 520
        self._alto_camara = max(ALTO_CAMARA_MIN, min(ALTO_CAMARA_MAX, libre))
        self._ancho_camara = self._alto_camara * 4 // 3
        self._barra_titulo_oscura()
        self._letras = self._crear_letras()
        self._letra_imagen = fuente_pil(20)
        self._letra_caja = fuente_pil(15, negrita=True)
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
        """Información secundaria en pequeño."""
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
        if self._automatica and not solo_texto and not self._microfono.is_set():
            ayuda = "Micrófono en pausa: escribe o actívalo"
        elif self._automatica and not solo_texto:
            ayuda = "Te escucho: habla cuando quieras"
        elif solo_texto or not self._push_to_talk:
            ayuda = "Escribe tu respuesta y pulsa Enter"
        else:
            ayuda = "Mantén pulsado Hablar o escribe"
        self._en_ventana(self._poner_estado, ayuda)

        while True:
            tipo, dato = self._eventos.get()
            if tipo == "texto" or not solo_texto:
                return tipo, dato

    def leer_texto(self, _prompt: str = "") -> str:
        """Respaldo por teclado cuando la voz falla varias veces."""
        return self.esperar_evento(solo_texto=True)[1] or ""

    def microfono_activo(self) -> bool:
        """Indica si la escucha automática está activada o en pausa."""
        return self._microfono.is_set()

    def notificar(self, tipo: str, dato=None) -> None:
        """Entrega al diálogo un evento producido fuera de la ventana (una frase grabada)."""
        self._eventos.put((tipo, dato))

    def estado(self, texto: str) -> None:
        """Cambia el indicador de estado desde otro hilo."""
        self._en_ventana(self._poner_estado, texto)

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
                self._en_ventana(self._anadir, "Error", str(e), "error")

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
            self._poner_estado("Conversación terminada")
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

    def _maximizar(self) -> None:
        """Abre la ventana ocupando la pantalla (en Windows maximizada, en el resto a tamaño fijo)."""
        try:
            self._raiz.state("zoomed")
        except tk.TclError:
            self._raiz.geometry("1280x820")

    def _barra_titulo_oscura(self) -> None:
        """En Windows 11 pide la barra de título oscura, a juego con la ventana."""
        if sys.platform != "win32":
            return
        try:
            import ctypes

            self._raiz.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self._raiz.winfo_id())
            valor = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(valor), ctypes.sizeof(valor))
        except Exception:
            pass

    def _crear_letras(self) -> dict:
        """Tipografías de la ventana con la primera fuente disponible del sistema."""
        disponibles = set(tkfont.families(self._raiz))
        familia = next((f for f in FUENTES if f in disponibles), "TkDefaultFont")
        return {
            "titulo": (familia, 17, "bold"),
            "subtitulo": (familia, 10),
            "grande": (familia, 17, "bold"),
            "normal": (familia, 11),
            "normal_negrita": (familia, 11, "bold"),
            "mini": (familia, 9),
            "mini_negrita": (familia, 9, "bold"),
            "boton": (familia, 11, "bold"),
            "entrada": (familia, 12),
        }

    def _construir(self) -> None:
        """Coloca la cabecera, la cámara, la sugerencia, la conversación y la barra de entrada."""
        raiz, letras = self._raiz, self._letras
        raiz.columnconfigure(0, weight=0)
        raiz.columnconfigure(1, weight=1)
        raiz.rowconfigure(2, weight=1)

        self._construir_cabecera().grid(row=0, column=0, columnspan=2, sticky="ew")

        # Columna izquierda: cámara y una fila por zona
        camara = Tarjeta(raiz, "Lo que veo", letra=letras["mini_negrita"])
        camara.grid(row=1, column=0, rowspan=2, sticky="nsew", padx=(20, 10), pady=(16, 10))
        self._imagen_camara = ImageTk.PhotoImage(self._aviso_camara("Preparando la cámara..."))
        self._camara = tk.Label(camara.interior, image=self._imagen_camara, bg=PALETA["tarjeta"], bd=0)
        self._camara.pack()
        self._filas = {
            Zona.SUPERIOR: FilaPrenda(camara.interior, "Arriba", self._umbral, letras),
            Zona.INFERIOR: FilaPrenda(camara.interior, "Abajo", self._umbral, letras),
        }
        self._filas[Zona.SUPERIOR].pack(fill="x", pady=(14, 6))
        self._filas[Zona.INFERIOR].pack(fill="x")
        self._construir_leyenda(camara.interior).pack(fill="x", pady=(16, 0))
        camara.ajustar()

        # Columna derecha: sugerencia arriba y conversación debajo
        sugerencia = Tarjeta(raiz, "Te sugiero", letra=letras["mini_negrita"])
        sugerencia.grid(row=1, column=1, sticky="nsew", padx=(10, 20), pady=(16, 10))
        self._construir_sugerencia(sugerencia.interior)
        sugerencia.ajustar()

        conversacion = Tarjeta(raiz, "Conversación", letra=letras["mini_negrita"])
        conversacion.grid(row=2, column=1, sticky="nsew", padx=(10, 20), pady=(0, 10))
        self._conversacion = Conversacion(conversacion.interior, letras)
        self._conversacion.pack(fill="both", expand=True)

        self._construir_entrada().grid(row=3, column=0, columnspan=2, sticky="ew", padx=20, pady=(0, 18))

    def _construir_cabecera(self) -> tk.Frame:
        """Logotipo, título y el indicador de estado a la derecha."""
        cabecera = tk.Frame(self._raiz, bg=PALETA["cabecera"], height=72)
        logo = tk.Canvas(cabecera, width=44, height=44, bg=PALETA["cabecera"], highlightthickness=0)
        logo.pack(side="left", padx=(20, 12), pady=14)
        rectangulo_redondeado(logo, 0, 0, 44, 44, 14, fill=PALETA["acento"], outline=PALETA["acento"])
        self._dibujar_percha(logo, 22, 23, 15, "white", 2)

        textos = tk.Frame(cabecera, bg=PALETA["cabecera"])
        textos.pack(side="left")
        tk.Label(textos, text="Asistente de armario", bg=PALETA["cabecera"], fg=PALETA["texto"],
                 font=self._letras["titulo"]).pack(anchor="w")
        tk.Label(textos, text="Visión y voz en local · ninguna imagen sale del ordenador", bg=PALETA["cabecera"],
                 fg=PALETA["tenue"], font=self._letras["subtitulo"]).pack(anchor="w")

        self._estado = Pastilla(cabecera, self._letras["normal"], PALETA["cabecera"])
        self._estado.pack(side="right", padx=20)
        return cabecera

    def _construir_leyenda(self, padre: tk.Frame) -> tk.Frame:
        """Explica los colores de las cajas y la marca de las barras de confianza."""
        leyenda = tk.Frame(padre, bg=PALETA["tarjeta"])
        for color, texto in (
            (PALETA["bien"], "Lo veo claro"),
            (PALETA["duda"], "No estoy seguro: te lo preguntaré"),
            (PALETA["texto"], "La marca de la barra es el umbral de confirmación"),
        ):
            punto = tk.Canvas(leyenda, width=10, height=10, bg=PALETA["tarjeta"], highlightthickness=0)
            punto.create_oval(1, 1, 9, 9, fill=color, outline=color)
            punto.pack(side="left", padx=(0, 6))
            tk.Label(leyenda, text=texto, bg=PALETA["tarjeta"], fg=PALETA["tenue"],
                     font=self._letras["mini"]).pack(side="left", padx=(0, 16))
        return leyenda

    def _construir_sugerencia(self, padre: tk.Frame) -> None:
        """Foto de la prenda a la izquierda y nombre, etiquetas y motivo a la derecha."""
        fila = tk.Frame(padre, bg=PALETA["tarjeta"])
        fila.pack(fill="both", expand=True)
        self._foto = tk.Label(fila, bg=PALETA["tarjeta"], bd=0)
        self._foto.pack(side="left", anchor="n")
        self._pintar_foto(self._vacia())

        textos = tk.Frame(fila, bg=PALETA["tarjeta"])
        textos.pack(side="left", fill="both", expand=True, padx=(18, 0))
        self._titulo = tk.Label(textos, text="Todavía nada", anchor="w", justify="left", bg=PALETA["tarjeta"],
                                fg=PALETA["texto"], font=self._letras["grande"], wraplength=280)
        self._titulo.pack(fill="x")
        self._etiquetas = tk.Frame(textos, bg=PALETA["tarjeta"])
        self._etiquetas.pack(fill="x", pady=(8, 10))
        self._detalle = tk.Label(textos, text="Pídeme algo que combine con lo que llevas y te enseñaré una prenda de tu armario.",
                                 anchor="nw", justify="left", bg=PALETA["tarjeta"], fg=PALETA["suave"],
                                 font=self._letras["normal"], wraplength=280)
        self._detalle.pack(fill="x")
        self._relajadas = tk.Label(textos, text="", anchor="nw", justify="left", bg=PALETA["tarjeta"],
                                   fg=PALETA["duda"], font=self._letras["mini"], wraplength=280)
        self._relajadas.pack(fill="x", pady=(8, 0))

        # El texto se reparte el ancho que deja la foto
        textos.bind("<Configure>", lambda e: [
            etiqueta.configure(wraplength=max(120, e.width - 8))
            for etiqueta in (self._titulo, self._detalle, self._relajadas)
        ])

    def _construir_entrada(self) -> tk.Frame:
        """Atajos con frases típicas, caja de texto y botones."""
        barra = Tarjeta(self._raiz, margen=14)
        interior = barra.interior

        atajos = tk.Frame(interior, bg=PALETA["tarjeta"])
        atajos.pack(fill="x", pady=(0, 10))
        tk.Label(atajos, text="PRUEBA A DECIR", bg=PALETA["tarjeta"], fg=PALETA["tenue"],
                 font=self._letras["mini_negrita"]).pack(side="left", padx=(4, 10))
        for frase in ATAJOS:
            Boton(atajos, frase, lambda f=frase: self._enviar_texto(f, "atajo"), letra=self._letras["mini_negrita"], alto=30,
                  relleno=PALETA["elevado"], encima=PALETA["borde"], tinta=PALETA["texto"]).pack(side="left", padx=4)

        fila = tk.Frame(interior, bg=PALETA["tarjeta"])
        fila.pack(fill="x")
        caja = Tarjeta(fila, radio=22, margen=10, relleno=PALETA["elevado"], fondo=PALETA["tarjeta"])
        caja.pack(side="left", fill="x", expand=True)
        self._entrada = tk.Entry(
            caja.interior, font=self._letras["entrada"], relief="flat", bd=0, bg=PALETA["elevado"],
            fg=PALETA["texto"], insertbackground=PALETA["texto"], highlightthickness=0,
        )
        self._entrada.pack(fill="x", padx=8, ipady=4)
        self._entrada.bind("<Return>", self._enviar)
        self._entrada.bind("<KeyRelease>", lambda _e: self._mostrar_pista())

        # Texto de ayuda encima de la caja mientras está vacía
        texto_pista = "Habla cuando quieras o escribe aquí y pulsa Enter" if self._automatica else "Escribe aquí y pulsa Enter"
        self._pista = tk.Label(caja.interior, text=texto_pista, bg=PALETA["elevado"], fg=PALETA["tenue"],
                               font=self._letras["entrada"], cursor="xterm")
        self._pista.bind("<Button-1>", lambda _e: self._entrada.focus_set())
        self._mostrar_pista()
        caja.ajustar()

        Boton(fila, "Enviar", self._enviar, letra=self._letras["boton"], alto=46).pack(side="left", padx=(12, 0))
        if self._automatica:
            self._boton_micro = Boton(fila, "Pausar micro", self._alternar_microfono, letra=self._letras["boton"],
                                      alto=46, relleno=PALETA["elevado"], encima=PALETA["borde"])
            self._boton_micro.pack(side="left", padx=(10, 0))
        if self._push_to_talk:
            hablar = Boton(fila, "Mantén para hablar", letra=self._letras["boton"], alto=46,
                           relleno=PALETA["coral"], encima="#ffa585")
            hablar.pack(side="left", padx=(10, 0))
            hablar.bind("<ButtonPress-1>", self._pulsar)
            hablar.bind("<ButtonRelease-1>", self._soltar)
        barra.ajustar()
        return barra

    # Acciones del usuario (hilo de la ventana)

    def _enviar(self, _evento=None) -> None:
        """Manda al diálogo lo escrito en la caja de texto."""
        texto = self._entrada.get().strip()
        if texto:
            self._entrada.delete(0, "end")
            self._mostrar_pista()
            self._enviar_texto(texto)

    def _mostrar_pista(self) -> None:
        """Enseña el texto de ayuda solo cuando la caja está vacía."""
        if self._entrada.get():
            self._pista.place_forget()
        else:
            self._pista.place(x=10, rely=0.5, anchor="w")

    def _enviar_texto(self, texto: str, entrada: str = "escrito") -> None:
        """Manda una frase al diálogo como si se hubiera escrito."""
        self.ultima_entrada = entrada
        self._anadir("Tú", texto, "usuario")
        self._eventos.put(("texto", texto))

    def _alternar_microfono(self) -> None:
        """Pausa o reanuda la escucha automática; el diálogo se entera con un evento."""
        if self._microfono.is_set():
            self._microfono.clear()
            self._boton_micro.poner("Activar micro", PALETA["coral"], "#ffa585")
        else:
            self._microfono.set()
            self._boton_micro.poner("Pausar micro", PALETA["elevado"], PALETA["borde"])
        self._eventos.put(("pausa", None))

    def _pulsar(self, _evento=None) -> None:
        """Empieza a grabar mientras el botón siga pulsado."""
        self._soltado.clear()
        self._eventos.put(("hablar", None))
        self._poner_estado("Escuchando... suelta al terminar")

    def _soltar(self, _evento=None) -> None:
        """Termina la grabación."""
        self._soltado.set()
        self._poner_estado("Transcribiendo...")

    # Pintado (hilo de la ventana)

    def _anadir(self, quien: str | None, texto: str, etiqueta: str) -> None:
        """Añade un mensaje a la conversación."""
        self._conversacion.anadir(quien, texto, etiqueta)

    def _poner_estado(self, texto: str) -> None:
        """Indicador de la cabecera, con un color según lo que esté haciendo el asistente."""
        minusculas = texto.lower()
        if "te oigo" in minusculas or "escuchando" in minusculas:
            color = PALETA["coral"]
        elif "transcrib" in minusculas:
            color = PALETA["duda"]
        elif "escucho" in minusculas:
            color = PALETA["bien"]
        elif "terminada" in minusculas or "pausa" in minusculas:
            color = PALETA["tenue"]
        else:
            color = PALETA["acento"]
        self._estado.poner(texto.rstrip("."), color)

    def _refrescar_camara(self) -> None:
        """Pinta el último fotograma con las detecciones y las observaciones de cada zona."""
        fotograma, lecturas = None, []
        if hasattr(self._vision, "ultimo_fotograma"):
            fotograma, lecturas = self._vision.ultimo_fotograma()

        if fotograma is not None:
            imagen = self._fotograma_con_cajas(fotograma, lecturas)
        elif hasattr(self._vision, "ultimo_fotograma"):
            imagen = self._aviso_camara("Abriendo la cámara...")
        else:
            imagen = self._aviso_camara("Cámara simulada")

        self._imagen_camara = ImageTk.PhotoImage(imagen)
        self._camara.configure(image=self._imagen_camara)
        for zona, fila in self._filas.items():
            fila.mostrar(self._vision.observacion_actual(zona))

        if not self._cerrando:
            self._raiz.after(66, self._refrescar_camara)

    def _fotograma_con_cajas(self, fotograma, lecturas) -> Image.Image:
        """Fotograma en espejo con una caja por cada prenda detectada."""
        import cv2

        original = Image.fromarray(cv2.cvtColor(fotograma, cv2.COLOR_BGR2RGB))
        imagen = ImageOps.contain(ImageOps.mirror(original), (self._ancho_camara, self._alto_camara))
        escala = imagen.width / original.width
        dibujo = ImageDraw.Draw(imagen)
        for lectura in lecturas:
            if lectura.caja is not None:
                self._pintar_caja(dibujo, lectura, escala, imagen.width)
        imagen = ImageOps.pad(imagen, (self._ancho_camara, self._alto_camara), color=PALETA["vacio"])
        return redondear(imagen, 14, PALETA["tarjeta"])

    def _pintar_caja(self, dibujo, lectura, escala: float, ancho: int) -> None:
        """Caja y etiqueta de una prenda, escaladas y reflejadas como la imagen en espejo."""
        x1, y1, x2, y2 = (round(v * escala) for v in lectura.caja)
        caja = (ancho - x2, y1, ancho - x1, y2)
        color = PALETA["bien"] if lectura.confianza >= self._umbral else PALETA["duda"]
        dibujo.rounded_rectangle(caja, radius=12, outline=color, width=3)

        # Etiqueta encima de la caja, o dentro si no cabe arriba
        etiqueta = f"{describir(lectura.tipo, lectura.color)}  {lectura.confianza:.0%}"
        _, _, largo, alto = dibujo.textbbox((0, 0), etiqueta, font=self._letra_caja)
        largo, alto = largo + 20, alto + 12
        x = max(0, min(caja[0], ancho - largo))
        y = caja[1] - alto - 4 if caja[1] >= alto + 4 else caja[1] + 4
        dibujo.rounded_rectangle((x, y, x + largo, y + alto), radius=alto // 2, fill=color)
        dibujo.text((x + 10, y + 4), etiqueta, fill="#10131a", font=self._letra_caja)

    def _aviso_camara(self, texto: str) -> Image.Image:
        """Recuadro oscuro con un icono de cámara y un mensaje cuando no hay imagen."""
        imagen = Image.new("RGB", (self._ancho_camara, self._alto_camara), PALETA["vacio"])
        dibujo = ImageDraw.Draw(imagen)
        cx, cy = self._ancho_camara // 2, self._alto_camara // 2 - 24
        dibujo.rounded_rectangle((cx - 38, cy - 24, cx + 38, cy + 26), radius=10, outline=PALETA["tenue"], width=3)
        dibujo.ellipse((cx - 14, cy - 12, cx + 14, cy + 16), outline=PALETA["tenue"], width=3)
        dibujo.rectangle((cx - 16, cy - 32, cx + 4, cy - 24), fill=PALETA["tenue"])
        dibujo.text((cx, cy + 60), texto, fill=PALETA["suave"], font=self._letra_imagen, anchor="mm")
        return redondear(imagen, 14, PALETA["tarjeta"])

    def _pintar_sugerencia(self, sugerencia: Sugerencia) -> None:
        """Foto, nombre, etiquetas y motivo de la prenda sugerida."""
        prenda = sugerencia.prenda
        self._pintar_foto(self._foto_prenda(prenda))
        self._titulo.configure(text=describir(prenda.tipo, prenda.color).capitalize())

        for hijo in self._etiquetas.winfo_children():
            hijo.destroy()
        estilo = COLOR_ESTILO.get(prenda.formalidad, PALETA["acento"])
        for texto, relleno, tinta in (
            (f"Estilo {NOMBRES_FORMALIDAD[prenda.formalidad]}", estilo, "#10131a"),
            (prenda.color or "sin color", MUESTRAS.get(prenda.color or "", PALETA["elevado"]), None),
            (prenda.id, PALETA["elevado"], PALETA["suave"]),
        ):
            Boton(self._etiquetas, texto, letra=self._letras["mini_negrita"], alto=26, relleno=relleno, encima=relleno,
                  tinta=tinta or self._tinta_sobre(relleno)).pack(side="left", padx=(0, 6))

        self._detalle.configure(text=sugerencia.motivo, fg=PALETA["texto"])
        relajadas = sugerencia.restricciones_relajadas
        self._relajadas.configure(
            text="No había ninguna que cumpliera todo: he dejado de lado " + " y ".join(relajadas) + "." if relajadas else ""
        )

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
                        foto = ImageOps.fit(foto, (LADO_FOTO, LADO_FOTO), centering=(0.5, 0.4))
                        return redondear(foto, 16, PALETA["tarjeta"])
                except OSError as e:
                    log.warning("No se puede abrir %s (%s)", ruta, e)
        return self._muestra(prenda.color, "sin foto")

    def _vacia(self) -> Image.Image:
        """Hueco de la foto antes de la primera sugerencia, con una percha dibujada."""
        imagen = Image.new("RGB", (LADO_FOTO, LADO_FOTO), PALETA["vacio"])
        dibujo = ImageDraw.Draw(imagen)
        c, r = LADO_FOTO // 2, LADO_FOTO // 4
        dibujo.arc((c - 12, c - r - 26, c + 12, c - r - 2), 180, 90, fill=PALETA["tenue"], width=4)
        dibujo.line((c, c - r - 2, c - r - 20, c + 12, c + r + 20, c + 12, c, c - r - 2), fill=PALETA["tenue"], width=4, joint="curve")
        return redondear(imagen, 16, PALETA["tarjeta"])

    def _muestra(self, color: str | None, texto: str) -> Image.Image:
        """Cuadrado con el color de la prenda y un texto."""
        relleno = MUESTRAS.get(color or "", PALETA["vacio"])
        imagen = Image.new("RGB", (LADO_FOTO, LADO_FOTO), relleno)
        ImageDraw.Draw(imagen).text((LADO_FOTO // 2, LADO_FOTO // 2), texto, fill=self._tinta_sobre(relleno),
                                    font=self._letra_imagen, anchor="mm")
        return redondear(imagen, 16, PALETA["tarjeta"])

    @staticmethod
    def _tinta_sobre(relleno: str) -> str:
        """Texto claro sobre colores oscuros y oscuro sobre claros."""
        r, g, b = Image.new("RGB", (1, 1), relleno).getpixel((0, 0))
        return "white" if r * 0.299 + g * 0.587 + b * 0.114 < 150 else "#10131a"

    @staticmethod
    def _dibujar_percha(lienzo: tk.Canvas, cx: int, cy: int, r: int, color: str, grosor: int) -> None:
        """Percha sencilla para el logotipo."""
        lienzo.create_arc(cx - 4, cy - r + 1, cx + 4, cy - r + 9, start=180, extent=-270, style="arc",
                          outline=color, width=grosor)
        lienzo.create_line(cx, cy - r + 9, cx - r, cy + r / 2, cx + r, cy + r / 2, cx, cy - r + 9,
                           fill=color, width=grosor, joinstyle="round")


class VozVentana:
    def __init__(self, ventana: Ventana, whisper=None):
        """Entrada del usuario desde la ventana: lo que escribe o lo que dice con el botón."""
        self._ventana = ventana
        self._whisper = whisper

    def escuchar(self) -> str | None:
        """Espera a que el usuario escriba o hable y devuelve el texto."""
        if self._whisper is not None and self._whisper.automatica:
            return self._escuchar_automatico()

        tipo, texto = self._ventana.esperar_evento()
        if tipo == "texto":
            return texto
        if self._whisper is None:
            return None

        # Mantener pulsado para hablar: se graba hasta soltar el botón
        audio = self._whisper.grabar(self._ventana.esperar_soltar)
        texto = self._whisper.transcribir(audio) if audio is not None else None
        self._ventana.ultima_entrada = "voz"
        self._ventana.mostrar_usuario(texto or "(no te he oído)")
        return texto

    def _escuchar_automatico(self) -> str | None:
        """Escucha hasta tener una frase con texto o algo escrito; el ruido sin palabras se ignora."""
        while True:
            tipo, dato = self._esperar_frase()
            if tipo == "texto":
                return dato
            if tipo != "audio":
                continue
            self._ventana.estado("Transcribiendo...")
            texto = self._whisper.transcribir(dato)
            if texto:
                self._ventana.ultima_entrada = "voz"
                self._ventana.mostrar_usuario(texto)
                return texto

    def _esperar_frase(self) -> tuple[str, object]:
        """Escucha el micrófono en segundo plano mientras se espera también texto escrito."""
        # Con el micrófono en pausa solo se espera texto o que se vuelva a activar
        if not self._ventana.microfono_activo():
            return self._ventana.esperar_evento()

        parar = threading.Event()
        self._ventana.estado("Te escucho: habla cuando quieras")

        def grabar():
            """Hilo de escucha: entrega la frase al diálogo si nadie ha escrito antes."""
            try:
                audio = self._whisper.grabar_frase(parar, lambda: self._ventana.estado("Te oigo..."))
            except Exception as e:
                log.warning("Fallo del micrófono: %s", e)
                audio = None
            if audio is not None and not parar.is_set():
                self._ventana.notificar("audio", audio)

        hilo = threading.Thread(target=grabar, name="microfono", daemon=True)
        hilo.start()
        tipo, dato = self._ventana.esperar_evento()
        parar.set()
        hilo.join(timeout=1)
        return tipo, dato
