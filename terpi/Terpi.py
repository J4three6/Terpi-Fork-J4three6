import time

_inicio_arranque = time.perf_counter()

import tkinter as tk
from tkinter import ttk, colorchooser, filedialog
import json
import queue
import sys
import subprocess
import os
import logging
import threading
import concurrent.futures
from functools import lru_cache
import traceback
import onnxruntime as ort
import numpy as np
import pyaudiowpatch as pyaudio
import tkinter.font as tkfont
from collections import deque
from colorsys import hls_to_rgb, rgb_to_hls
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

import psutil
from ctypes import wintypes
from vosk import Model, KaldiRecognizer, SpkModel

try:
    from vosk import EndpointerMode
    _ENDPOINTER_DISPONIBLE = True
except ImportError:
    _ENDPOINTER_DISPONIBLE = False
    EndpointerMode = None

# ---------------------------------------------------------------------------
# Optimización de CTranslate2 (motor de Argos)
# ---------------------------------------------------------------------------
os.environ.setdefault("ARGOS_DEVICE_TYPE", "cpu")
os.environ.setdefault("ARGOS_INTRA_THREADS", "2")
os.environ.setdefault("ARGOS_INTER_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("CT2_FORCE_CPU_ISA", "AVX2")

import argostranslate.package
import argostranslate.translate
from punctuators.models import PunctCapSegModelONNX

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger(__name__)
logging.getLogger("argostranslate").setLevel(logging.WARNING)

# ---------------------------------------------------------------------------
# Clase para SileroVAD
# ---------------------------------------------------------------------------

class SileroVAD:
    def __init__(self, ruta_modelo, sample_rate=16000):
        if sample_rate != 16000:
            raise ValueError("Silero VAD (v5) solo soporta 16kHz.")
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = HILOS_SILERO_ONNX
        opts.log_severity_level = 3
        self._session = ort.InferenceSession(
            ruta_modelo,
            providers=["CPUExecutionProvider"],
            sess_options=opts
        )
        self._sample_rate = np.array(sample_rate, dtype=np.int64)
        self._chunk_size = 512
        self._context_size = 64
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self._context_size), dtype=np.float32)

    def reset(self):
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self._context_size), dtype=np.float32)

    def process(self, audio_int16):
        if len(audio_int16) != self._chunk_size:
            raise ValueError(f"Se esperaban {self._chunk_size} muestras.")
        audio_f32 = audio_int16.astype(np.float32) / 32768.0
        audio_f32 = audio_f32.reshape(1, -1)
        input_with_context = np.concatenate([self._context, audio_f32], axis=1)
        self._context = audio_f32[:, -self._context_size:]
        output, self._state = self._session.run(
            None,
            {"input": input_with_context, "sr": self._sample_rate, "state": self._state}
        )
        return float(output[0][0])

# ---------------------------------------------------------------------------
# Manejo de excepciones fatales
# ---------------------------------------------------------------------------
def _manejar_excepcion_fatal(tipo, valor, tb):
    traceback.print_exception(tipo, valor, tb)
    print()
    print("=" * 60)
    print("Ami encontró un error y se cerrará.")
    print("Copia el mensaje de arriba y compártelo en el grupo.")
    print("=" * 60)
    try:
        input("Pulsa Enter para cerrar...")
    except Exception:
        pass

sys.excepthook = _manejar_excepcion_fatal


# ---------------------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------------------
if getattr(sys, "frozen", False):
    CARPETA_PROGRAMA = os.path.dirname(sys.executable)
else:
    CARPETA_PROGRAMA = os.path.dirname(os.path.abspath(__file__))

# El lanzador ejecuta Python en modo aislado. Solo añadimos la carpeta del programa.
sys.path.insert(0, CARPETA_PROGRAMA)
import terpi_subtitulos

MODELO_ES = os.path.join(CARPETA_PROGRAMA, "vosk-model-es-0.42")
MODELO_EN = os.path.join(CARPETA_PROGRAMA, "vosk-model-en-us-0.22")
CARPETA_TRADUCCIONES = os.path.join(CARPETA_PROGRAMA, "translate models")

RUTA_APPDATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Terpi")
RUTA_CONFIG = os.path.join(RUTA_APPDATA, "config.json")


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
MAX_COLA_AUDIO = 100
IDIOMA = "INGLÉS"
TRADUCCION_ACTIVA = True
PUNTUACION_ACTIVA = True
DEBUG_TEXTO = False
CONFIANZA_MINIMA = 0.3
PALABRAS_VACIAS = {"the", "a", "an", "of", "to", "in", "at", "on",
                  "el", "la", "los", "las", "un", "una", "de", "en"}
BLOQUES_POR_CICLO = 5
TICK_PROCESAR_MS = 10
TICK_WATCHDOG_MS = 2000
TICK_BUFFER_MS = 100
TIMEOUT_STREAM_SEG = 5
CODIGO_ARGOS = {"INGLÉS": "en", "ESPAÑOL": "es"}
CACHE_TRADUCCIONES = 3000
MIN_PALABRAS_PUNTUAR = 4
HILOS_PROCESAMIENTO = 2
HILOS_CLASIFICACION = 1
HILOS_VOXLINGUA_ONNX = 2
HILOS_SILERO_ONNX = 1
VL_BUFFER_SEG = 2.0
VL_MIN_AUDIO_SEG = 2.0
VL_INTERVALO_SEG = 0.75
VL_CONFIANZA_MINIMA = 0.65
VL_CONFIANZA_ALTA = 0.85
VL_VOZ_NUEVA_SEG = 0.5

BUFFER_RECUPERACION_SEG = 8.0
PAUSA_PARA_REVISAR_IDIOMA_SEG = 0.5

HOTKEY_ID = 1
ATAJOS_FUNCION = tuple(f"F{i}" for i in range(1, 13))
ACCIONES_ATAJO = {
    "unica": "Vista única", "dividida": "Vista dividida", "separadas": "Vistas separadas",
    "limpiar": "Limpiar", "fuente": "Refrescar fuentes", "traduccion": "Traducción",
    "puntuacion": "Puntuación", "idioma": "Cambiar idioma", "recursos": "Recursos",
    "cerrar": "Cerrar Terpi", "bordes": "Sin bordes", "motor": "Cambiar motor",
}
ATAJOS_PREDETERMINADOS = dict(zip(ATAJOS_FUNCION, ACCIONES_ATAJO))
WM_HOTKEY =0x0312
WM_QUIT = 0x0012
MOD_NOREPEAT = 0x4000

VERSION_TERPI = "1.2.0-j4three6.5"
LICENCIA_TERPI = "GPL-3.0"

URL_GITHUB = "https://github.com/fizzyrox00-art/transcriptor-for-terps"
URL_GITHUB_ISSUES = "https://github.com/fizzyrox00-art/transcriptor-for-terps/issues"
URL_FACEBOOK = "https://www.facebook.com/santiago.cachocordova.3"
EMAIL_CONTACTO = "elvientoazul@outlook.com"

URL_PAYPAL = "https://www.paypal.com/donate/?hosted_button_id=EJE43CLNFE6Q6"
CLABE_DONACIONES = "722969010149372781"
BENEFICIARIO = "Ivan Santiago Cacho Cordova"

TEMAS_PREDEFINIDOS = {
    "Terpi Original": {
        "fondo_ventana": "#000000",
        "fondo_texto": "#1E1E1E",
        "color_parcial": "#B8B8B8",
        "color_ingles": "#a5d7f2",
        "color_español": "#f2b27a",
        "color_traduccion": "#999999",
        "fuente_texto": "Merriweather",
        "fuente_ui": "Jost",
        "color_boton": "#2A2A2A",
        "color_boton_fg": "#E0E0E0",
        "color_boton_active": "#3A3A3A",
        "tamaño_ui": 11,
    },
    "☀ Bubblegum": {
        "fondo_ventana": "#ffabcc",
        "fondo_texto": "#ffebf0",
        "color_parcial": "#5E5E5E",
        "color_ingles": "#008b8b",
        "color_español": "#4b0082",
        "color_traduccion": "#8B5A7A",
        "fuente_texto": "Comic Sans MS",
        "fuente_ui": "Segoe UI",
        "color_boton": "#f589a7",
        "color_boton_fg": "#2e0308",
        "color_boton_active": "#e37f9b",
        "tamaño_ui": 11,
    },
    "☀ Profesional": {
        "fondo_ventana": "#4e2a1b",
        "fondo_texto": "#ce8757",
        "color_parcial": "#5A3A2A",
        "color_ingles": "#000080",
        "color_español": "#cc0000",
        "color_traduccion": "#5A3A2A",
        "fuente_texto": "Georgia",
        "fuente_ui": "Segoe UI",
        "color_boton": "#402114",
        "color_boton_fg": "#f4ecd8",
        "color_boton_active": "#361f10",
        "tamaño_ui": 11,
    },
    "☀ Ocean": {
        "fondo_ventana": "#0b2e59",
        "fondo_texto": "#a8d8d8",
        "color_parcial": "#1A4A5A",
        "color_ingles": "#3a8756",
        "color_español": "#293d85",
        "color_traduccion": "#1A4A5A",
        "fuente_texto": "Consolas",
        "fuente_ui": "Segoe UI",
        "color_boton": "#1b5a8a",
        "color_boton_fg": "#ffffff",
        "color_boton_active": "#2470a8",
        "tamaño_ui": 11,
    },
    "☀ TerpiAmiga": {
        "fondo_ventana": "#0055AA",
        "fondo_texto": "#AAAAAA",
        "color_parcial": "#383838",
        "color_ingles": "#000000",
        "color_español": "#000000",
        "color_traduccion": "#1c1c1c",
        "fuente_texto": "Topaz a500a1000a2000",
        "fuente_ui": "Topaz a500a1000a2000",
        "color_boton": "#AAAAAA",
        "color_boton_fg": "#000000",
        "color_boton_active": "#0055AA",
        "tamaño_ui": 11,
    },
    "🌙 Midnight": {
        "fondo_ventana": "#0a0a12",
        "fondo_texto": "#12121a",
        "color_parcial": "#B8B8B8",
        "color_ingles": "#66b2ff",
        "color_español": "#ffb366",
        "color_traduccion": "#999999",
        "fuente_texto": "Consolas",
        "fuente_ui": "Segoe UI",
        "color_boton": "#1e2a3a",
        "color_boton_fg": "#c8d8e8",
        "color_boton_active": "#2a3a50",
        "tamaño_ui": 11,
    },
    "🌙 Cyberpunk": {
        "fondo_ventana": "#000000",
        "fondo_texto": "#111111",
        "color_parcial": "#B8B8B8",
        "color_ingles": "#00ffcc",
        "color_español": "#ff00ff",
        "color_traduccion": "#732f2f",
        "fuente_texto": "Consolas",
        "fuente_ui": "Segoe UI",
        "color_boton": "#003d33",
        "color_boton_fg": "#00ffcc",
        "color_boton_active": "#006655",
        "tamaño_ui": 11,
    },
    "🌙 Sakura Night": {
        "fondo_ventana": "#1a1a24",
        "fondo_texto": "#222230",
        "color_parcial": "#B8B8B8",
        "color_ingles": "#ff99cc",
        "color_español": "#99ccff",
        "color_traduccion": "#684269",
        "fuente_texto": "Merriweather",
        "fuente_ui": "Segoe UI",
        "color_boton": "#3a2a3a",
        "color_boton_fg": "#ffb3d9",
        "color_boton_active": "#4d3a4d",
        "tamaño_ui": 11,
    },
    "🌙 Cassette Futurism": {
        "fondo_ventana": "#000000",
        "fondo_texto": "#000000",
        "color_parcial": "#B8B8B8",
        "color_ingles": "#207a39",
        "color_español": "#C17C1A",
        "color_traduccion": "#4A8A5A",
        "fuente_texto": "VT323",
        "fuente_ui": "VT323",
        "color_boton": "#000000",
        "color_boton_fg": "#C9D9D8",
        "color_boton_active": "#01a3b2",
        "tamaño_ui": 14,
    }
}

_config_visual = {
    "fondo_ventana": "#000000",
    "fondo_texto": "#1E1E1E",
    "fuente_texto": "Merriweather",
    "color_ingles": "#a5d7f2",
    "color_español": "#f2b27a",
    "color_traduccion": "#999999",
    "color_parcial": "#B8B8B8",
    "fuente_ui": "Jost",
    "modo_dislexia": False,
    "fuente_dislexia": "OpenDyslexic",
    "tamaño_texto": 11,
    "tamaño_ui": 11,
    "modo_tdah": False,
    "modo_daltonismo_rv": False,
    "modo_daltonismo_aa": False,
    "modo_vision_cansada": False,
    "imagen_fondo": None,
    "color_boton": "#2a2a2a",
    "color_boton_fg": "white",
    "color_boton_active": "#3a3a3a",
    "geometria_ventana": "900x650+100+50",
    "sin_bordes": False,
    "sin_bordes_siempre_encima": False,
    "rectangulo_sin_bordes": None,
    "vista_dividida": False,
    "vista": None,
    "orden_vistas": {},
    "español_a_la_izquierda": False,
    "perfil_vosk": "ligero",
    "motor_subtitulos": False,
    "atajos_funcion": {},
    "silencio_turno_seg": 5,
    "interlineado_px": None,
    "espacio_traduccion_px": 0,
    "espacio_cambio_idioma_px": 0,
    "espacio_mismo_idioma_px": 0,
    "colores_por_bloque": False,
    "cantidad_tonos_bloque": 3,
    "color_fondo_seleccion": None,
    "color_texto_seleccion": None,
    "deteccion_automatica_idioma": True,
    "detectar_cambio_de_voz": True,
    "metodo_voz": "cambio",
}


# ---------------------------------------------------------------------------
# Carga y guardado de configuración
# ---------------------------------------------------------------------------
def cargar_configuracion():
    global _config_visual
    if os.path.exists(RUTA_CONFIG):
        try:
            with open(RUTA_CONFIG, "r", encoding="utf-8") as f:
                datos_guardados = json.load(f)
                _config_visual.update(datos_guardados)
            log.info("Configuración cargada desde %s", RUTA_CONFIG)
        except Exception as e:
            log.error("Error al cargar la configuración: %s", e)

    if "color_ingles" not in _config_visual:
        _config_visual["color_ingles"] = "#a5d7f2"
    if "color_español" not in _config_visual:
        _config_visual["color_español"] = "#f2b27a"

    _config_visual.setdefault("color_traduccion", "#999999")
    _config_visual.setdefault("color_parcial", "#B8B8B8")
    _config_visual.setdefault("color_boton", "#2A2A2A")
    _config_visual.setdefault("color_boton_fg", "white")
    _config_visual.setdefault("color_boton_active", "#3A3A3A")
    _config_visual.setdefault("geometria_ventana", "900x650+100+50")
    _config_visual.setdefault("tamaño_ui", 11)
    _config_visual.setdefault("deteccion_automatica_idioma", True)


def guardar_configuracion():
    try:
        os.makedirs(RUTA_APPDATA, exist_ok=True)
        with open(RUTA_CONFIG, "w", encoding="utf-8") as f:
            json.dump(_config_visual, f, indent=4, ensure_ascii=False)
    except Exception as e:
        log.error("Error al guardar la configuración: %s", e)


cargar_configuracion()
try:
    _config_visual["silencio_turno_seg"] = max(1, min(30, int(_config_visual["silencio_turno_seg"])))
except (TypeError, ValueError, OverflowError):
    _config_visual["silencio_turno_seg"] = 5


# ---------------------------------------------------------------------------
# Variables globales de la UI
# ---------------------------------------------------------------------------
frame_fuente_ref = None
frame_toggles_ref = None
frame_panel_superior = None
combo_fuente = None
var_motor_subtitulos = None
_lectores_subtitulos = None
_borradores_subtitulos = {}
_ultimos_subtitulos = {}
_estados_subtitulos = {}
_cargando_vosk_en_vivo = False
_rotulos_atajos = {}
_menu_vistas = None
btn_reiniciar = None
var_traduccion = None
chk_traduccion = None
var_puntuacion = None
chk_puntuacion = None
label_estado = None
texto = None
texto_español = None
_cuadros = {}
_arrastre_cuadro = None
_animacion_cuadros = None
NOMBRES_VISTA = {"unica": "Vista única", "dividida": "Vista dividida",
                "separadas": "Vistas separadas"}
CUADROS_POR_VISTA = {"unica": ("en",), "dividida": ("en", "es"),
                     "separadas": ("en", "en-es", "es", "es-en")}
zona_transcripcion = None
panel_primario = None
panel_español = None
titulo_panel_primario = None
titulo_panel_español = None
btn_intercambiar = None
btn_vista = None
barra_vista = None
var_tamaño_texto = None
var_interlineado = None
_desplazamiento = None
ventana_recursos_ref = None
_duracion_arranque = None
_perfil_vosk_activo = ""
_proceso = psutil.Process()
preview_widget = None
label_fondo = None
btn_sin_bordes = None
_marco_normal = None
_tiradores = []
ALTURA_MINIMA_VENTANA = 144
barra_rapida = None
label_silencio = None
var_silencio = None
ventana_ajustes_ref = None
_widgets_fuente_ui = []
_imagen_fondo_original = None
_job_fondo = None
_ultimo_tamaño_fondo = (0, 0)
_info_completa_ref = None
titulo_carga = None
mensaje_carga = None
gif_carga = None
frame_panel_superior = None
frame_panel_inferior = None
label_atajos = None
frame_bienvenida = None
label_bienvenida = None
label_instrucciones = None


# ---------------------------------------------------------------------------
# Ventana principal y Pantalla de Carga
# ---------------------------------------------------------------------------
ventana = tk.Tk()

_ruta_ico = os.path.join(CARPETA_PROGRAMA, "assets", "Terpicono.ico")
if os.path.exists(_ruta_ico):
    try:
        ventana.iconbitmap(_ruta_ico)
    except Exception as e:
        log.warning("No se pudo cargar el icono: %s", e)

_geo = _config_visual.get("geometria_ventana", "900x650+100+50")
try:
    if "x" in _geo and ("+" in _geo or "-" in _geo):
        ventana.geometry(_geo)
    else:
        ventana.geometry("900x650")
except Exception:
    ventana.geometry("900x650")

ventana.configure(bg=_config_visual["fondo_ventana"])
ventana.title("[EN] Terpi")

def _cargar_gif_animado(ruta_gif, label, intervalo_ms=None, tamaño_max=(300, 300)):
    if not os.path.exists(ruta_gif):
        log.warning("GIF no encontrado: %s", ruta_gif)
        return
    try:
        from PIL import Image, ImageTk, ImageSequence

        frames = []
        delays = []
        img = Image.open(ruta_gif)
        for frame in ImageSequence.Iterator(img):
            frame = frame.convert("RGBA")
            if tamaño_max is not None:
                frame.thumbnail(tamaño_max, Image.Resampling.LANCZOS)
            frames.append(ImageTk.PhotoImage(frame))
            delays.append(frame.info.get("duration", intervalo_ms or 100))

        if not frames:
            return

        log.info("GIF cargado: %s (%d frames)",
                 os.path.basename(ruta_gif),
                 len(frames))

        def _animar(indice=0):
            try:
                if not label.winfo_exists():
                    return
                label.config(image=frames[indice])
                label.image = frames[indice]
                delay = delays[indice] if intervalo_ms is None else intervalo_ms
                label.after(max(10, delay), _animar, (indice + 1) % len(frames))
            except Exception:
                pass

        _animar()

    except Exception as e:
        log.warning("No se pudo cargar el GIF animado: %s", e)

_ruta_gif_carga = os.path.join(CARPETA_PROGRAMA, "assets", "ami_carga.gif")
gif_carga = tk.Label(ventana, bg=_config_visual["fondo_ventana"])
gif_carga.pack(pady=(120, 20))
_cargar_gif_animado(_ruta_gif_carga, gif_carga, tamaño_max=(300, 300))

titulo_carga = tk.Label(
    ventana, text="TERPI",
    font=("Jost", 40),
    bg=_config_visual["fondo_ventana"],
    fg="white"
)
titulo_carga.pack(pady=(10, 10))

mensaje_carga = tk.Label(
    ventana, text="Terpi está iniciando...",
    font=("Jost", 14),
    bg=_config_visual["fondo_ventana"],
    fg="#BBBBBB"
)
mensaje_carga.pack()
ventana.update()

def _validar_geometria_en_pantalla():
    try:
        ventana.update_idletasks()
        x = ventana.winfo_x()
        y = ventana.winfo_y()
        w = ventana.winfo_width()
        h = ventana.winfo_height()
        sw = ventana.winfo_screenwidth()
        sh = ventana.winfo_screenheight()

        fuera_x = x + w < 0 or x > sw
        fuera_y = y + h < 0 or y > sh
        if fuera_x or fuera_y:
            ventana.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
    except Exception as e:
        log.warning("Error validando geometría: %s", e)

import ctypes

def _cargar_fuente_local(ruta_relativa):
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    
    ruta = os.path.join(base, ruta_relativa)
    
    if not os.path.exists(ruta):
        log.warning("Fuente no encontrada: %s", ruta)
        return False
        
    try:
        add_font = ctypes.windll.gdi32.AddFontResourceExW
        path_buf = ctypes.create_unicode_buffer(ruta)
        if add_font(path_buf, 0x10, 0):
            log.info("Fuente cargada: %s", os.path.basename(ruta))
            return True
    except Exception as e:
        log.warning("Error cargando fuente %s: %s", ruta, e)
    return False


_cargar_fuente_local("assets/fonts/Jost-Regular.ttf")
_cargar_fuente_local("assets/fonts/Jost-Bold.ttf")
_cargar_fuente_local("assets/fonts/Topaz_a500_v1.0.ttf")
_cargar_fuente_local("assets/fonts/VT323-Regular.ttf")
_cargar_fuente_local("assets/fonts/Merriweather-Regular.ttf")
_cargar_fuente_local("assets/fonts/Merriweather-Italic.ttf")
_cargar_fuente_local("assets/fonts/OpenDyslexic-Regular.otf")
_cargar_fuente_local("assets/fonts/OpenDyslexic-Bold.otf")
_cargar_fuente_local("assets/fonts/AtkinsonHyperlegible-Bold.ttf")
_cargar_fuente_local("assets/fonts/AtkinsonHyperlegible-Italic.ttf")
_cargar_fuente_local("assets/fonts/AtkinsonHyperlegible-Regular.ttf")
log.info("Todas las fuentes cargadas. Familias disponibles: %s", 
         [f for f in tkfont.families() if "Dyslexic" in f or "Jost" in f or "Topaz" in f])


ventana.after(100, _validar_geometria_en_pantalla)


# ---------------------------------------------------------------------------
# Estado global
# ---------------------------------------------------------------------------
_modelos = {"ESPAÑOL": None, "INGLÉS": None}
_reconocedores = {"ESPAÑOL": None, "INGLÉS": None}
SR_ACTUAL = 48000
_puntuador = None
RUTAS_MODELOS = {"ESPAÑOL": MODELO_ES, "INGLÉS": MODELO_EN}
_traducciones = {}
historial = []
_bloques_por_idioma = {}
_edicion = None
_buffer_frase = ""
_inicio_turno = None
_inicio_candidato = None
_ultima_voz = None
_buffer_recuperacion = deque()
_modelo_voz = None
_muestra_voz = bytearray()
_audio_sin_confirmar = deque(maxlen=22)
_referencia_voz = None
_sondeo_voz_pendiente = False
METODOS_VOZ = {"cambio": "Cambio de voz", "recurrentes": "Voces recurrentes",
               "diarizacion": "Diarización en directo"}
_perfiles_voz = []
_diario_voz = deque(maxlen=128)
_hablante_voz = None
_posible_hablante = None
_idioma_vocal_validado = None
_idioma_vocal_sugerido = None
_cortar_por_hablante = False
_audio_previo = deque(maxlen=3)
_bytes_recuperacion = 0
_muestras_voz_candidata = 0
_muestras_voz_analizada = 0
_voto_idioma = None

_generacion_clasificador = 0

_turno_en_validacion = False
_textos_provisionales = []

_muestras_silencio = 0

_ultimo_parcial = ""
audio_queue = queue.Queue(maxsize=MAX_COLA_AUDIO)
cola_ui = queue.Queue()
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=HILOS_PROCESAMIENTO, thread_name_prefix="PostProcesamiento")
_executor_voxlingua = concurrent.futures.ThreadPoolExecutor(max_workers=HILOS_CLASIFICACION, thread_name_prefix="VoxLingua")
stream_actual = {
    "stream": None,
    "pyaudio": None,
    "device": None,
    "sr": None,
    "canales": 1,
    "ultimo_bloque": time.time()
}
_dispositivos_cache = []
_primera_carga = True
_estadisticas_cache = {"hits": 0, "misses": 0}

_sesion_voxlingua = None
_mapa_idiomas = {}
_buffer_idioma = np.array([], dtype=np.int16)
_ultimo_intento_clasificar = 0.0

_vad_silero = None
_buffer_vad = np.array([], dtype=np.int16)
_umbral_voz = 0.5
_clasificando_idioma = False
_en_intervencion = False

_hotkey_registrado = False
_hotkey_thread = None
_hotkey_thread_id = None



# ---------------------------------------------------------------------------
# Lógica de procesamiento
# ---------------------------------------------------------------------------
def _normalizar_palabra(p):
    return p.strip(".,?!;:\"-—–()[]{}«»“”‘’¿¡").lower()

def iniciar_turno_provisional(inicio):
    global _idioma_vocal_sugerido, _cortar_por_hablante
    _idioma_vocal_sugerido = None
    _cortar_por_hablante = False
    _muestra_voz.clear()
    _audio_sin_confirmar.clear()
    global _inicio_candidato, _muestras_voz_candidata, _muestras_voz_analizada, _voto_idioma
    global _turno_en_validacion
    global _buffer_idioma
    global _generacion_clasificador
    global _ultimo_intento_clasificar
    _generacion_clasificador += 1
    _inicio_candidato = inicio
    _turno_en_validacion = True
    _textos_provisionales.clear()
    limpiar_audio_recuperacion()
    for bloque in _audio_previo:
        guardar_audio_recuperacion(bloque)
    _audio_previo.clear()
    _buffer_idioma = np.array([], dtype=np.int16)
    _muestras_voz_candidata = _muestras_voz_analizada = 0
    _voto_idioma = None
    _ultimo_intento_clasificar = 0.0

    log.info("Inicio de intervención provisional")

def confirmar_turno_provisional():
    global _turno_en_validacion, _inicio_candidato
    _turno_en_validacion = False
    _inicio_candidato = None
    for contenido in _textos_provisionales:
        _confirmar_con_buffer(contenido)
    _textos_provisionales.clear()

    limpiar_audio_recuperacion()
    actualizar_texto_parcial()

def puntuar(texto_original):
    if not PUNTUACION_ACTIVA or _puntuador is None:
        return texto_original
    if not texto_original.strip():
        return texto_original
    if len(texto_original.split()) < MIN_PALABRAS_PUNTUAR:
        return texto_original

    try:
        resultados = _puntuador.infer([texto_original])
        if not resultados or not resultados[0]:
            return texto_original
        texto_final = " ".join(resultados[0]).strip()
    except Exception as e:
        log.warning("Error en puntuación: %s", e)
        return texto_original

    if not texto_final:
        return texto_original

    palabras_original = set(_normalizar_palabra(w) for w in texto_original.split())
    palabras_final = set(_normalizar_palabra(w) for w in texto_final.split())
    perdidas = palabras_original - palabras_final
    if perdidas:
        log.debug("Puntuador perdió palabras: %s. Usando original.", perdidas)
        return texto_original

    return texto_final


@lru_cache(maxsize=CACHE_TRADUCCIONES)
def _traducir_cacheado(texto_original, from_code, to_code):
    traductor = _traducciones.get((from_code, to_code))
    if traductor is None:
        return None
    try:
        return traductor.translate(texto_original)
    except Exception as e:
        log.warning("Error traduciendo: %s", e)
        return None


def traducir(texto_original, idioma_origen):
    if not TRADUCCION_ACTIVA:
        return None
    from_code = CODIGO_ARGOS.get(idioma_origen)
    if from_code not in ("en", "es"):
        return None
    to_code = "es" if from_code == "en" else "en"
    info_antes = _traducir_cacheado.cache_info()
    resultado = _traducir_cacheado(texto_original, from_code, to_code)
    info_despues = _traducir_cacheado.cache_info()
    if info_despues.hits > info_antes.hits:
        _estadisticas_cache["hits"] += 1
    else:
        _estadisticas_cache["misses"] += 1

    return resultado


def listar_loopbacks_disponibles():
    resultado = []
    try:
        with pyaudio.PyAudio() as p:
            wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_output = wasapi_info.get("defaultOutputDevice", -1)

            for loopback in p.get_loopback_device_info_generator():
                nombre_altavoz = loopback["name"]
                nombre_visible = nombre_altavoz.replace(" [Loopback]", "").strip()

                es_defecto = False
                try:
                    default_speakers = p.get_device_info_by_index(default_output)
                    if default_speakers["name"] in nombre_altavoz:
                        es_defecto = True
                except Exception:
                    pass

                resultado.append({
                    "indice": loopback["index"],
                    "nombre": nombre_visible,
                    "sr": int(loopback["defaultSampleRate"]),
                    "canales": min(loopback["maxInputChannels"], 2),
                    "es_defecto": es_defecto,
                })
    except Exception as e:
        log.error("Error listando dispositivos de loopback: %s", e)

    resultado.sort(key=lambda d: not d["es_defecto"])
    return resultado

def _remuestrear_a_16k(audio_np, sr_original):

    if sr_original == 16000:
        return audio_np.astype(np.int16)
    try:
        n_salida = int(len(audio_np) * 16000 / sr_original)
        indices = np.linspace(0, len(audio_np) - 1, n_salida)
        audio_16k = np.interp(indices, np.arange(len(audio_np)), audio_np)
        return audio_16k.astype(np.int16)
    except Exception as e:
        log.warning("Error remuestreando audio: %s", e)
        return audio_np


def preparar_reconocedores(sr):
    global SR_ACTUAL
    SR_ACTUAL = sr

    for idioma, modelo in _modelos.items():
        if modelo is None:
            continue
        rec = KaldiRecognizer(modelo, sr)
        rec.SetWords(True)

        if _ENDPOINTER_DISPONIBLE:
            try:
                rec.SetEndpointerMode(EndpointerMode.LONG)
            except Exception as e:
                log.warning("No se pudo activar EndpointerMode.LONG: %s", e)

        _reconocedores[idioma] = rec


def flush_reconocedor_actual():
    rec = _reconocedores.get(IDIOMA)
    if rec is None:
        return ""
    try:
        rec.AcceptWaveform(b"")
        resultado = json.loads(rec.FinalResult())
        texto_final = resultado.get("text", "").strip()
        return "" if es_alucinacion(texto_final, resultado) else texto_final
    except Exception as e:
        log.warning("Error en flush_reconocedor_actual: %s", e)
        return ""


def callback_pyaudio(in_data, frame_count, time_info, status):
    if status:
        log.warning("Audio status: %s", status)
    stream_actual["ultimo_bloque"] = time.time()
    try:
        audio_np = np.frombuffer(in_data, dtype=np.int16)
        canales = stream_actual.get("canales", 1)
        if canales > 1:
            audio_np = (audio_np.reshape(-1, canales).mean(axis=1).astype(np.int16))
        audio_queue.put_nowait(audio_np.tobytes())
    except queue.Full:
        pass
    except Exception as e:
        log.warning("Error en callback: %s", e)
    return (None, pyaudio.paContinue)


def cerrar_stream():
    s = stream_actual.get("stream")
    if s is not None:
        try:
            s.stop_stream()
            s.close()
        except Exception as e:
            log.warning("Error cerrando stream: %s", e)
    p = stream_actual.get("pyaudio")
    if p is not None:
        try:
            p.terminate()
        except Exception as e:
            log.warning("Error cerrando PyAudio: %s", e)
    stream_actual["stream"] = None
    stream_actual["pyaudio"] = None
    stream_actual["device"] = None
    stream_actual["sr"] = None


def abrir_stream(dispositivo_dict):
    cerrar_stream()
    _cerrar_turno()
    while not audio_queue.empty():
        try:
            audio_queue.get_nowait()
        except queue.Empty:
            break

    indice = dispositivo_dict["indice"]
    sr = dispositivo_dict["sr"]
    canales = dispositivo_dict.get("canales", 2)
    stream_actual["canales"] = canales
    preparar_reconocedores(sr)

    try:
        p = pyaudio.PyAudio()
        blocksize = int(sr * 0.1)
        stream = p.open(
            format=pyaudio.paInt16, channels=canales, rate=sr,
            frames_per_buffer=blocksize, input=True,
            input_device_index=indice, stream_callback=callback_pyaudio,
        )
        stream.start_stream()
        stream_actual["stream"] = stream
        stream_actual["pyaudio"] = p
        stream_actual["device"] = indice
        stream_actual["sr"] = sr
        stream_actual["ultimo_bloque"] = time.time()
    except Exception as e:
        log.error("Error abriendo stream: %s", e)
        raise


def _etiqueta_idioma(idioma):
    return "ingles" if idioma == "INGLÉS" else "español"


def _modo_vista():
    vista = _config_visual["vista"]
    if vista in NOMBRES_VISTA:
        return vista
    return "dividida" if _config_visual["vista_dividida"] else "unica"


def _orden_paneles():
    vista = _modo_vista()
    claves = CUADROS_POR_VISTA[vista]
    orden = _config_visual["orden_vistas"].get(vista)
    if isinstance(orden, list) and len(orden) == len(claves) and all(k in orden for k in claves):
        return orden[:]
    if vista == "dividida" and _config_visual["español_a_la_izquierda"]:
        return list(reversed(claves))
    return list(claves)


def _paneles_activos():
    return tuple(_cuadros[k][2] for k in _orden_paneles())


def _panel_para_idioma(idioma):
    if idioma == "ESPAÑOL" and _modo_vista() != "unica":
        return texto_español
    return texto


def _panel_traduccion(idioma):
    if _modo_vista() == "separadas":
        clave = "en-es" if idioma == "INGLÉS" else "es-en"
        return _cuadros[clave][2]
    return _panel_para_idioma(idioma)


@contextmanager
def _editar_panel(panel):
    seguir = panel.yview()[1] == 1.0
    if not seguir:
        alto_texto = panel.tk.call(panel._w, "count", "-update", "-ypixels", "1.0", "end")
        seguir = round((1.0 - panel.yview()[1]) * int(alto_texto)) <= 24
    recorte = 0
    if not seguir:
        panel.mark_set("lectura", panel.index("@0,0"))
        panel.mark_gravity("lectura", tk.LEFT)
        linea = panel.dlineinfo("lectura")
        if linea is not None:
            borde = sum(panel.winfo_pixels(panel.cget(opcion))
                        for opcion in ("pady", "borderwidth", "highlightthickness"))
            recorte = max(0, borde - linea[1])
    panel.configure(state="normal")
    try:
        yield
    finally:
        panel.configure(state="disabled")
        if seguir:
            panel.see("end")
        else:
            panel.yview("lectura")
            if recorte:
                panel.yview_scroll(recorte, "pixels")
            panel.mark_unset("lectura")


def _texto_original(entrada):
    return f"[{entrada['hora']}] {entrada['original']}"


def _texto_traducido(entrada):
    if entrada.get("estado_traduccion") == "traduciendo":
        return "     Actualizando traducción…"
    if entrada.get("estado_traduccion") == "error":
        return "     No se pudo actualizar la traducción."
    if not entrada["traduccion"]:
        return ""
    sufijo = "EN" if entrada["idioma_origen"] == "ESPAÑOL" else "ES"
    return f"     {sufijo}: {entrada['traduccion']}"


def _marca_entrada(entrada, tipo):
    return f"{tipo}_{id(entrada)}"


def _tag_bloque(entrada, tipo):
    indice = entrada["bloque"] % _cantidad_tonos_bloque()
    return f"tono_{entrada['etiqueta']}_{tipo}_{indice}"


def _marcar_espacio_bloque(panel, entrada, tipo, visible=True):
    modo = _modo_vista()
    if tipo == "traduccion" and modo != "separadas" and visible:
        tag = "espacio_traduccion"
    elif tipo == "original" and modo == "unica" and entrada["cambio_idioma"]:
        tag = "espacio_cambio_idioma"
    elif modo != "unica" and entrada["bloque"] > 0 and visible:
        tag = "espacio_mismo_idioma"
    else:
        return
    inicio, _ = panel.tag_ranges(_marca_entrada(entrada, tipo))
    panel.tag_add(tag, inicio, f"{inicio}+1c")


def _insertar_entrada(panel, entrada):
    idioma = entrada["idioma_origen"]
    if panel is _panel_para_idioma(idioma):
        panel.insert("end-1c", _texto_original(entrada) + "\n",
                     (entrada["etiqueta"], _marca_entrada(entrada, "original"),
                      _tag_bloque(entrada, "original")))
        _marcar_espacio_bloque(panel, entrada, "original")
    if panel is _panel_traduccion(idioma):
        trad = _texto_traducido(entrada)
        estilo = "traduccion" if trad else "pendiente"
        panel.insert("end-1c", trad + "\n",
                     (estilo, _marca_entrada(entrada, "traduccion"), _tag_bloque(entrada, "traduccion")))
        _marcar_espacio_bloque(panel, entrada, "traduccion", bool(trad))


def _actualizar_linea(panel, entrada, tipo, contenido, estilo):
    marca = _marca_entrada(entrada, tipo)
    rango = panel.tag_ranges(marca)
    if not rango:
        return
    inicio, fin = rango
    # Conserva el salto de línea marcado para localizar este mensaje.
    panel.delete(inicio, f"{fin}-1c")
    for formato in ("pendiente", "traduccion"):
        panel.tag_remove(formato, inicio, f"{inicio}+1c")
    panel.tag_add(estilo, inicio, f"{inicio}+1c")
    panel.insert(inicio, contenido, (estilo, marca, _tag_bloque(entrada, tipo)))
    _marcar_espacio_bloque(panel, entrada, tipo, bool(contenido))


def _renderizar_todo():
    for panel in _paneles_activos():
        with _editar_panel(panel):
            for marca in panel.tag_names():
                if marca.startswith(("original_", "traduccion_")):
                    panel.tag_delete(marca)
            panel.delete("1.0", "end")
            for entrada in historial:
                _insertar_entrada(panel, entrada)
            panel.mark_set("parcial_inicio", "end-1c")
    actualizar_texto_parcial()


def mostrar_parcial(contenido):
    destino = _panel_para_idioma(IDIOMA)
    hora = f"[{_inicio_turno:%H:%M:%S}] " if _inicio_turno is not None else ""
    borrador = f"{hora}{contenido}…" if not es_alucinacion(contenido, {}) else ""
    for panel in _paneles_activos():
        nuevo = borrador if panel is destino else ""
        if panel.get("parcial_inicio", "end-1c") == nuevo:
            continue
        with _editar_panel(panel):
            panel.delete("parcial_inicio", "end-1c")
            if nuevo:
                panel.insert("end-1c", nuevo, ("parcial",))
    actualizar_bienvenida()


def actualizar_texto_parcial():
    if _config_visual["motor_subtitulos"]:
        _mostrar_borradores_subtitulos()
        return
    partes = []

    if _buffer_frase:
        partes.append(_buffer_frase)
    if _ultimo_parcial and not _turno_en_validacion:
        partes.append(_ultimo_parcial)

    contenido = " ".join(partes).strip()

    mostrar_parcial(contenido)

def mostrar_final(contenido, inicio=None, desde_subtitulos=False, idioma=None):
    idioma = idioma or IDIOMA
    etiqueta = _etiqueta_idioma(idioma)
    bloque = _bloques_por_idioma.get(IDIOMA, 0)
    _bloques_por_idioma[idioma] = bloque + 1
    entrada = {
        "bloque": bloque,
        "cambio_idioma": bool(historial and historial[-1]["idioma_origen"] != idioma),
        "original": contenido,
        "etiqueta": etiqueta,
        "hora": (inicio or datetime.now()).strftime("%H:%M:%S"),
        "traduccion": None,
        "idioma_origen": idioma,
        "contenido_crudo": contenido,
        "revision": 0,
    }
    historial.append(entrada)
    for panel in _paneles_activos():
        with _editar_panel(panel):
            panel.delete("parcial_inicio", "end-1c")
            _insertar_entrada(panel, entrada)
            panel.mark_set("parcial_inicio", "end-1c")
    ocultar_bienvenida()
    _encolar_procesamiento(entrada, corregido=desde_subtitulos)


def _encolar_procesamiento(entrada, corregido=False):
    _executor.submit(_procesar_entrada, entrada, entrada["revision"],
                     entrada["contenido_crudo"], corregido)


def _procesar_entrada(entrada, revision, contenido, corregido):
    texto_final = contenido
    trad = None
    try:
        if not corregido:
            texto_final = puntuar(contenido)
        trad = traducir(texto_final, entrada["idioma_origen"])
    except Exception:
        log.exception("Error procesando entrada")
    cola_ui.put(("aplicar_resultado", entrada, texto_final, trad, revision))


def _actualizar_traduccion(entrada):
    panel = _panel_traduccion(entrada["idioma_origen"])
    contenido = _texto_traducido(entrada)
    with _editar_panel(panel):
        _actualizar_linea(panel, entrada, "traduccion", contenido,
                          "traduccion" if contenido else "pendiente")


def _aplicar_resultado(entrada, texto_puntuado, trad, revision=0):
    if revision != entrada["revision"]:
        return
    panel = _panel_para_idioma(entrada["idioma_origen"])
    if not panel.tag_ranges(_marca_entrada(entrada, "original")):
        return  # La conversación se limpió mientras se procesaba el mensaje.
    with _editar_panel(panel):
        if texto_puntuado != entrada["original"]:
            entrada["original"] = texto_puntuado
            _actualizar_linea(panel, entrada, "original",
                              _texto_original(entrada), entrada["etiqueta"])
            if _edicion is not None and _edicion["entrada"] is entrada:
                _ocultar_original_editado(panel, entrada)
    entrada["traduccion"] = trad
    estaba_traduciendo = entrada.pop("estado_traduccion", None) == "traduciendo"
    if estaba_traduciendo and not trad and TRADUCCION_ACTIVA:
        entrada["estado_traduccion"] = "error"
    _actualizar_traduccion(entrada)


def _guardar_correccion(entrada, contenido):
    panel = _panel_para_idioma(entrada["idioma_origen"])
    if not panel.tag_ranges(_marca_entrada(entrada, "original")):
        return
    entrada["revision"] += 1
    entrada["original"] = entrada["contenido_crudo"] = contenido
    entrada["traduccion"] = None
    entrada.pop("estado_traduccion", None)
    if TRADUCCION_ACTIVA:
        entrada["estado_traduccion"] = "traduciendo"
    with _editar_panel(panel):
        _actualizar_linea(panel, entrada, "original", _texto_original(entrada), entrada["etiqueta"])
    _actualizar_traduccion(entrada)
    if TRADUCCION_ACTIVA:
        _encolar_procesamiento(entrada, corregido=True)


def _ocultar_original_editado(panel, entrada):
    inicio, fin = panel.tag_ranges(_marca_entrada(entrada, "original"))
    panel.tag_add("original_en_edicion", inicio, f"{fin}-1c")


def _cerrar_edicion(guardar=True):
    global _edicion
    if _edicion is None:
        return
    estado, _edicion = _edicion, None
    campo, panel = estado["campo"], estado["panel"]
    corregido = campo.get("1.0", "end-1c").strip()
    panel.unbind("<Configure>", estado["redimension"])
    with _editar_panel(panel):
        panel.tag_remove("original_en_edicion", "1.0", "end")
        indice = panel.index(str(campo))
        panel.window_configure(indice, window="")
        panel.delete(indice, f"{indice}+1c")
    campo.destroy()
    entrada = estado["entrada"]
    if (guardar and corregido
            and (corregido != estado["texto_inicial"] or entrada.get("estado_traduccion") == "error")):
        _guardar_correccion(entrada, corregido)


def _abrir_editor(entrada, indice_clic=None):
    global _edicion
    if _edicion is not None and _edicion["entrada"] is entrada:
        _edicion["campo"].focus_set()
        return
    _cerrar_edicion()
    panel = _panel_para_idioma(entrada["idioma_origen"])
    marca = _marca_entrada(entrada, "original")
    rango = panel.tag_ranges(marca)
    if not rango:
        return
    inicio, _ = rango
    original = entrada["original"]
    estilo = panel.tag_cget(entrada["etiqueta"], "font")
    fuente = tkfont.Font(root=panel, font=estilo)
    campo = tk.Text(panel, wrap="word", undo=True, height=1, width=1, padx=4, pady=2,
                    borderwidth=1, relief="solid", highlightthickness=0, takefocus=True,
                    font=estilo, bg=panel.cget("bg"),
                    fg=panel.tag_cget(entrada["etiqueta"], "foreground"),
                    insertbackground=panel.tag_cget(entrada["etiqueta"], "foreground"))
    aplicar_colores_seleccion(campo)
    _aplicar_interlineado(campo)
    campo.insert("1.0", original)
    campo.edit_reset()
    campo.bind("<Button-3>", _copiar_seleccion)
    campo.edit_modified(False)

    if indice_clic is not None:
        distancia = panel.count(inicio, indice_clic, "chars")
        prefijo = len(_texto_original(entrada)) - len(original)
        campo.mark_set("insert", f"1.0+{max(0, (distancia or (0,))[0] - prefijo)}c")
    else:
        campo.mark_set("insert", "end-1c")

    def ajustar_altura():
        if _edicion is not None and _edicion["campo"] is campo:
            lineas = campo.tk.call(campo._w, "count", "-update", "-displaylines", "1.0", "end-1c")
            campo.configure(height=min(12, 1 + int(lineas)))

    def ajustar_ancho(event=None):
        interior = panel.winfo_width() - 2 * int(panel.cget("padx")) - 16
        campo.configure(width=max(8, interior // max(1, fuente.measure("0"))))
        ventana.after_idle(ajustar_altura)

    def texto_modificado(event):
        if campo.edit_modified():
            campo.edit_modified(False)
            ventana.after_idle(ajustar_altura)

    def confirmar(event=None):
        _cerrar_edicion()
        panel.focus_set()
        return "break"

    def cancelar(event=None):
        _cerrar_edicion(guardar=False)
        panel.focus_set()
        return "break"

    def comprobar_foco():
        if (_edicion is not None and _edicion["campo"] is campo
                and ventana.focus_get() is not campo):
            _cerrar_edicion()

    campo.bind("<<Modified>>", texto_modificado)
    campo.bind("<FocusOut>", lambda event: ventana.after_idle(comprobar_foco))
    campo.bind("<Control-Return>", confirmar)
    campo.bind("<Escape>", cancelar)
    _edicion = {"campo": campo, "panel": panel, "entrada": entrada, "texto_inicial": original,
                "redimension": panel.bind("<Configure>", ajustar_ancho, add="+")}
    ajustar_ancho()
    with _editar_panel(panel):
        _ocultar_original_editado(panel, entrada)
        panel.window_create(inicio, window=campo, align="top")
        panel.tag_remove(marca, inicio, f"{inicio}+1c")
        panel.tag_remove("original_en_edicion", inicio, f"{inicio}+1c")
    panel.see(str(campo))
    campo.focus_set()


def _entrada_al_pulsar(event):
    panel = event.widget
    indice = panel.index(f"@{event.x},{event.y}")
    marca = next((nombre for nombre in panel.tag_names(indice) if nombre.startswith("original_")), None)
    if marca is not None:
        entrada = next((item for item in reversed(historial)
                        if _marca_entrada(item, "original") == marca), None)
        return entrada, indice
    return None, indice


def _enlazar_edicion_por_doble_clic(panel):
    primer_clic = None
    candidato = None
    intervalo = ctypes.windll.user32.GetDoubleClickTime()

    def dentro_de_tolerancia(event, origen):
        return (event.x_root - origen[0]) ** 2 + (event.y_root - origen[1]) ** 2 <= 5 ** 2

    def pulsar(event):
        nonlocal primer_clic, candidato
        entrada, _ = _entrada_al_pulsar(event)
        if (primer_clic is not None and entrada is not None
                and entrada is primer_clic[3]
                and (event.time - primer_clic[2]) % (2 ** 32) <= intervalo
                and dentro_de_tolerancia(event, primer_clic)):
            candidato = entrada
        else:
            primer_clic = (event.x_root, event.y_root, event.time, entrada)
            candidato = None

    def cancelar_si_se_movio(event):
        nonlocal primer_clic, candidato
        if primer_clic is not None and not dentro_de_tolerancia(event, primer_clic):
            primer_clic = candidato = None

    def soltar(event):
        nonlocal primer_clic, candidato
        cancelar_si_se_movio(event)
        if candidato is not None:
            esperado = candidato
            primer_clic = candidato = None
            entrada, indice = _entrada_al_pulsar(event)
            if entrada is esperado:
                panel.tag_remove("sel", "1.0", "end")
                _abrir_editor(entrada, indice)
                return "break"

    panel.bind("<ButtonPress-1>", pulsar)
    panel.bind("<Double-ButtonPress-1>", pulsar)
    panel.bind("<Motion>", cancelar_si_se_movio)
    panel.bind("<ButtonRelease-1>", soltar)


def _copiar_seleccion(event):
    panel = event.widget
    rango = panel.tag_ranges("sel")
    if rango:
        # Los saltos reservados para traducciones pendientes están ocultos.
        contenido = panel.tk.call(panel._w, "get", "-displaychars", *rango)
        panel.clipboard_clear()
        panel.clipboard_append(contenido)
    return "break"


def _cerrar_edicion_al_pulsar_fuera(event):
    _detener_desplazamiento()
    if _edicion is not None and event.widget is not _edicion["campo"]:
        _cerrar_edicion()


def _registrar_voz(ahora):
    global _inicio_turno, _ultima_voz
    if _inicio_turno is None:
        _inicio_turno = datetime.now()
    _ultima_voz = ahora


def _confirmar_con_buffer(texto_nuevo):
    global _buffer_frase
    texto_nuevo = texto_nuevo.strip()
    if texto_nuevo:
        if _inicio_turno is None:
            _registrar_voz(time.monotonic())
        _buffer_frase = f"{_buffer_frase} {texto_nuevo}".strip()


def _publicar_turno():
    global _buffer_frase
    if _buffer_frase:
        contenido = _buffer_frase
        _buffer_frase = ""
        mostrar_final(contenido, _inicio_turno)


def _reiniciar_sondeo_voz():
    global _referencia_voz, _posible_hablante, _idioma_vocal_validado
    _referencia_voz = _posible_hablante = _idioma_vocal_validado = None
    _muestra_voz.clear()
    _audio_sin_confirmar.clear()


def _reiniciar_turno():
    _reiniciar_sondeo_voz()
    global _inicio_turno, _inicio_candidato, _ultima_voz, _ultimo_parcial
    global _turno_en_validacion, _en_intervencion, _muestras_silencio
    global _generacion_clasificador, _buffer_idioma
    _inicio_turno = _inicio_candidato = _ultima_voz = None
    _ultimo_parcial = ""
    _turno_en_validacion = _en_intervencion = False
    _muestras_silencio = 0
    _generacion_clasificador += 1
    _buffer_idioma = np.array([], dtype=np.int16)
    _textos_provisionales.clear()
    limpiar_audio_recuperacion()
    _audio_previo.clear()


def _cerrar_turno():
    if _inicio_turno is not None:
        pendiente = flush_reconocedor_actual()
        for fragmento in _textos_provisionales:
            _confirmar_con_buffer(fragmento)
        _confirmar_con_buffer(pendiente)
        _publicar_turno()
        rec = _reconocedores.get(IDIOMA)
        if rec is not None:
            rec.Reset()
    _reiniciar_turno()
    mostrar_parcial("")


def _cerrar_si_hay_silencio(ahora):
    if (_ultima_voz is not None
            and ahora - _ultima_voz >= _config_visual["silencio_turno_seg"]):
        _cerrar_turno()


def revisar_buffer():
    try:
        if _config_visual["motor_subtitulos"]:
            ahora = time.monotonic()
            for idioma, borrador in _borradores_subtitulos.items():
                if (borrador.ultimo_cambio is not None
                        and ahora - borrador.ultimo_cambio >= _config_visual["silencio_turno_seg"]):
                    _cerrar_bloque_subtitulos(idioma)
        # WASAPI puede dejar de entregar bloques cuando se detiene la reproducción.
        elif audio_queue.empty():
            _cerrar_si_hay_silencio(time.monotonic())
    except Exception:
        log.exception("Error comprobando el fin del turno")
    finally:
        ventana.after(TICK_BUFFER_MS, revisar_buffer)


def es_alucinacion(texto_final, resultado_json):
    if not texto_final:
        return True
    palabras = texto_final.split()
    confs = [w.get("conf", 0.0) for w in resultado_json.get("result", [])]
    conf_prom = sum(confs) / len(confs) if confs else 1.0
    if conf_prom < CONFIANZA_MINIMA:
        return True
    if len(palabras) == 1 and _normalizar_palabra(palabras[0]) in PALABRAS_VACIAS:
        return True
    return False


def _aplicar_dispositivos(dispositivos):
    global _dispositivos_cache, _primera_carga
    if _config_visual["motor_subtitulos"]:
        return
    _dispositivos_cache = dispositivos

    etiquetas = []
    for d in dispositivos:
        marca = " ⭐" if d["es_defecto"] else ""
        etiquetas.append(f"🔊 [{d['indice']:3d}] {d['nombre']}{marca}  ({d['sr']} Hz, {d['canales']} canales)")
    combo_fuente["values"] = etiquetas

    if not dispositivos:
        label_estado.config(text="❌ No se encontraron dispositivos de audio (WASAPI).")
        return

    if _primera_carga:
        _primera_carga = False
        mejor = dispositivos[0]
        combo_fuente.current(0)
        label_estado.config(text=f"✅ {mejor['nombre']} @ {mejor['sr']} Hz")
        try:
            abrir_stream(mejor)
        except Exception as e:
            log.error("Error abriendo stream inicial: %s", e)
            label_estado.config(text=f"❌ Error: {e}")
    else:
        label_estado.config(text=f"🔄 Lista actualizada ({len(dispositivos)} dispositivos).")


def refrescar_lista_dispositivos():
    if _config_visual["motor_subtitulos"]:
        _cerrar_bloque_subtitulos()
        _iniciar_lectores_subtitulos()
        return
    label_estado.config(text="⏳ Buscando dispositivos de audio... (Espere un segundo)")
    ventana.update()

    def tarea():
        try:
            dispositivos = listar_loopbacks_disponibles()
        except Exception as e:
            log.exception("Error escaneando: %s", e)
            dispositivos = []
        ventana.after(0, lambda: _aplicar_dispositivos(dispositivos))

    threading.Thread(target=tarea, daemon=True).start()


def al_cambiar_fuente(event=None):
    if _config_visual["motor_subtitulos"]:
        return
    sel = combo_fuente.current()
    if sel < 0 or sel >= len(_dispositivos_cache):
        return
    d = _dispositivos_cache[sel]
    try:
        abrir_stream(d)
        label_estado.config(text=f"✅ {d['nombre']} @ {d['sr']} Hz")
    except Exception as e:
        log.error("Error cambiando de fuente: %s", e)
        label_estado.config(text=f"❌ Error: {e}")



def cambiar_idioma(event=None):
    global IDIOMA
    if _config_visual["motor_subtitulos"]:
        return "break"
    _cerrar_turno()
    IDIOMA = "ESPAÑOL" if IDIOMA == "INGLÉS" else "INGLÉS"
    _actualizar_titulo_motor()
    return "break"


def _mostrar_borradores_subtitulos():
    activos = sorted(((idioma, borrador) for idioma, borrador in _borradores_subtitulos.items()
                      if borrador.hora is not None and borrador.texto),
                     key=lambda item: item[1].hora)
    for panel in _paneles_activos():
        partes = [f"[{borrador.hora:%H:%M:%S}] {borrador.texto}…"
                  for idioma, borrador in activos if _panel_para_idioma(idioma) is panel]
        nuevo = "\n".join(partes)
        if panel.get("parcial_inicio", "end-1c") != nuevo:
            with _editar_panel(panel):
                panel.delete("parcial_inicio", "end-1c")
                if nuevo:
                    panel.insert("end-1c", nuevo, ("parcial",))
    actualizar_bienvenida()


def _cerrar_bloque_subtitulos(idioma=None):
    fuentes = (idioma,) if idioma is not None else tuple(_borradores_subtitulos)
    for fuente in fuentes:
        borrador = _borradores_subtitulos.get(fuente)
        if borrador is not None:
            texto, hora = borrador.sellar()
            if texto and hora is not None:
                mostrar_final(texto, hora, desde_subtitulos=True, idioma=fuente)
    _mostrar_borradores_subtitulos()


def _actualizar_titulo_motor():
    if _config_visual["motor_subtitulos"]:
        ventana.title("[Windows EN · Chrome ES] Terpi")
    else:
        idioma = "EN" if IDIOMA == "INGLÉS" else "ES"
        ventana.title(f"[{idioma} · Vosk] Terpi")


def _mostrar_estado_subtitulos():
    estados = [_estados_subtitulos.get(idioma, f"Buscando subtítulos de {fuente}…")
               for idioma, (fuente, _, _) in terpi_subtitulos.FUENTES.items()]
    label_estado.config(text="  |  ".join(estados))


def _detener_lectores_subtitulos():
    global _lectores_subtitulos
    if _lectores_subtitulos is not None:
        _lectores_subtitulos.cerrar()
        _lectores_subtitulos = None


def _iniciar_lectores_subtitulos():
    global _lectores_subtitulos
    _detener_lectores_subtitulos()
    _borradores_subtitulos.clear()
    _borradores_subtitulos.update(
        (idioma, terpi_subtitulos.BorradorSubtitulos(_ultimos_subtitulos.get(idioma, "")))
        for idioma in terpi_subtitulos.FUENTES)
    _estados_subtitulos.clear()
    _actualizar_titulo_motor()
    combo_fuente.configure(state="disabled")
    combo_fuente.set("Windows (inglés) · Chrome (español)")
    _mostrar_estado_subtitulos()
    if terpi_subtitulos.disponible():
        _lectores_subtitulos = terpi_subtitulos.LectoresSubtitulos(cola_ui)
        _lectores_subtitulos.iniciar()
    else:
        label_estado.config(text="Faltan UI Automation y comtypes en el Python de Terpi.")


def _recibir_subtitulo(lector, idioma, contenido, hora, ahora, inicial=False):
    if lector is not _lectores_subtitulos or not _config_visual["motor_subtitulos"]:
        return
    _ultimos_subtitulos[idioma] = contenido
    _borradores_subtitulos[idioma].incorporar(contenido, hora, ahora)
    _mostrar_borradores_subtitulos()


def _asegurar_vosk():
    global _cargando_vosk_en_vivo
    if all(_modelos.values()):
        refrescar_lista_dispositivos()
    elif not _cargando_vosk_en_vivo:
        _cargando_vosk_en_vivo = True
        label_estado.config(text="Cargando Vosk…")

        def cargar():
            error = None
            try:
                _cargar_modelos_bg(mostrar_progreso=False)
                _cargar_modelo_voz()
            except Exception as exc:
                error = str(exc)
                log.exception("No se pudo activar Vosk")
            cola_ui.put(("vosk_listo", error))

        threading.Thread(target=cargar, name="Carga Vosk", daemon=True).start()


def cambiar_motor_subtitulos(activar=None):
    global _primera_carga
    actual = _config_visual["motor_subtitulos"]
    if activar is None:
        activar = not actual
    if activar == actual:
        return "break"
    if activar and not terpi_subtitulos.disponible():
        var_motor_subtitulos.set(False)
        label_estado.config(text="Falta UI Automation en el Python local de Terpi.")
        return "break"
    if actual:
        _cerrar_bloque_subtitulos()
        _detener_lectores_subtitulos()
    else:
        cerrar_stream()
        _cerrar_turno()
        for _ in range(audio_queue.qsize()):
            try:
                audio_queue.get_nowait()
            except queue.Empty:
                break
    _config_visual["motor_subtitulos"] = activar
    _actualizar_titulo_motor()
    var_motor_subtitulos.set(activar)
    _actualizar_rotulos_atajos()
    guardar_configuracion()
    if activar:
        liberar_atajo_global()
        _iniciar_lectores_subtitulos()
    else:
        registrar_atajo_global()
        combo_fuente.configure(state="readonly")
        _primera_carga = True
        _asegurar_vosk()
    return "break"


def _ruta_asset(relativa):
    ruta_externa = os.path.join(CARPETA_PROGRAMA, relativa)
    if os.path.exists(ruta_externa):
        return ruta_externa
    if getattr(sys, "frozen", False):
        ruta_bundle = os.path.join(sys._MEIPASS, relativa)
        if os.path.exists(ruta_bundle):
            return ruta_bundle
    return ruta_externa

def _cargar_vad():
    global _vad_silero
    ruta = _ruta_asset("assets/voice recon models/silero_vad.onnx")
    if not os.path.exists(ruta):
        log.warning("Silero VAD no encontrado: %s", ruta)
        return
    try:
        _vad_silero = SileroVAD(ruta)
        log.info("Silero VAD cargado")
    except Exception as e:
        log.error("Error cargando Silero VAD: %s", e)
        _vad_silero = None

def _cargar_voxlingua():
    global _sesion_voxlingua, _mapa_idiomas
    if _sesion_voxlingua is not None:
        return
    ruta_modelo = _ruta_asset(os.path.join("assets", "voice recon models", "voxlingua107.onnx"))
    ruta_labels = _ruta_asset(os.path.join("assets", "voice recon models", "lang_map.json"))
    if not os.path.exists(ruta_modelo):
        log.warning("Modelo VoxLingua107 no encontrado: %s", ruta_modelo)
        return
    try:
        opts = ort.SessionOptions()

        opts.intra_op_num_threads = HILOS_VOXLINGUA_ONNX
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")

        _sesion_voxlingua = ort.InferenceSession(ruta_modelo, sess_options=opts, providers=["CPUExecutionProvider"])
        if os.path.exists(ruta_labels):
            with open(ruta_labels, "r", encoding="utf-8") as f:
                _mapa_idiomas = json.load(f)
        else:
            log.warning("Labels de VoxLingua107 no encontrados: %s", ruta_labels)
        log.info("VoxLingua107 cargado (%d idiomas)", len(_mapa_idiomas))
    except Exception as e:
        log.error("Error cargando VoxLingua107: %s", e)
        _sesion_voxlingua = None


def _clasificar_idioma(audio_np):
    if _sesion_voxlingua is None:
        _cargar_voxlingua()
        if _sesion_voxlingua is None:
            return None, 0.0
    try:
        if audio_np.dtype != np.float32:
            audio_float = audio_np.astype(np.float32) / 32768.0
        else:
            audio_float = audio_np
        input_name = _sesion_voxlingua.get_inputs()[0].name
        salida = _sesion_voxlingua.run(None, {input_name: audio_float.reshape(1, -1)})[0]

        logits = salida[0]
        logits_estables = logits - np.max(logits)
        exp_logits = np.exp(logits_estables)
        probabilidades = exp_logits / np.sum(exp_logits)
        
        indice = int(np.argmax(salida))
        confianza = float(probabilidades[indice])
        
        entrada = _mapa_idiomas.get(str(indice), _mapa_idiomas.get(indice, {}))
        if isinstance(entrada, dict):
            idioma = entrada.get("iso", "unknown")
        else:
            idioma = entrada
        return idioma, confianza
    except Exception as e:
        log.warning("Error clasificando idioma: %s", e)
        return None, 0.0


def _tarea_clasificar_idioma(audio_np, generacion):
    global _clasificando_idioma

    try:
        inicio = time.perf_counter()
        idioma, confianza = _clasificar_idioma(audio_np)
        duracion = (
            time.perf_counter() - inicio
        ) * 1000
        log.info("VoxLingua: idioma=%s | confianza=%.2f | " "inferencia=%.1f ms", idioma, confianza, duracion)

        cola_ui.put(("resultado_clasificacion", idioma, confianza, generacion))

    except Exception:
        log.exception("Error en VoxLingua")

    finally:
        _clasificando_idioma = False


def gestionar_resultado_clasificacion(idioma, confianza):
    global _voto_idioma, _idioma_vocal_validado, _inicio_turno
    if not _turno_en_validacion:
        return
    if idioma not in ("en", "es") or confianza < VL_CONFIANZA_MINIMA:
        _voto_idioma = None
        return
    confirmado = (confianza >= VL_CONFIANZA_ALTA or _voto_idioma == idioma
                  or (_metodo_voz() == "recurrentes" and _idioma_vocal_sugerido == idioma))
    _voto_idioma = idioma
    if not confirmado:
        return

    _idioma_vocal_validado = idioma
    nuevo_idioma = "INGLÉS" if idioma == "en" else "ESPAÑOL"
    if nuevo_idioma == IDIOMA:
        if _cortar_por_hablante and _inicio_candidato is not None:
            _publicar_turno()
            _inicio_turno = _inicio_candidato
        confirmar_turno_provisional()
    else:
        corregir_idioma_automatico(nuevo_idioma)

def corregir_idioma_automatico(nuevo_idioma):
    global IDIOMA, _ultimo_parcial, _inicio_turno, _inicio_candidato
    global _turno_en_validacion
    global _buffer_idioma
    global _generacion_clasificador

    rec_nuevo = _reconocedores.get(nuevo_idioma)

    if rec_nuevo is None:
        return
    bloques = list(_buffer_recuperacion)
    log.info("Corrección automática: %s → %s, audio recuperado: %.2f s",
             IDIOMA, nuevo_idioma, sum(len(b) for b in bloques) / (SR_ACTUAL * 2))
    _generacion_clasificador += 1
    _publicar_turno()
    _inicio_turno = _inicio_candidato or datetime.now()
    _inicio_candidato = None
    rec_anterior = _reconocedores.get(IDIOMA)

    if rec_anterior is not None:
        rec_anterior.Reset()

    _textos_provisionales.clear()
    _ultimo_parcial = ""
    mostrar_parcial("")
    IDIOMA = nuevo_idioma

    _actualizar_titulo_motor()

    rec_nuevo.Reset()
    _turno_en_validacion = False
    _buffer_idioma = np.array([], dtype=np.int16)
    limpiar_audio_recuperacion()

    for bloque in bloques:
        procesar_bloque_vosk(rec_nuevo, bloque)
        



def limpiar_conversacion(event=None):
    global _buffer_frase, _buffer_vad
    if _config_visual["motor_subtitulos"]:
        for borrador in _borradores_subtitulos.values():
            borrador.sellar()
    _cerrar_edicion(guardar=False)
    historial.clear()
    _bloques_por_idioma.clear()
    _buffer_frase = ""
    _reiniciar_turno()
    _buffer_vad = np.array([], dtype=np.int16)
    if _vad_silero is not None:
        _vad_silero.reset()
    for _ in range(audio_queue.qsize()):
        try:
            audio_queue.get_nowait()
        except queue.Empty:
            break
    for rec in _reconocedores.values():
        if rec is not None:
            rec.Reset()
    _renderizar_todo()
    return "break"


def alternar_traduccion_teclado(event=None):
    chk_traduccion.invoke()


def alternar_puntuacion_teclado(event=None):
    chk_puntuacion.invoke()

def guardar_audio_recuperacion(data):
    global _bytes_recuperacion
    _buffer_recuperacion.append(data)
    _bytes_recuperacion += len(data)

    max_bytes = int(SR_ACTUAL * 2 * BUFFER_RECUPERACION_SEG)
    while (_bytes_recuperacion > max_bytes and _buffer_recuperacion):
        bloque = _buffer_recuperacion.popleft()
        _bytes_recuperacion -= len(bloque)

def limpiar_audio_recuperacion():
    global _bytes_recuperacion
    _buffer_recuperacion.clear()
    _bytes_recuperacion = 0

def establecer_deteccion_automatica(activo):
    _reiniciar_sondeo_voz()
    global _generacion_clasificador
    global _buffer_idioma, _buffer_vad
    global _ultimo_intento_clasificar
    global _muestras_silencio, _en_intervencion

    _generacion_clasificador += 1
    _config_visual["deteccion_automatica_idioma"] = activo
    _buffer_idioma = np.array([], dtype=np.int16)
    _buffer_vad = np.array([], dtype=np.int16)
    _ultimo_intento_clasificar = 0.0
    _muestras_silencio = 0
    _en_intervencion = False
    _audio_previo.clear()

    limpiar_audio_recuperacion()

    if _vad_silero is not None:
        _vad_silero.reset()

    if not activo and _turno_en_validacion:
        confirmar_turno_provisional()

    guardar_configuracion()
    log.info("Detección automática: %s", "ON" if activo else "OFF")

def procesar_bloque_vosk(rec, data):
    global _ultimo_parcial

    if rec.AcceptWaveform(data):
        _audio_sin_confirmar.clear()
        resultado = json.loads(rec.Result())
        texto_final = resultado.get("text", "").strip()
        _ultimo_parcial = ""

        if texto_final and not es_alucinacion(texto_final, resultado):
            if _vad_silero is None or _inicio_turno is None:
                _registrar_voz(time.monotonic())
            recibir_texto_vosk(texto_final)

    else:
        parcial = json.loads(rec.PartialResult())
        nuevo_parcial = parcial.get("partial", "")
        if nuevo_parcial and nuevo_parcial != _ultimo_parcial:
            if _vad_silero is None or _inicio_turno is None:
                _registrar_voz(time.monotonic())
        _ultimo_parcial = nuevo_parcial

    actualizar_texto_parcial()             


def _procesar_voz(data, modo_auto):
    global _buffer_vad, _buffer_idioma, _muestras_silencio, _en_intervencion
    global _muestras_voz_candidata
    audio = np.frombuffer(data, dtype=np.int16)
    audio_16k = _remuestrear_a_16k(audio, SR_ACTUAL)
    _buffer_vad = np.concatenate([_buffer_vad, audio_16k])
    ahora = time.monotonic()
    while len(_buffer_vad) >= 512:
        chunk = _buffer_vad[:512]
        _buffer_vad = _buffer_vad[512:]
        if _vad_silero.process(chunk) > _umbral_voz:
            hubo_pausa = (_ultima_voz is not None
                          and ahora - _ultima_voz >= PAUSA_PARA_REVISAR_IDIOMA_SEG)
            if not _en_intervencion or hubo_pausa:
                _cerrar_si_hay_silencio(ahora)
                if modo_auto and not _turno_en_validacion:
                    if _inicio_turno is not None:
                        # Conserva el final del hablante anterior antes de evaluar el nuevo audio.
                        _confirmar_con_buffer(flush_reconocedor_actual())
                        _reconocedores[IDIOMA].Reset()
                    iniciar_turno_provisional(datetime.now())
                _en_intervencion = True
            _registrar_voz(ahora)
            _muestras_silencio = 0
            if modo_auto and _turno_en_validacion:
                _muestras_voz_candidata += len(chunk)
                _buffer_idioma = np.concatenate([_buffer_idioma, chunk])
                _buffer_idioma = _buffer_idioma[-int(16000 * VL_BUFFER_SEG):]
        else:
            _muestras_silencio += 512
            if _muestras_silencio >= int(16000 * PAUSA_PARA_REVISAR_IDIOMA_SEG):
                _en_intervencion = False


def _vector_voz(audio, sr, modelo):
    rec = KaldiRecognizer(modelo, sr, _modelo_voz)
    rec.AcceptWaveform(audio)
    resultado = json.loads(rec.FinalResult())
    vector = np.asarray(resultado.get("spk", []), dtype=np.float32)
    norma = np.linalg.norm(vector)
    return vector / norma if norma > 0 and resultado.get("spk_frames", 0) >= 30 else None


def _sondear_voz(audio, sr, modelo, generacion, metodo):
    vector = None
    try:
        vector = _vector_voz(audio, sr, modelo)
    except Exception:
        log.exception("Error obteniendo la señal de cambio de voz")
    finally:
        cola_ui.put(("resultado_voz", generacion, vector, metodo))


def _registrar_audio_para_sondeo(data):
    global _sondeo_voz_pendiente
    if not _en_intervencion or _turno_en_validacion:
        _muestra_voz.clear()
        return
    _audio_sin_confirmar.append((datetime.now(), data))
    tamaño = int(SR_ACTUAL * 2 * 2)
    _muestra_voz.extend(data)
    if len(_muestra_voz) >= tamaño:
        if _sondeo_voz_pendiente or _clasificando_idioma:
            del _muestra_voz[:-tamaño]
        else:
            _sondeo_voz_pendiente = True
            _executor_voxlingua.submit(_sondear_voz, bytes(_muestra_voz), SR_ACTUAL,
                                      _modelos[IDIOMA], _generacion_clasificador, _metodo_voz())
            _muestra_voz.clear()


def _metodo_voz():
    metodo = _config_visual["metodo_voz"]
    return metodo if metodo in METODOS_VOZ else "cambio"


def _seleccionar_metodo_voz(metodo):
    global _hablante_voz, _idioma_vocal_sugerido, _cortar_por_hablante
    if metodo == _metodo_voz():
        return
    _config_visual["metodo_voz"] = metodo
    _reiniciar_sondeo_voz()
    _perfiles_voz.clear()
    _diario_voz.clear()
    _hablante_voz = _idioma_vocal_sugerido = None
    _cortar_por_hablante = False
    guardar_configuracion()


def _perfil_mas_cercano(vector):
    similitudes = [float(np.dot(perfil["vector"], vector)) for perfil in _perfiles_voz]
    if not similitudes:
        return None, 0.0
    indice = max(range(len(similitudes)), key=similitudes.__getitem__)
    return indice, similitudes[indice]


def _agregar_perfil(vector, idioma=None):
    if len(_perfiles_voz) >= 16:
        return None
    _perfiles_voz.append({"vector": vector, "idioma": idioma})
    return len(_perfiles_voz) - 1


def _sugerir_idioma_por_voz(vector, cambio):
    indice, similitud = _perfil_mas_cercano(vector)
    if cambio:
        return _perfiles_voz[indice]["idioma"] if similitud >= 0.72 else None
    idioma = _idioma_vocal_validado
    if idioma is not None:
        if similitud >= 0.72:
            perfil = _perfiles_voz[indice]
            if perfil["idioma"] != idioma:
                perfil["idioma"] = None
        elif similitud < 0.55:
            _agregar_perfil(vector, idioma)
    return None


def _diarizar_voz(vector):
    global _hablante_voz, _posible_hablante
    indice, similitud = _perfil_mas_cercano(vector)
    if _hablante_voz is None:
        if similitud < 0.70:
            indice = _agregar_perfil(vector)
        _hablante_voz = indice
        if indice is not None:
            _diario_voz.append((datetime.now(), indice))
        return False
    if similitud >= 0.70 and indice == _hablante_voz:
        _posible_hablante = None
        return False
    if 0.55 <= similitud < 0.70:
        _posible_hablante = None
        return False

    destino = indice if similitud >= 0.70 else None
    previo = _posible_hablante
    _posible_hablante = (destino, vector, datetime.now())
    if previo is None or previo[0] != destino or float(np.dot(previo[1], vector)) < 0.65:
        return False
    if destino is None:
        destino = _agregar_perfil(vector)
    if destino is None:
        return False
    _hablante_voz = destino
    _diario_voz.append((previo[2], destino))
    _posible_hablante = None
    return True


def _gestionar_resultado_voz(generacion, vector, metodo):
    global _sondeo_voz_pendiente, _referencia_voz, _buffer_idioma, _muestras_voz_candidata
    global _idioma_vocal_sugerido, _cortar_por_hablante
    _sondeo_voz_pendiente = False
    if (vector is None or metodo != _metodo_voz() or generacion != _generacion_clasificador or _turno_en_validacion
            or not _en_intervencion or not _config_visual["detectar_cambio_de_voz"]
            or not _config_visual["deteccion_automatica_idioma"]):
        return
    anterior, _referencia_voz = _referencia_voz, vector
    cambio = anterior is not None and float(np.dot(anterior, vector)) < 0.55
    sugerido = None
    if metodo == "recurrentes":
        sugerido = _sugerir_idioma_por_voz(vector, cambio)
    elif metodo == "diarizacion":
        cambio = _diarizar_voz(vector)
    if not cambio or not _audio_sin_confirmar:
        return
    # Se conserva el texto ya confirmado. Solo el audio pendiente puede reprocesarse.
    pendientes = list(_audio_sin_confirmar)
    iniciar_turno_provisional(pendientes[0][0])
    _idioma_vocal_sugerido = sugerido
    _cortar_por_hablante = metodo == "diarizacion"
    for _, bloque in pendientes:
        guardar_audio_recuperacion(bloque)
    audio = np.frombuffer(b"".join(bloque for _, bloque in pendientes), dtype=np.int16)
    _buffer_idioma = _remuestrear_a_16k(audio, SR_ACTUAL)[-int(16000 * VL_BUFFER_SEG):]
    _muestras_voz_candidata = len(_buffer_idioma)
    actualizar_texto_parcial()
    log.info("Cambio de voz probable: solicitando comprobación de idioma")


def procesar_audio():
    global _ultimo_intento_clasificar, _clasificando_idioma, _muestras_voz_analizada
    try:
        if _config_visual["motor_subtitulos"]:
            return
        for _ in range(BLOQUES_POR_CICLO):
            if _reconocedores.get(IDIOMA) is None:
                break
            try:
                data = audio_queue.get_nowait()
            except queue.Empty:
                break

            modo_auto = (_config_visual["deteccion_automatica_idioma"]
                         and _sesion_voxlingua is not None and _vad_silero is not None)
            había_voz = _en_intervencion
            if _vad_silero is not None:
                _procesar_voz(data, modo_auto)
            if modo_auto and not (había_voz or _en_intervencion or _turno_en_validacion):
                _audio_previo.append(data)
            else:
                _audio_previo.clear()
            if modo_auto and _turno_en_validacion:
                guardar_audio_recuperacion(data)
                ahora = time.monotonic()
                if (len(_buffer_idioma) >= int(16000 * VL_MIN_AUDIO_SEG)
                        and _muestras_voz_candidata - _muestras_voz_analizada >= int(16000 * VL_VOZ_NUEVA_SEG)
                        and ahora - _ultimo_intento_clasificar >= VL_INTERVALO_SEG
                        and not _clasificando_idioma):
                    _ultimo_intento_clasificar = ahora
                    _muestras_voz_analizada = _muestras_voz_candidata
                    _clasificando_idioma = True
                    _executor_voxlingua.submit(_tarea_clasificar_idioma, _buffer_idioma.copy(),
                                              _generacion_clasificador)

            if modo_auto and _modelo_voz is not None and _config_visual["detectar_cambio_de_voz"]:
                _registrar_audio_para_sondeo(data)
            procesar_bloque_vosk(_reconocedores[IDIOMA], data)
            if (_turno_en_validacion
                    and _bytes_recuperacion >= int(SR_ACTUAL * 2 * (BUFFER_RECUPERACION_SEG - 0.2))):
                confirmar_turno_provisional()
    except Exception:
        log.exception("Error en procesar_audio")
    finally:
        ventana.after(TICK_PROCESAR_MS, procesar_audio)


def _procesar_cola_ui():
    global _cargando_vosk_en_vivo
    try:
        for _ in range(20):
            try:
                msg = cola_ui.get_nowait()
            except queue.Empty:
                break
            tipo = msg[0]
            if tipo == "aplicar_resultado":
                _, entrada, texto_puntuado, trad, revision = msg
                try:
                    _aplicar_resultado(entrada, texto_puntuado, trad, revision)
                except Exception as e:
                    log.exception("Error aplicando resultado: %s", e)

            elif tipo == "texto_subtitulos":
                _recibir_subtitulo(*msg[1:])
            elif tipo == "estado_subtitulos":
                _, lector, idioma, estado = msg
                if lector is _lectores_subtitulos:
                    _estados_subtitulos[idioma] = estado
                    _mostrar_estado_subtitulos()
            elif tipo == "vosk_listo":
                _cargando_vosk_en_vivo = False
                if not _config_visual["motor_subtitulos"]:
                    if msg[1] is None:
                        refrescar_lista_dispositivos()
                    else:
                        label_estado.config(text=f"No se pudo iniciar Vosk: {msg[1]}")
            elif tipo == "resultado_voz":
                _gestionar_resultado_voz(*msg[1:])
            elif tipo == "resultado_clasificacion":
                _, idioma, confianza, generacion = msg
                if (generacion == _generacion_clasificador and _config_visual.get("deteccion_automatica_idioma", True)):
                    gestionar_resultado_clasificacion(idioma, confianza)
            elif tipo == "cambiar_idioma_manual":
                if msg[1] == _tecla_accion("idioma"):
                    cambiar_idioma()
            else:
                log.warning("Mensaje UI desconocido: %r", tipo)

    except Exception as e:
        log.exception(
            "Error en _procesar_cola_ui: %s", e
        )

    finally:
        ventana.after(50, _procesar_cola_ui)


def recibir_texto_vosk(contenido):
    if (_config_visual.get("deteccion_automatica_idioma", True) and _turno_en_validacion):
        _textos_provisionales.append(contenido)
    else:
        _confirmar_con_buffer(contenido)


def vigilar_stream():
    try:
        if stream_actual["stream"] is not None:
            delta = time.time() - stream_actual["ultimo_bloque"]
            if delta > max(TIMEOUT_STREAM_SEG, _config_visual["silencio_turno_seg"] + 1):
                dev_actual = next((d for d in _dispositivos_cache if d["indice"] == stream_actual["device"]), None)
                if dev_actual:
                    abrir_stream(dev_actual)
    except Exception as e:
        log.exception("Error en vigilar_stream: %s", e)
    finally:
        ventana.after(TICK_WATCHDOG_MS, vigilar_stream)


# ---------------------------------------------------------------------------
# Carga en segundo plano
# ---------------------------------------------------------------------------
def actualizar_mensaje(texto_nuevo):
    ventana.after(0, lambda: mensaje_carga.config(text=texto_nuevo))


def _cargar_modelos_bg(mostrar_progreso=True):
    global _perfil_vosk_activo
    ligeros = {
        "ESPAÑOL": os.path.join(CARPETA_PROGRAMA, "vosk-model-small-es-0.42"),
        "INGLÉS": os.path.join(CARPETA_PROGRAMA, "vosk-model-small-en-us-0.15"),
    }
    usar_ligeros = _config_visual["perfil_vosk"] == "ligero"
    disponibles = all(os.path.isfile(os.path.join(ruta, "am", "final.mdl"))
                      for ruta in ligeros.values())
    rutas = ligeros if usar_ligeros and disponibles else RUTAS_MODELOS
    _perfil_vosk_activo = "Ligero" if rutas is ligeros else "Completo"
    if usar_ligeros and not disponibles:
        log.warning("Faltan modelos ligeros. Se cargarán los completos.")

    for numero, (idioma, ruta) in enumerate(rutas.items(), 1):
        if _modelos[idioma] is not None:
            continue
        if mostrar_progreso:
            actualizar_mensaje(f"Cargando voz en {idioma.lower()} "
                               f"({numero}/{len(rutas)}, modo {_perfil_vosk_activo.lower()})…")
        inicio = time.perf_counter()
        if not os.path.isdir(ruta):
            raise FileNotFoundError(f"No se encontró el modelo de {idioma.lower()}: {ruta}")
        try:
            _modelos[idioma] = Model(ruta)
        except Exception as error:
            raise RuntimeError(f"No se pudo cargar el modelo de {idioma.lower()}: {ruta}") from error
        log.info("Modelo de %s cargado en %.2f s (%s).",
                 idioma, time.perf_counter() - inicio, _perfil_vosk_activo)


def _cargar_traduccion_bg():
    actualizar_mensaje("Preparando traducción sin conexión…")
    instalados = {
        (paquete.from_code, paquete.to_code, str(paquete.package_version))
        for paquete in argostranslate.package.get_installed_packages()
    }
    for ruta in Path(CARPETA_TRADUCCIONES).glob("*.argosmodel"):
        try:
            with ZipFile(ruta) as archivo:
                nombre = next(n for n in archivo.namelist() if n.endswith("/metadata.json"))
                datos = json.loads(archivo.read(nombre))
            clave = datos["from_code"], datos["to_code"], str(datos["package_version"])
            if clave not in instalados:
                argostranslate.package.install_from_path(ruta)
        except Exception:
            log.exception("No se pudo preparar el paquete de traducción %s", ruta.name)

    idiomas = {idioma.code: idioma
               for idioma in argostranslate.translate.get_installed_languages()}
    for origen, destino in (("en", "es"), ("es", "en")):
        if origen in idiomas and destino in idiomas:
            traduccion = idiomas[origen].get_translation(idiomas[destino])
            if traduccion is not None:
                from argostranslate.sbd import StanzaSentencizer
                import stanza

                class StanzaLocal(StanzaSentencizer):
                    def lazy_pipeline(self):
                        if self.stanza_pipeline is None:
                            self.stanza_pipeline = stanza.Pipeline(
                                lang=self.stanza_lang_code, dir=str(self.pkg.package_path / "stanza"),
                                processors="tokenize", use_gpu=False, logging_level="WARNING",
                                download_method=None)
                        return self.stanza_pipeline

                interna = traduccion.underlying
                if isinstance(interna.sentencizer, StanzaSentencizer):
                    interna.sentencizer = StanzaLocal(interna.pkg)
                _traducciones[origen, destino] = traduccion


def _cargar_puntuador_bg():
    global _puntuador
    try:
        actualizar_mensaje("Ami está puliendo su gramática...")
        _puntuador = PunctCapSegModelONNX.from_pretrained(
            "pcs_47lang", ort_providers=["CPUExecutionProvider"])
    except Exception as e:
        log.error("No se pudo cargar el puntuador: %s", e)
        _puntuador = None


def _cargar_modelo_voz():
    global _modelo_voz
    ruta = os.path.join(CARPETA_PROGRAMA, "vosk-model-spk-0.4")
    if os.path.isdir(ruta):
        try:
            _modelo_voz = SpkModel(ruta)
        except Exception:
            log.exception("No se pudo cargar el modelo opcional de cambio de voz")


def proceso_de_carga():
    try:
        if not _config_visual["motor_subtitulos"]:
            _cargar_modelos_bg()
            _cargar_modelo_voz()
        _cargar_traduccion_bg()
        _cargar_voxlingua()
        _cargar_puntuador_bg()
        _cargar_vad()
        ventana.after(0, construir_interfaz_principal)
    except Exception as e:
        log.exception("Error fatal durante la carga: %s", e)
        actualizar_mensaje(f"Ami encontró un problema:\n\n{e}")

# ---------------------------------------------------------------------------
# Apariencia
# ---------------------------------------------------------------------------
def _colores_boton_tema():
    bg = _config_visual.get("color_boton", "#2A2A2A")
    fg = _config_visual.get("color_boton_fg", "white")
    active_bg = _config_visual.get("color_boton_active", "#3A3A3A")
    active_fg = _config_visual.get("color_boton_active_fg", fg)
    return bg, fg, active_bg, active_fg


def _recorrer_widgets(widget):
    yield widget
    for hijo in widget.winfo_children():
        yield from _recorrer_widgets(hijo)


def _aplicar_colores_botones(raiz):
    bg, fg, active_bg, active_fg = _colores_boton_tema()
    fondo_ventana = _config_visual.get("fondo_ventana", "#000000")

    try:
        for w in _recorrer_widgets(raiz):
            if not w.winfo_exists():
                continue
            if getattr(w, "_color_fijo", False):
                continue
            if isinstance(w, tk.Button):
                try:
                    w.configure(bg=bg,
                                fg=fg,
                                activebackground=active_bg,
                                activeforeground=active_fg)
                except Exception:
                    pass
            elif isinstance(w, tk.Checkbutton):
                try:
                    w.configure(bg=fondo_ventana,
                                fg=fg,
                                activebackground=fondo_ventana,
                                activeforeground=active_fg,
                                selectcolor=bg)
                except Exception:
                    pass
    except Exception as e:
        log.warning("Error aplicando colores a botones: %s", e)


def _registrar_fuente_ui(widget,
                         tamaño_offset=0,
                         estilo="normal"):

    _widgets_fuente_ui.append({
        "widget": widget,
        "tamaño_offset": tamaño_offset,
        "estilo": estilo,
    })
    _aplicar_fuente_ui_widget(widget,
                              tamaño_offset,
                              estilo)
    return widget


def _aplicar_fuente_ui_widget(widget,
                              tamaño_offset,
                              estilo):
    try:
        if not widget.winfo_exists():
            return
        base = _config_visual.get("tamaño_ui", 11)
        tamaño_final = max(6, base + tamaño_offset)
        widget.configure(font=(_config_visual["fuente_ui"],
                               tamaño_final,
                               estilo))
    except Exception:
        pass


def _aplicar_fuente_ui_a_todos():
    vivos = []
    for entrada in _widgets_fuente_ui:
        w = entrada["widget"]
        try:
            if not w.winfo_exists():
                continue
            _aplicar_fuente_ui_widget(w,
                                      entrada["tamaño_offset"],
                                      entrada["estilo"])
            vivos.append(entrada)
        except Exception:
            continue
    _widgets_fuente_ui[:] = vivos


def _label_ui(parent, texto,
              tamaño_offset=0,
              estilo="normal",
              **kwargs):
    lbl = tk.Label(parent,
                   text=texto,
                   **kwargs)
    _registrar_fuente_ui(lbl,
                         tamaño_offset=tamaño_offset,
                         estilo=estilo)
    return lbl


def aplicar_colores_seleccion(widget):
    fondo = _config_visual["color_fondo_seleccion"]
    texto_seleccionado = _config_visual["color_texto_seleccion"]
    if fondo:
        widget.configure(selectbackground=fondo, inactiveselectbackground=fondo)
    if texto_seleccionado:
        widget.configure(selectforeground=texto_seleccionado)
    widget.tag_raise("sel")


def actualizar_preview_widget():
    global preview_widget, _config_visual
    if preview_widget is None or not preview_widget.winfo_exists():
        return
    try:
        if not preview_widget.winfo_exists():
            return
    except Exception:
        return

    if _config_visual["modo_vision_cansada"]:
        fondo_txt = "#2A2A2A"
        color_txt = "#E0E0E0"
    else:
        fondo_txt = _config_visual["fondo_texto"]
        color_txt = "white"

    preview_widget.configure(bg=fondo_txt)

    fuente = _config_visual["fuente_dislexia"] if _config_visual["modo_dislexia"] else _config_visual["fuente_texto"]
    tamaño = _config_visual["tamaño_texto"]

    estilo = "bold" if _config_visual["modo_tdah"] else "normal"
    _aplicar_interlineado(preview_widget)

    col_ingles = _config_visual["color_ingles"]
    col_español = _config_visual["color_español"]
    col_trad = _config_visual.get("color_traduccion", "#999999")
    col_parcial = _config_visual.get("color_parcial", "#B8B8B8")

    if _config_visual["modo_daltonismo_rv"]:
        col_ingles = "#0072B2"
        col_español = "#E69F00"
    elif _config_visual["modo_daltonismo_aa"]:
        col_ingles = "#CC79A7"
        col_español = "#009E73"
    elif _config_visual["modo_vision_cansada"]:
        col_ingles = "#8ab4f8"
        col_español = "#f9ab76"
        col_trad = _config_visual.get("color_traduccion", "#999999")
        col_parcial = "#AAAAAA"

    preview_widget.configure(font=(fuente, tamaño, estilo))

    seleccion = preview_widget.tag_ranges("sel")
    preview_widget.config(state="normal")
    preview_widget.delete("1.0", "end")
    preview_widget.configure(fg=color_txt)

    preview_widget.tag_configure("ingles",
                                 font=(fuente, tamaño, estilo),
                                 foreground=col_ingles)
    preview_widget.tag_configure("español",
                                 font=(fuente, tamaño, estilo),
                                 foreground=col_español)
    estilo_trad = "normal" if _config_visual["modo_tdah"] else "italic"
    preview_widget.tag_configure("traduccion",
                                 font=(fuente, tamaño, estilo_trad),
                                 foreground=col_trad)

    preview_widget.insert("end", "Hello, how are you?\n", "ingles")
    preview_widget.insert("end", "Hola, ¿cómo estás?\n", "español")
    preview_widget.insert("end", "     ES: ", "traduccion")
    preview_widget.insert("end", "Hello, how are you?\n", "traduccion")

    aplicar_colores_seleccion(preview_widget)
    if seleccion:
        preview_widget.tag_add("sel", *seleccion)
    preview_widget.config(state="disabled")


def _cantidad_tonos_bloque():
    cantidad = _config_visual["cantidad_tonos_bloque"]
    return max(2, min(8, cantidad)) if type(cantidad) is int else 3


def _tonos_bloque(widget, color, giro=0):
    tono, luz, saturacion = rgb_to_hls(*(v / 65535 for v in widget.winfo_rgb(color)))
    luz = max(0.09, min(0.91, luz))
    cantidad = _cantidad_tonos_bloque()
    paso = 0.075 / max(1, cantidad // 2)
    for indice in range(cantidad):
        delta = ((indice + 1) // 2) * paso * (1 if indice % 2 else -1)
        rgb = hls_to_rgb((tono + giro / 360) % 1, luz + delta, saturacion)
        yield "#" + "".join(f"{round(c * 255):02x}" for c in rgb)


def aplicar_tema_visual():
    global _config_visual

    _aplicar_fuente_ui_a_todos()
    actualizar_preview_widget()
    
    if texto is None:
        return 

    ventana.configure(bg=_config_visual["fondo_ventana"])
    if frame_fuente_ref:
        frame_fuente_ref.configure(bg=_config_visual["fondo_ventana"])
    if frame_toggles_ref:
        frame_toggles_ref.configure(bg=_config_visual["fondo_ventana"])
    if frame_panel_superior:
        frame_panel_superior.configure(bg=_config_visual["fondo_ventana"])
    if frame_panel_inferior:
        frame_panel_inferior.configure(bg=_config_visual["fondo_ventana"])
    if barra_vista:
        barra_vista.configure(bg=_config_visual["fondo_ventana"])
    barra_rapida.configure(bg=_config_visual["fondo_ventana"])
    for tirador in _tiradores:
        tirador.configure(bg=_config_visual["fondo_ventana"])
    label_silencio.configure(bg=_config_visual["fondo_ventana"],
                             fg=_config_visual["color_boton_fg"])
    if label_atajos:
        label_atajos.configure(bg=_config_visual["fondo_ventana"],
                               fg=_config_visual["color_boton_fg"])

    if _config_visual["modo_vision_cansada"]:
        fondo_txt = "#2A2A2A"
    else:
        fondo_txt = _config_visual["fondo_texto"]
    

    fuente_texto_actual = _config_visual["fuente_texto"]
    if _config_visual["modo_dislexia"]:
        fuente_texto_actual = _config_visual["fuente_dislexia"]
    tamaño = _config_visual["tamaño_texto"]

    estilo_tdah = "bold" if _config_visual["modo_tdah"] else "normal"
    var_interlineado.set(_interlineado())

    col_ingles = _config_visual.get("color_ingles", "#a5d7f2")
    col_español = _config_visual.get("color_español", "#f2b27a")
    col_trad = _config_visual.get("color_traduccion", "#999999")
    col_parcial = _config_visual.get("color_parcial", "#B8B8B8")

    if _config_visual["modo_daltonismo_rv"]:
        col_ingles = "#0072B2"
        col_español = "#E69F00"
    elif _config_visual["modo_daltonismo_aa"]:
        col_ingles = "#CC79A7"
        col_español = "#009E73"
    elif _config_visual["modo_vision_cansada"]:
        col_ingles = "#8ab4f8"
        col_español = "#f9ab76"
        col_trad = "#CCCCCC"
        col_parcial = "#AAAAAA"

    estilo_trad = "normal" if _config_visual["modo_tdah"] else "italic"
    zona_transcripcion.configure(bg=_config_visual["fondo_ventana"])
    modo_bloques = _config_visual["colores_por_bloque"]
    paletas = {}
    for idioma, color in (("ingles", col_ingles), ("español", col_español)):
        paletas[idioma, "original"] = tuple(_tonos_bloque(ventana, color))
        paletas[idioma, "traduccion"] = tuple(_tonos_bloque(ventana, color, giro=28))
    for _, titulo, _ in _cuadros.values():
        titulo.configure(bg=_config_visual["fondo_ventana"],
                         fg=_config_visual["color_boton_fg"])
    if modo_bloques:
        _cuadros["en-es"][1].configure(fg=paletas["ingles", "traduccion"][0])
        _cuadros["es-en"][1].configure(fg=paletas["español", "traduccion"][0])
    for _, _, panel in _cuadros.values():
        with _editar_panel(panel):
            panel.configure(bg=fondo_txt, font=(fuente_texto_actual, tamaño))
            _aplicar_interlineado(panel)
            panel.tag_configure("ingles", font=(fuente_texto_actual, tamaño, estilo_tdah),
                                foreground=col_ingles)
            panel.tag_configure("español", font=(fuente_texto_actual, tamaño, estilo_tdah),
                                foreground=col_español)
            panel.tag_configure("traduccion", font=(fuente_texto_actual, tamaño, estilo_trad),
                                foreground=col_trad)
            panel.tag_configure("parcial", font=(fuente_texto_actual, tamaño, "italic"),
                                foreground=col_parcial)
            for (idioma, tipo), tonos in paletas.items():
                for indice, color in enumerate(tonos):
                    tag = f"tono_{idioma}_{tipo}_{indice}"
                    panel.tag_configure(tag, foreground=color if modo_bloques else "")
                    panel.tag_raise(tag)
            aplicar_colores_seleccion(panel)

    if _edicion is not None:
        aplicar_colores_seleccion(_edicion["campo"])
        _aplicar_interlineado(_edicion["campo"])

    if frame_bienvenida is not None:
        frame_bienvenida.configure(bg=fondo_txt)

    if label_bienvenida is not None:
        label_bienvenida.configure(bg=fondo_txt,
                                   fg=col_ingles)

    if label_instrucciones is not None:
        label_instrucciones.configure(bg=fondo_txt,
                                      fg=col_parcial)

    _aplicar_colores_botones(ventana)
    if ventana_ajustes_ref is not None and ventana_ajustes_ref.winfo_exists():
        _aplicar_colores_botones(ventana_ajustes_ref)

    actualizar_preview_widget()
    guardar_configuracion()


def aplicar_fondo():
    global label_fondo, _imagen_fondo_original, _config_visual, _ultimo_tamaño_fondo
    ruta = _config_visual.get("imagen_fondo")
    if not ruta or not os.path.exists(ruta):
        if label_fondo:
            label_fondo.destroy()
            label_fondo = None
        _ultimo_tamaño_fondo = (0, 0)
        return
    try:
        from PIL import Image, ImageTk, ImageEnhance

        w_ventana = ventana.winfo_width()
        h_ventana = ventana.winfo_height()
        if w_ventana < 100:
            w_ventana = 900
        if h_ventana < 100:
            h_ventana = 650

        tamaño_actual = (w_ventana, h_ventana)
        if (tamaño_actual == _ultimo_tamaño_fondo
                and _imagen_fondo_original is not None
                and getattr(_imagen_fondo_original, "filename", "") == ruta):
            return
        _ultimo_tamaño_fondo = tamaño_actual

        if (_imagen_fondo_original is None
                or getattr(_imagen_fondo_original, "filename", "") != ruta):
            _imagen_fondo_original = Image.open(ruta)
            _imagen_fondo_original.filename = ruta

        img = _imagen_fondo_original.copy()
        ratio_img = img.width / img.height
        ratio_ven = w_ventana / h_ventana

        if ratio_ven > ratio_img:
            nuevo_w = w_ventana
            nuevo_h = int(w_ventana / ratio_img)
        else:
            nuevo_h = h_ventana
            nuevo_w = int(h_ventana * ratio_img)

        img = img.resize((nuevo_w, nuevo_h), Image.Resampling.LANCZOS)
        left = (img.width - w_ventana) / 2
        top = (img.height - h_ventana) / 2
        right = (img.width + w_ventana) / 2
        bottom = (img.height + h_ventana) / 2
        img = img.crop((left, top, right, bottom))
        img = ImageEnhance.Brightness(img).enhance(0.35)
        foto = ImageTk.PhotoImage(img)

        if label_fondo is None:
            label_fondo = tk.Label(ventana,
                                   image=foto,
                                   bd=0)
            label_fondo.image = foto
            label_fondo.place(x=0,
                              y=0,
                              relwidth=1,
                              relheight=1)
            label_fondo.lower()
        else:
            label_fondo.config(image=foto)
            label_fondo.image = foto

    except Exception as e:
        log.error("Error al cargar la imagen de fondo: %s", e)


def _on_resize_ventana(event=None):
    global _job_fondo
    if _job_fondo is not None:
        try:
            ventana.after_cancel(_job_fondo)
        except Exception:
            pass
    _job_fondo = ventana.after(150, aplicar_fondo)


def aplicar_tema_predefinido(nombre_tema):
    global _config_visual
    if nombre_tema in TEMAS_PREDEFINIDOS:
        tema = TEMAS_PREDEFINIDOS[nombre_tema]
        _config_visual.update(tema)
        guardar_configuracion()
        aplicar_tema_visual()



# ---------------------------------------------------------------------------
# Ventana de Ajustes
# ---------------------------------------------------------------------------
def abrir_ventana_ajustes():
    global _config_visual, preview_widget, ventana_ajustes_ref

    if ventana_ajustes_ref is not None and ventana_ajustes_ref.winfo_exists():
        ventana_ajustes_ref.lift()
        ventana_ajustes_ref.focus_set()
        return

    _widgets_fuente_ui[:] = [
        e for e in _widgets_fuente_ui
        if e["widget"].winfo_exists()
    ]

    ventana_ajustes = tk.Toplevel(ventana)
    ventana_ajustes_ref = ventana_ajustes
    ventana_ajustes.title("Ajustes de Terpi")
    ventana_ajustes.geometry("500x650")
    ventana_ajustes.configure(bg="#121212")
    ventana_ajustes.transient(ventana)

    frame_bottom = tk.Frame(ventana_ajustes,
                            bg="#121212")
    frame_bottom.pack(side="bottom",
                      fill="x",
                      padx=10,
                      pady=10)

    frame_preview = tk.Frame(frame_bottom,
                             bg="#1E1E1E",
                             bd=1,
                             relief="solid")
    frame_preview.pack(fill="x",
                       pady=(0, 10))

    preview_widget = tk.Text(frame_preview,
                             height=4, wrap="word",
                             bg="#1E1E1E",
                             fg="white",
                             padx=10, pady=10,
                             state="disabled")
    preview_widget.pack(fill="both", expand=True)
    ventana_ajustes.after(50, actualizar_preview_widget)

    actualizar_preview_widget()

    notebook = ttk.Notebook(ventana_ajustes)
    notebook.pack(fill="both",
                  expand=True,
                  padx=10,
                  pady=10)

    style = ttk.Style()
    style.theme_use("clam")
    style.configure("TNotebook",
                    background="#121212",
                    borderwidth=0)
    style.configure("TNotebook.Tab",
                    background="#2A2A2A",
                    foreground="white",
                    padding=[10, 5])
    style.map("TNotebook.Tab",
              background=[("selected", "#121212")],
              foreground=[("selected", "#a5d7f2")])

    guardar_configuracion()

    # -----------------------------------------------------------------------
    # PESTAÑA 1: Apariencia
    # -----------------------------------------------------------------------
    tab_apariencia = tk.Frame(notebook,
                              bg="#121212")
    notebook.add(tab_apariencia,
                 text="🎨 Apariencia")

    contenedor_apariencia = tk.Frame(tab_apariencia,
                                     bg="#121212")
    contenedor_apariencia.pack(fill="both",
                               expand=True,
                               padx=10,
                               pady=10)

    col_izq = tk.Frame(contenedor_apariencia, bg="#121212")
    col_izq.pack(side="left",
                 fill="both",
                 expand=True,
                 padx=(0, 10))

    col_der = tk.Frame(contenedor_apariencia, bg="#121212")
    col_der.pack(side="left",
                 fill="both",
                 expand=True,
                 padx=(10, 0))

        # ===== COLUMNA IZQUIERDA =====
    
    _label_ui(col_izq, "Temas Preestablecidos",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    combo_temas = ttk.Combobox(col_izq,
                               values=list(TEMAS_PREDEFINIDOS.keys()),
                               state="readonly")
    combo_temas.pack(pady=5)
    combo_temas.set("Terpi Original")

    def cambiar_tema(event):
        aplicar_tema_predefinido(combo_temas.get())

    combo_temas.bind("<<ComboboxSelected>>", cambiar_tema)

    ttk.Separator(col_izq, orient="horizontal").pack(fill="x", padx=20, pady=15)

        # --- Color de fondo (Controles) ---
    _label_ui(col_izq,
              "Color de fondo (Controles)",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    def elegir_color_fondo():
        color = colorchooser.askcolor(
            title="Elige el color de fondo",
            initialcolor=_config_visual["fondo_ventana"])[1]
        if color:
            _config_visual["fondo_ventana"] = color
            aplicar_tema_visual()

    btn_c_fondo = tk.Button(col_izq,
                            text="Elegir Color de Ventana",
                            command=elegir_color_fondo,
                            bg="#2A2A2A",
                            fg="white",
                            relief="flat")
    _registrar_fuente_ui(btn_c_fondo, tamaño_offset=-1)
    btn_c_fondo.pack(pady=5)

        # --- Color de fondo (Área de texto) ---
    _label_ui(col_izq,
              "Color de fondo (Área de texto)",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    def elegir_color_texto():
        color = colorchooser.askcolor(
            title="Elige el color del área de texto",
            initialcolor=_config_visual["fondo_texto"])[1]
        if color:
            _config_visual["fondo_texto"] = color

            aplicar_tema_visual()

    btn_c_texto = tk.Button(col_izq,
                            text="Elegir Color del Área de Texto",
                            command=elegir_color_texto,
                            bg="#2A2A2A",
                            fg="white",
                            relief="flat")
    _registrar_fuente_ui(btn_c_texto, tamaño_offset=-1)
    btn_c_texto.pack(pady=5)

    ttk.Separator(col_izq,
                  orient="horizontal").pack(fill="x",
                                            padx=20,
                                            pady=15)

        # --- Colores de los botones ---
    _label_ui(col_izq, "Colores de los Botones",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    def elegir_color_boton():
        color = colorchooser.askcolor(
            title="Elige el color de fondo de los botones",
            initialcolor=_config_visual.get("color_boton", "#2A2A2A"))[1]
        if color:
            _config_visual["color_boton"] = color
            aplicar_tema_visual()

    btn_cb_fondo = tk.Button(col_izq,
                             text="Color de Fondo",
                             command=elegir_color_boton,
                             bg="#2A2A2A",
                             fg="white",
                             relief="flat")
    _registrar_fuente_ui(btn_cb_fondo,
                         tamaño_offset=-1)
    btn_cb_fondo._color_fijo = True
    btn_cb_fondo.pack(pady=3)

    def elegir_color_boton_fg():
        color = colorchooser.askcolor(
            title="Elige el color del texto de los botones",
            initialcolor=_config_visual.get("color_boton_fg", "white"))[1]
        if color:
            _config_visual["color_boton_fg"] = color
            aplicar_tema_visual()

    btn_cb_fg = tk.Button(col_izq,
                          text="Color del Texto",
                          command=elegir_color_boton_fg,
                          bg="#2A2A2A",
                          fg="white",
                          relief="flat")
    _registrar_fuente_ui(btn_cb_fg, tamaño_offset=-1)
    btn_cb_fg._color_fijo = True
    btn_cb_fg.pack(pady=3)

    def elegir_color_boton_active():
        color = colorchooser.askcolor(
            title="Elige el color del boton al hacer click",
            initialcolor=_config_visual.get("color_boton_active", "#3A3A3A"))[1]
        if color:
            _config_visual["color_boton_active"] = color
            aplicar_tema_visual()

    btn_cb_active = tk.Button(col_izq,
                              text="Color del Click",
                              command=elegir_color_boton_active,
                              bg="#2A2A2A",
                              fg="white",
                              relief="flat")
    _registrar_fuente_ui(btn_cb_active, tamaño_offset=-1)
    btn_cb_active._color_fijo = True
    btn_cb_active.pack(pady=3)

        # ===== COLUMNA DERECHA =====

#TODO: cargar la imágen en el area de texto y no en el fondo
## Reservar para texturas (?)
    _label_ui(col_der, "Imagen de Fondo",
              tamaño_offset=0, estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))


    def elegir_imagen_fondo():
        ruta = filedialog.askopenfilename(
            title="Elige una imagen de fondo",
            filetypes=[("Imágenes", "*.png *.jpg *.jpeg")])
        if ruta:
            _config_visual["imagen_fondo"] = ruta
            aplicar_fondo()
            guardar_configuracion()

    btn_img_set = tk.Button(col_der,
                            text="Elegir Imagen",
                            command=elegir_imagen_fondo,
                            bg="#2A2A2A",
                            fg="white",
                            relief="flat")
    _registrar_fuente_ui(btn_img_set, tamaño_offset=-1)
    btn_img_set.pack(pady=3)

    btn_img_quit = tk.Button(col_der,
                             text="Quitar Imagen",
                             command=lambda: [_config_visual.update({"imagen_fondo": None}),
                                 aplicar_fondo(),
                                 guardar_configuracion()
                             ],
                             bg="#2A2A2A",
                             fg="white",
                             relief="flat")
    _registrar_fuente_ui(btn_img_quit, tamaño_offset=-1)
    btn_img_quit.pack(pady=3)

    ttk.Separator(col_der).pack(fill="x", padx=20, pady=15)
    _label_ui(col_der, "Colores de selección",
              tamaño_offset=0, estilo="bold",
              bg="#121212", fg="white").pack(pady=(0, 5))

    def elegir_color_seleccion(clave, opcion, titulo):
        _, color = colorchooser.askcolor(
            parent=ventana_ajustes, title=titulo,
            initialcolor=_config_visual[clave] or str(texto.cget(opcion)))
        if color:
            _config_visual[clave] = color
            aplicar_tema_visual()

    for etiqueta, clave, opcion in (
        ("Fondo de la selección", "color_fondo_seleccion", "selectbackground"),
        ("Texto seleccionado", "color_texto_seleccion", "selectforeground"),
    ):
        boton = tk.Button(col_der, text=etiqueta, relief="flat",
                          command=lambda c=clave, o=opcion, e=etiqueta:
                          elegir_color_seleccion(c, o, e))
        _registrar_fuente_ui(boton, tamaño_offset=-1)
        boton.pack(pady=3)

    var_colores_por_bloque = tk.BooleanVar(value=_config_visual["colores_por_bloque"])

    def cambiar_colores_por_bloque():
        _config_visual["colores_por_bloque"] = var_colores_por_bloque.get()
        aplicar_tema_visual()

    chk_bloques = tk.Checkbutton(col_der, text="Colores por bloque",
                                 variable=var_colores_por_bloque, command=cambiar_colores_por_bloque,
                                 bg="#121212", fg="white", selectcolor="#2A2A2A",
                                 activebackground="#121212", activeforeground="white")
    _registrar_fuente_ui(chk_bloques, tamaño_offset=-1)
    chk_bloques.pack(pady=(10, 0))
    fila_tonos = tk.Frame(col_der, bg="#121212")
    fila_tonos.pack(pady=(3, 0))
    _label_ui(fila_tonos, "Tonos por idioma", tamaño_offset=-1,
              bg="#121212", fg="white").pack(side="left", padx=(0, 5))
    var_tonos = tk.IntVar(value=_cantidad_tonos_bloque())

    def cambiar_cantidad_tonos():
        if var_tonos.get() != _cantidad_tonos_bloque():
            _cerrar_edicion()
            _config_visual["cantidad_tonos_bloque"] = var_tonos.get()
            aplicar_tema_visual()
            _renderizar_todo()

    ttk.Spinbox(fila_tonos, from_=2, to=8, width=4, state="readonly",
                textvariable=var_tonos, command=cambiar_cantidad_tonos).pack(side="left")

    var_encima = tk.BooleanVar(value=_config_visual["sin_bordes_siempre_encima"])

    def cambiar_siempre_encima():
        _config_visual["sin_bordes_siempre_encima"] = var_encima.get()
        _aplicar_siempre_encima()
        guardar_configuracion()

    chk_encima = tk.Checkbutton(col_der, text="Siempre encima en Sin bordes",
                                variable=var_encima, command=cambiar_siempre_encima,
                                bg="#121212", fg="white", selectcolor="#2A2A2A",
                                activebackground="#121212", activeforeground="white")
    _registrar_fuente_ui(chk_encima, tamaño_offset=-1)
    chk_encima.pack(pady=(10, 0))

    actualizar_preview_widget()

    # -----------------------------------------------------------------------
    # PESTAÑA 2: Tipografía
    # -----------------------------------------------------------------------
    tab_tipografia = tk.Frame(notebook,
                              bg="#121212")
    notebook.add(tab_tipografia,
                 text="🔤 Tipografía")

    contenedor_tipo = tk.Frame(tab_tipografia,
                               bg="#121212")
    contenedor_tipo.pack(fill="both",
                         expand=True,
                         padx=10,
                         pady=(20, 10))

        # --- Fila superior: slider de tamaño del texto ---
    
    _label_ui(contenedor_tipo,
              "Tamaño del Texto",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(5, 5))


    tk.Scale(contenedor_tipo,
             from_=8, to=32,
             orient="horizontal",
             variable=var_tamaño_texto,
             bg="#121212",
             fg="white",
             highlightthickness=0,
             troughcolor="#2A2A2A",
             activebackground="#a5d7f2",
             command=lambda valor: establecer_tamaño_texto(int(float(valor))),
             length=400).pack(fill="x",
                              padx=40,
                              pady=5)

    _label_ui(contenedor_tipo, "Interlineado (px)", tamaño_offset=0,
              estilo="bold", bg="#121212", fg="white").pack(pady=(5, 0))
    tk.Scale(contenedor_tipo, from_=0, to=24, orient="horizontal",
             variable=var_interlineado, bg="#121212", fg="white",
             highlightthickness=0, troughcolor="#2A2A2A", length=400,
             command=lambda valor: establecer_interlineado(int(float(valor)))).pack(
                 fill="x", padx=40, pady=(0, 5))

    espacios = tk.Frame(contenedor_tipo, bg="#121212")
    espacios.pack(fill="x", padx=20, pady=(4, 6))
    for columna, (titulo, clave) in enumerate((
        ("Original → traducción", "espacio_traduccion_px"),
        ("Cambio de idioma", "espacio_cambio_idioma_px"),
        ("Mismo idioma (2/4 vistas)", "espacio_mismo_idioma_px"),
    )):
        variable = tk.IntVar(value=_config_visual[clave])
        espacios.columnconfigure(columna, weight=1)
        grupo = tk.Frame(espacios, bg="#121212")
        grupo.grid(row=0, column=columna, padx=4)
        _label_ui(grupo, titulo, tamaño_offset=-1, bg="#121212", fg="white").pack()

        def cambiar_espacio(valor, clave=clave):
            nuevo = int(float(valor))
            if _config_visual[clave] != nuevo:
                _config_visual[clave] = nuevo
                aplicar_tema_visual()

        tk.Scale(grupo, from_=0, to=48, orient="horizontal", variable=variable,
                 bg="#121212", fg="white", highlightthickness=0, troughcolor="#2A2A2A",
                 length=122, command=cambiar_espacio).pack(pady=(2, 0))
    _label_ui(contenedor_tipo, "Espacio adicional en píxeles", tamaño_offset=-2,
              bg="#121212", fg="white").pack()

    ttk.Separator(contenedor_tipo, orient="horizontal").pack(fill="x",
                                                             padx=20,
                                                             pady=(15, 10))

        # --- Fila inferior  ---
    frame_superior = tk.Frame(contenedor_tipo, bg="#121212")
    frame_superior.pack(fill="both",
                        expand=True)

    col_tipo_izq = tk.Frame(frame_superior,
                            bg="#121212")
    col_tipo_izq.pack(side="left",
                      fill="both",
                      expand=True,
                      padx=(0, 10))

    ttk.Separator(frame_superior, orient="vertical").pack(side="left",
                                                          fill="y",
                                                          padx=5)

    col_tipo_der = tk.Frame(frame_superior, bg="#121212")
    col_tipo_der.pack(side="left",
                      fill="both",
                      expand=True,
                      padx=(10, 0))

    todas_las_fuentes = sorted(list(tkfont.families()))

        # ===== COLUMNA IZQUIERDA: Fuentes =====

    _label_ui(col_tipo_izq,
              "Fuente de la Interfaz",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    combo_ui = ttk.Combobox(col_tipo_izq,
                            values=todas_las_fuentes,
                            state="readonly")
    combo_ui.set(_config_visual["fuente_ui"])
    combo_ui.pack()
    combo_ui.bind("<<ComboboxSelected>>",
                  lambda e: [
                      _config_visual.update({"fuente_ui": combo_ui.get()}),
                      aplicar_tema_visual()
                  ])

    _label_ui(col_tipo_izq, "Fuente de la Transcripción",
              tamaño_offset=0, estilo="bold",
              bg="#121212", fg="white").pack(pady=(15, 5))

    combo_texto = ttk.Combobox(col_tipo_izq,
                               values=todas_las_fuentes,
                               state="readonly")
    combo_texto.set(_config_visual["fuente_texto"])
    combo_texto.pack()
    combo_texto.bind("<<ComboboxSelected>>",
                     lambda e: [
                         _config_visual.update({"fuente_texto": combo_texto.get()}),
                         aplicar_tema_visual()
                     ])

        # ===== COLUMNA DERECHA: Colores =====

    _label_ui(col_tipo_der,
              "Color de la Transcripción (Inglés)",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    def elegir_color_ingles():
        color = colorchooser.askcolor(
            title="Elige el color para el Inglés",
            initialcolor=_config_visual["color_ingles"])[1]
        if color:
            _config_visual["color_ingles"] = color
            aplicar_tema_visual()

    btn_ci = tk.Button(col_tipo_der,
                       text="Elegir Color Inglés",
                       command=elegir_color_ingles,
                       bg="#2A2A2A",
                       fg="white",
                       relief="flat")
    _registrar_fuente_ui(btn_ci,
                         tamaño_offset=-1)
    btn_ci.pack(pady=5)

    _label_ui(col_tipo_der, "Color de la Transcripción (Español)",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    def elegir_color_español():
        color = colorchooser.askcolor(
            title="Elige el color para el Español",
            initialcolor=_config_visual["color_español"])[1]
        if color:
            _config_visual["color_español"] = color
            aplicar_tema_visual()

    btn_ce = tk.Button(col_tipo_der,
                       text="Elegir Color Español",
                       command=elegir_color_español,
                       bg="#2A2A2A",
                       fg="white",
                       relief="flat")
    _registrar_fuente_ui(btn_ce, tamaño_offset=-1)
    btn_ce.pack(pady=5)

    _label_ui(col_tipo_der,
              "Color de la Traducción",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(15, 5))

    def elegir_color_traduccion():
        color = colorchooser.askcolor(
            title="Elige el color para la Traducción",
            initialcolor=_config_visual.get("color_traduccion", "#999999"))[1]
        if color:
            _config_visual["color_traduccion"] = color
            aplicar_tema_visual()

    btn_ct = tk.Button(col_tipo_der,
                       text="Elegir Color Traducción",
                       command=elegir_color_traduccion,
                       bg="#2A2A2A",
                       fg="white",
                       relief="flat")
    _registrar_fuente_ui(btn_ct, tamaño_offset=-1)
    btn_ct.pack(pady=5)

    actualizar_preview_widget()

    
    # -----------------------------------------------------------------------
    # PESTAÑA 3: Accesibilidad
    # -----------------------------------------------------------------------
    tab_accesibilidad = tk.Frame(notebook, bg="#121212")
    notebook.add(tab_accesibilidad, text="♿ Accesibilidad")

        # --- Modo dislexia ---
    var_dislexia = tk.BooleanVar(value=_config_visual["modo_dislexia"])
    fuentes_dislexia = ["OpenDyslexic", "Atkinson Hyperlegible",
                        "Comic Sans MS", "Verdana"]
    combo_dislexia = ttk.Combobox(
        tab_accesibilidad,
        values=fuentes_dislexia,
        state="readonly" if _config_visual["modo_dislexia"] else "disabled")
    combo_dislexia.set(_config_visual["fuente_dislexia"])

    def toggle_dislexia():
        _config_visual["modo_dislexia"] = var_dislexia.get()
        combo_dislexia.config(
            state="readonly" if var_dislexia.get() else "disabled")
        aplicar_tema_visual()

    chk_dislexia = tk.Checkbutton(tab_accesibilidad,
                                  text="Activar Modo Dislexia",
                                  variable=var_dislexia,
                                  command=toggle_dislexia,
                                  bg="#121212",
                                  fg="white",
                                  selectcolor="#2A2A2A",
                                  activebackground="#121212",
                                  activeforeground="white")
    _registrar_fuente_ui(chk_dislexia, tamaño_offset=-1)
    chk_dislexia.pack(pady=(15, 2))

    combo_dislexia.pack(pady=5)
    combo_dislexia.bind("<<ComboboxSelected>>",
                        lambda e: [
                            _config_visual.update(
                                {"fuente_dislexia": combo_dislexia.get()}),
                            aplicar_tema_visual()
                        ])

        # --- Modo TDAH ---
    var_tdah = tk.BooleanVar(value=_config_visual["modo_tdah"])
    chk_tdah = tk.Checkbutton(tab_accesibilidad,
                              text="Modo TDAH (Enfoque)",
                              variable=var_tdah,
                              command=lambda: [
                                  _config_visual.update({"modo_tdah": var_tdah.get()}),
                                  aplicar_tema_visual()
                              ],
                              bg="#121212",
                              fg="white",
                              selectcolor="#2A2A2A",
                              activebackground="#121212",
                              activeforeground="white")
    _registrar_fuente_ui(chk_tdah, tamaño_offset=-1)
    chk_tdah.pack(pady=2)

        # --- Visión cansada ---
    var_cansada = tk.BooleanVar(value=_config_visual["modo_vision_cansada"])
    chk_cansada = tk.Checkbutton(tab_accesibilidad,
                                 text="Modo Visión Cansada (Bajo Contraste)",
                                 variable=var_cansada,
                                 command=lambda: [
                                     _config_visual.update(
                                         {"modo_vision_cansada": var_cansada.get()}),
                                     aplicar_tema_visual()
                                 ],
                                 bg="#121212",
                                 fg="white",
                                 selectcolor="#2A2A2A",
                                 activebackground="#121212",
                                 activeforeground="white")
    _registrar_fuente_ui(chk_cansada, tamaño_offset=-1)
    chk_cansada.pack(pady=2)

        # --- Daltonismo rojo-verde ---
    var_daltonismo_rv = tk.BooleanVar(value=_config_visual["modo_daltonismo_rv"])
    chk_dalt_rv = tk.Checkbutton(tab_accesibilidad,
                                 text="Daltonismo Rojo-Verde",
                                 variable=var_daltonismo_rv,
                                 command=lambda: [
                                     _config_visual.update(
                                         {"modo_daltonismo_rv": var_daltonismo_rv.get()}),
                                     aplicar_tema_visual()
                                 ],
                                 bg="#121212",
                                 fg="white",
                                 selectcolor="#2A2A2A",
                                 activebackground="#121212",
                                 activeforeground="white")
    _registrar_fuente_ui(chk_dalt_rv, tamaño_offset=-1)
    chk_dalt_rv.pack(pady=2)

        # --- Daltonismo amarillo-azul ---
    var_daltonismo_aa = tk.BooleanVar(value=_config_visual["modo_daltonismo_aa"])
    chk_dalt_aa = tk.Checkbutton(tab_accesibilidad,
                                 text="Daltonismo Amarillo-Azul",
                                 variable=var_daltonismo_aa,
                                 command=lambda: [
                                     _config_visual.update(
                                         {"modo_daltonismo_aa": var_daltonismo_aa.get()}),
                                     aplicar_tema_visual()
                                 ],
                                 bg="#121212",
                                 fg="white",
                                 selectcolor="#2A2A2A",
                                 activebackground="#121212",
                                 activeforeground="white")
    _registrar_fuente_ui(chk_dalt_aa, tamaño_offset=-1)
    chk_dalt_aa.pack(pady=2)

    var_deteccion_idioma = tk.BooleanVar(value=_config_visual.get("deteccion_automatica_idioma", True))
    chk_deteccion = tk.Checkbutton(tab_accesibilidad,
                                   text="Detección automática de idioma",
                                   variable=var_deteccion_idioma,
                                   command=lambda: establecer_deteccion_automatica(var_deteccion_idioma.get()),
                                   bg="#121212",
                                   fg="white",
                                   selectcolor="#2A2A2A",
                                   activebackground="#121212",
                                   activeforeground="white")
    _registrar_fuente_ui(chk_deteccion, tamaño_offset=-1)
    chk_deteccion.pack(pady=2)
    _label_ui(tab_accesibilidad, "Método de detección por voz", tamaño_offset=0,
              bg="#121212", fg="white").pack(pady=(8, 2))
    selector_voz = ttk.Combobox(tab_accesibilidad, state="readonly",
                                values=tuple(METODOS_VOZ.values()), width=27)
    selector_voz.set(METODOS_VOZ[_metodo_voz()])
    selector_voz.bind("<<ComboboxSelected>>", lambda event:
                     _seleccionar_metodo_voz(tuple(METODOS_VOZ)[selector_voz.current()]))
    selector_voz.pack(pady=(0, 5))

    actualizar_preview_widget()
    guardar_configuracion()

    _aplicar_colores_botones(ventana_ajustes)

    # -----------------------------------------------------------------------
    # PESTAÑA 4: Acerca de
    # -----------------------------------------------------------------------

    tab_motor = tk.Frame(notebook, bg="#121212")
    notebook.add(tab_motor, text="Motor y atajos")
    selector_motor = ttk.Checkbutton(
        tab_motor, text="Subtítulos de Windows (EN) y Chrome (ES)",
        variable=var_motor_subtitulos, command=lambda:
        cambiar_motor_subtitulos(var_motor_subtitulos.get()))
    selector_motor.pack(padx=12, pady=(12, 4), anchor="w")
    ttk.Label(tab_motor, text="Activa ambos subtítulos. Terpi lee inglés de Windows y español de Chrome en paralelo.",
              wraplength=420).pack(padx=12, pady=(0, 10), anchor="w")
    tabla = ttk.Frame(tab_motor)
    tabla.pack(fill="x", padx=12)
    valores = ("Sin asignar", *ACCIONES_ATAJO.values())
    acciones_por_rotulo = {rotulo: accion for accion, rotulo in ACCIONES_ATAJO.items()}
    selectores = {}

    def sincronizar_atajos():
        for tecla, combo in selectores.items():
            combo.set(ACCIONES_ATAJO.get(_atajos_activos()[tecla], "Sin asignar"))

    def cambiar_atajo(tecla):
        _asignar_atajo(tecla, acciones_por_rotulo.get(selectores[tecla].get()))
        sincronizar_atajos()

    for indice, tecla in enumerate(ATAJOS_FUNCION):
        columna, fila = divmod(indice, 6)
        ttk.Label(tabla, text=tecla).grid(row=fila, column=2 * columna, padx=(3, 5), pady=3)
        combo = ttk.Combobox(tabla, state="readonly", width=17, values=valores)
        combo.grid(row=fila, column=2 * columna + 1, padx=(0, 8), pady=3, sticky="ew")
        tabla.columnconfigure(2 * columna + 1, weight=1)
        selectores[tecla] = combo
        combo.bind("<<ComboboxSelected>>", lambda event, tecla=tecla: cambiar_atajo(tecla))
    sincronizar_atajos()

    tab_acerca = tk.Frame(notebook, bg="#121212")
    notebook.add(tab_acerca, text="ℹ️ Acerca de")

    _label_ui(tab_acerca, "Terpi",
              tamaño_offset=+7,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(40, 0))
    _label_ui(tab_acerca,
              f"Versión {VERSION_TERPI}",
              tamaño_offset=0,
              bg="#121212",
              fg="#BBBBBB").pack(pady=(0, 3))
    _label_ui(tab_acerca,
              f"Licencia {LICENCIA_TERPI}",
              tamaño_offset=0,
              bg="#121212",
              fg="#BBBBBB").pack(pady=(0, 20))

    ttk.Separator(tab_acerca,
                  orient="horizontal").pack(fill="x",
                                            padx=40,
                                            pady=15)

    _label_ui(tab_acerca,
              "Comentarios, sugerencias y reportes de bugs:",
              tamaño_offset=0,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(10, 5))

    def _abrir_url_ajustes(url):
        import webbrowser
        webbrowser.open(url)

    frame_soporte = tk.Frame(tab_acerca,
                             bg="#121212")
    frame_soporte.pack(pady=5)

    btn_github = tk.Button(frame_soporte,
                           text="GitHub Issues",
                           command=lambda: _abrir_url_ajustes(URL_GITHUB_ISSUES),
                           bg="#2A2A2A",
                           fg="white",
                           activebackground="#3A3A3A",
                           activeforeground="white",
                           relief="flat",
                           padx=12,
                           pady=5)
    _registrar_fuente_ui(btn_github,
                         tamaño_offset=-1)
    btn_github.pack(side="left",
                    padx=3)

    btn_facebook = tk.Button(frame_soporte,
                             text="Facebook",
                             command=lambda: _abrir_url_ajustes(URL_FACEBOOK),
                             bg="#2A2A2A",
                             fg="white",
                             activebackground="#3A3A3A",
                             activeforeground="white",
                             relief="flat",
                             padx=12,
                             pady=5)
    _registrar_fuente_ui(btn_facebook,
                         tamaño_offset=-1)
    btn_facebook.pack(side="left",
                      padx=3)

    btn_email = tk.Button(frame_soporte,
                          text="Correo electronico",
                          command=lambda: _abrir_url_ajustes(f"mailto:{EMAIL_CONTACTO}?subject=Terpi%20v{VERSION_TERPI}"),
                          bg="#2A2A2A",
                          fg="white",
                          activebackground="#3A3A3A",
                          activeforeground="white",
                          relief="flat",
                          padx=12,
                          pady=5)
    _registrar_fuente_ui(btn_email,
                         tamaño_offset=-1)
    btn_email.pack(side="left",
                   padx=3)

    _label_ui(tab_acerca,
              EMAIL_CONTACTO,
              tamaño_offset=-2,
              bg="#121212",
              fg="#777777").pack(pady=(5, 20))

    ttk.Separator(tab_acerca,
                  orient="horizontal").pack(fill="x",
                                            padx=40,
                                            pady=15)

    btn_info = tk.Button(tab_acerca,
                         text="ℹ️ Más información y créditos",
                         command=abrir_info_completa,
                         bg="#FF8800",
                         fg="#000000",
                         activebackground="#FFA033",
                         activeforeground="#000000",
                         relief="flat",
                         font=("Segoe UI", 11, "bold"),
                         padx=20,
                         pady=8)
    btn_info._color_fijo = True
    btn_info.pack(pady=10)

    
def abrir_info_completa():
    global _info_completa_ref

    if _info_completa_ref is not None and _info_completa_ref.winfo_exists():
        _info_completa_ref.lift()
        _info_completa_ref.focus_force()
        return

    info = tk.Toplevel(ventana)
    _info_completa_ref = info
    info.title("Acerca de Terpi")
    info.geometry("620x760")
    info.configure(bg="#121212")
    info.transient(ventana)
    info.grab_set()

    canvas = tk.Canvas(info,
                       bg="#121212",
                       highlightthickness=0,
                       bd=0)
    scroll = ttk.Scrollbar(info,
                           orient="vertical",
                           command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right",
                fill="y")
    canvas.pack(side="left",
                fill="both",
                expand=True)

    inner = tk.Frame(canvas,
                     bg="#121212")
    canvas.create_window((0, 0),
                         window=inner,
                         anchor="nw",
                         width=600)

    def _on_inner_configure(event):
        canvas.configure(scrollregion=canvas.bbox("all"))
    inner.bind("<Configure>", _on_inner_configure)

    def _on_mousewheel(event):
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_destroy(event):
        canvas.unbind_all("<MouseWheel>")

    canvas.bind_all("<MouseWheel>", _on_mousewheel)
    info.bind("<Destroy>", _on_destroy)

    def _abrir_url(url):
        import webbrowser
        webbrowser.open(url)

    # 1. BIENVENIDA
    
    ruta_bienvenida = os.path.join(CARPETA_PROGRAMA, "assets", "ami_bienvenida.png")
    if os.path.exists(ruta_bienvenida):
        try:
            from PIL import Image, ImageTk
            img = Image.open(ruta_bienvenida)
            img.thumbnail((280, 280), Image.Resampling.LANCZOS)
            foto = ImageTk.PhotoImage(img)
            lbl = tk.Label(inner, image=foto, bg="#121212", bd=0)
            lbl.image = foto
            lbl.pack(pady=(20, 10))
        except Exception as e:
            log.warning("No se pudo cargar ami_bienvenida.png: %s", e)

    _label_ui(inner, "Bienvenido/a a Terpi",
              tamaño_offset=+5,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(5, 15))

    # 2. FILOSOFÍA
    
    ttk.Separator(inner, orient="horizontal").pack(fill="x", padx=40, pady=10)

    _label_ui(inner, "Filosofía", tamaño_offset=+2, estilo="bold",
              bg="#121212", fg="white").pack(pady=(10, 5))

    texto_filosofia = (
        "Terpi es freeware: gratis, para siempre. No hay versión "
        "\"premium\", no hay funciones bloqueadas, no hay trampa, "
        "ni compromiso. Terpi nace libre, para quien lo necesite. \n\n"
        "Es open source: el código está en GitHub y puedes estudiarlo, "
        "modificarlo o mejorarlo. Si haces una versión mejor, sólo pido que "
        "la compartas de manera gratuita, siguiendo el espíritu de Terpi. \n\n"
        "Es de intérpretes, para intérpretes: nació de la necesidad real "
        "de quienes trabajamos con audio en vivo; de mi según mis capacidades, "
        "a todos ustedes, de acuerdo a nuestras necesidades. \n\n"
    )
    _label_ui(inner,
              texto_filosofia,
              tamaño_offset=-2,
              bg="#121212",
              fg="#CCCCCC",
              justify="left",
              wraplength=500).pack(padx=40, pady=5)

    # 3. CRÉDITOS
    
    ttk.Separator(inner, orient="horizontal").pack(fill="x", padx=40, pady=15)

    ruta_pulgar = os.path.join(CARPETA_PROGRAMA, "assets", "ami_pulgar.png")
    if os.path.exists(ruta_pulgar):
        try:
            from PIL import Image, ImageTk
            img = Image.open(ruta_pulgar)
            img.thumbnail((200, 200), Image.Resampling.LANCZOS)
            foto = ImageTk.PhotoImage(img)
            lbl = tk.Label(inner, image=foto, bg="#121212", bd=0)
            lbl.image = foto
            lbl.pack(pady=(10, 5))
        except Exception as e:
            log.warning("No se pudo cargar ami_pulgar.png: %s", e)

    _label_ui(inner,
              "¿Te gustó Terpi?",
              tamaño_offset=+2,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(5, 5))

    _label_ui(inner,
              "Terpi existe gracias a estas herramientas:",
              tamaño_offset=0,
              bg="#121212",
              fg="#CCCCCC").pack(pady=(0, 10))

    for nombre, creador, desc, lic in [
        ("Vosk", "Alpha Cephei", "Reconocimiento de voz offline", "Apache 2.0"),
        ("Argos Translate", "Argos Open Tech", "Traducción offline", "GPL-3.0"),
        ("Punctuators", "1-800-BAD-CODE", "Puntuación automática", "MIT"),
        ("pyaudiowpatch", "s0d3s", "Captura de audio WASAPI", "MIT"),
        ("Pillow", "Fredrik Lundh / Jeffrey A. Clark", "Procesamiento de imágenes", "HPND"),
        ("NumPy", "NumPy Developers", "Procesamiento numérico", "BSD-3-Clause"),
        ("Python", "Python Software Foundation", "El lenguaje", "PSF License"),
        ("Tkinter", "Python Software Foundation", "Interfaz gráfica", "PSF License"),
        ("Topaz A500", "rewtnull", "Fuente del tema TerpiAmiga", "GPL-FE"),
        ("Jost", "Owen Earl", "Fuente de la interfaz", "OFL"),
        ("VT323", "Peter Hull", "Fuente del tema Cassette Futurism", "OFL"),
        ("Merriweather", "Eben Sorkin", "Fuente del área de texto", "OFL"),
        ("VoxLingua107", "Autores originales: Jörgen Valk y Tanel Alumäe (SpeechBrain)", "Clasificador de voz", "CC BY 4.0"),
        ("VoxLingua107", "Conversion y optimización ONNX: Christopher Thompson (Vernacula)", "Clasificador de voz", "Apache 2.0"),
        ("Silero VAD", "Silero Team", "Modelo de detección de actividad vocal", "MIT"),
        ("ONNX Runtime", "Microsoft y coolaboradores", "Motor de inferencia local para modelos de IA", "MIT"),
        ("Terpi utiliza el modelo ONNX sin modificaciones", "", "", "")
    ]:
        fila = tk.Frame(inner,
                        bg="#121212")
        fila.pack(fill="x",
                  padx=40,
                  pady=1)
        _label_ui(fila,
                  f"• {nombre}",
                  tamaño_offset=-2, 
                  bg="#121212",
                  fg="#E0E0E0",
                  anchor="w").pack(side="left")
        _label_ui(fila, f" — {creador}",
                  tamaño_offset=-2, 
                  bg="#121212",
                  fg="#AAAAAA").pack(side="left")
        _label_ui(fila,
                  f" · {desc} ({lic})",
                  tamaño_offset=-2, 
                  bg="#121212",
                  fg="#777777").pack(side="left")

    # 4. AGRADECIMIENTOS
    
    ttk.Separator(inner,
                  orient="horizontal").pack(fill="x",
                                            padx=40,
                                            pady=15)

    _label_ui(inner,
              "Agradecimientos",
              tamaño_offset=+2,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(10, 5))

    texto_agradecimientos = (
        "A la comunidad de intérpretes en español, que recibió este "
        "proyecto con los brazos abiertos por lo que es, quienes me expresaron "
        "sus comentarios, y me ayudaron a formar Terpi un paso a la vez. Así"
        "como a los moderadores del grupo Memeline, que no me cerraron la puerta"
        "en la cara cuando publiqué Terpi la primera vez, cuando solo era Transcriptor \n\n"
        "A los desarrolladores de Vosk, Argos, Punctuators, PortAudio "
        "y todos los proyectos de código abierto que hacen posible que "
        "una sola persona, parada en hombros de gigantes, pueda construir algo así. \n\n"
        "A la Commodore Amiga y la cultura freeware de los 90s, que no solo "
        "me dieron programas que usé y disfruté de manera gratuita, si no que me "
        "infundieron el deseo de darle a la comunidad lo que la comunidad "
        "en su momento me dió a mi, así como darme una identidad visual. \n\n"
    )
    _label_ui(inner,
              texto_agradecimientos,
              tamaño_offset=-2,
              bg="#121212",
              fg="#CCCCCC",
              justify="left",
              wraplength=500).pack(padx=40, pady=5)

    # 5. DONACIONES
    def _formatear_clabe(clabe):
        clabe = clabe.replace(" ", "")
        if len(clabe) != 18:
            return clabe
        return f"{clabe[0:4]} {clabe[4:8]} {clabe[8:12]} {clabe[12:16]} {clabe[16:18]}"

    ttk.Separator(inner, orient="horizontal").pack(fill="x", padx=40, pady=15)

    ruta_cajita = os.path.join(CARPETA_PROGRAMA, "assets", "ami_cajita.png")
    if os.path.exists(ruta_cajita):
        try:
            from PIL import Image, ImageTk
            img = Image.open(ruta_cajita)
            img.thumbnail((180, 180), Image.Resampling.LANCZOS)
            foto = ImageTk.PhotoImage(img)
            lbl = tk.Label(inner, image=foto, bg="#121212", bd=0)
            lbl.image = foto
            lbl.pack(pady=(10, 5))
        except Exception as e:
            log.warning("No se pudo cargar ami_cajita.png: %s", e)

    _label_ui(inner,
              "¿Te resultó útil Terpi?",
              tamaño_offset=+2,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(5, 5))
    _label_ui(inner,
              "Es gratis y siempre lo será. Si quieres apoyar el desarrollo:",
              tamaño_offset=-1,
              bg="#121212",
              fg="#CCCCCC").pack(pady=(0, 10))

    frame_don = tk.Frame(inner,
                         bg="#121212")
    frame_don.pack(pady=5)

    _label_ui(inner, "Transferencia directa (SPEI):",
              tamaño_offset=-1,
              bg="#121212",
              fg="#CCCCCC").pack(pady=(15, 3))

    frame_clabe = tk.Frame(inner,
                           bg="#121212")
    frame_clabe.pack(pady=3)

    _label_ui(frame_clabe, (f"CLABE: {_formatear_clabe(CLABE_DONACIONES)}", ...),
              tamaño_offset=-1,
              bg="#121212",
              fg="#E0E0E0"
              ).pack(side="left", padx=5)

    def _copiar_clabe():
        try:
            info.clipboard_clear()
            info.clipboard_append(CLABE_DONACIONES)
            btn_copiar.config(text="✅ Copiado")
            info.after(2000, lambda: btn_copiar.config(text="Copiar"))
        except Exception as e:
            log.warning("Error copiando CLABE: %s", e)

    btn_copiar = tk.Button(frame_clabe,
                           text="Copiar",
                           command=_copiar_clabe,
                           bg="#2A2A2A",
                           fg="white",
                           activebackground="#3A3A3A",
                           activeforeground="white",
                           relief="flat",
                           padx=8,
                           pady=3)
    _registrar_fuente_ui(btn_copiar,
                         tamaño_offset=-2)
    btn_copiar.pack(side="left",
                    padx=5)

    _label_ui(inner, f"Beneficiario: Ivan Santiago Cacho Cordova",
              tamaño_offset=-2,
              bg="#121212",
              fg="#888888").pack(pady=(3, 15))
    frame_don = tk.Frame(inner, bg="#121212")
        
    frame_don.pack(pady=5)

    btn_paypal = tk.Button(frame_don,
                           text="Donar con PayPal",
                           command=lambda: _abrir_url(URL_PAYPAL),
                           bg="#0070BA",
                           fg="#FFFFFF",
                           activebackground="#005EA6",
                           activeforeground="#FFFFFF",
                           relief="flat",
                           font=("Segoe UI", 10, "bold"),
                           padx=20,
                           pady=8)
    btn_paypal._color_fijo = True
    btn_paypal.pack(side="left", padx=3)

    # 6. CIERRE
    
    ttk.Separator(inner, orient="horizontal").pack(fill="x", padx=40, pady=15)

    ruta_cansada = os.path.join(CARPETA_PROGRAMA, "assets", "ami_cansada.png")
    if os.path.exists(ruta_cansada):
        try:
            from PIL import Image, ImageTk
            img = Image.open(ruta_cansada)
            img.thumbnail((320, 320), Image.Resampling.LANCZOS)
            foto = ImageTk.PhotoImage(img)
            lbl = tk.Label(inner, image=foto, bg="#121212", bd=0)
            lbl.image = foto
            lbl.pack(pady=(10, 10))
        except Exception as e:
            log.warning("No se pudo cargar ami_cansada.png: %s", e)

    _label_ui(inner,
              "The horrors persist, but so do we.",
              tamaño_offset=+1,
              estilo="italic",
              bg="#121212",
              fg="#CCCCCC").pack(pady=(5, 15))

    # 7. DESPEDIDA

    _label_ui(inner,
              "¡Gracias por usar Terpi!",
              tamaño_offset=+3,
              estilo="bold",
              bg="#121212",
              fg="white").pack(pady=(10, 20))

    btn_cerrar = tk.Button(inner,
                           text="Cerrar",
                           command=info.destroy,
                           bg="#2A2A2A",
                           fg="white",
                           activebackground="#3A3A3A",
                           activeforeground="white",
                           relief="flat",
                           padx=20, pady=6)
    
    _registrar_fuente_ui(btn_cerrar, tamaño_offset=-1)
    btn_cerrar.pack(pady=(0, 30))



    _aplicar_colores_botones(info)

# ---------------------------------------------------------------------------
# Construcción de la UI
# ---------------------------------------------------------------------------
def mostrar_bienvenida():
    if frame_bienvenida is not None:
        if not frame_bienvenida.winfo_manager():
            frame_bienvenida.place(relx=0.5,
                                   rely=0.5,
                                   anchor="center",
                                   relwidth=0.9)
            
def ocultar_bienvenida():
    if frame_bienvenida is not None:
        frame_bienvenida.place_forget()

def actualizar_bienvenida():
    if frame_bienvenida is None:
        return

    hay_parcial = any(panel.compare("parcial_inicio", "<", "end-1c")
                      for panel in _paneles_activos())
    if historial or hay_parcial:
        ocultar_bienvenida()
    else:
        mostrar_bienvenida()
def ocultar_panel_superior():
    frame_panel_superior.pack_forget()
    label_estado.pack_forget()
    frame_panel_inferior.pack_forget()


def mostrar_panel_superior():
    frame_panel_superior.pack(fill="x",
                              padx=0,
                              pady=0,
                              before=zona_transcripcion)
    label_estado.pack(anchor="w",
                      padx=20,
                      before=zona_transcripcion)

    frame_panel_inferior.pack(side="bottom",
                              fill="x",
                              padx=20,
                              pady=(0, 8),
                              before=zona_transcripcion)


def _atajos_activos():
    atajos = ATAJOS_PREDETERMINADOS.copy()
    guardados = _config_visual["atajos_funcion"]
    if isinstance(guardados, dict):
        usados = set()
        for tecla in ATAJOS_FUNCION:
            accion = guardados.get(tecla, atajos[tecla])
            if isinstance(accion, str) and accion in ACCIONES_ATAJO and accion not in usados:
                atajos[tecla] = accion
                usados.add(accion)
            else:
                atajos[tecla] = None
    return atajos


def _tecla_accion(accion):
    return next((tecla for tecla, valor in _atajos_activos().items() if valor == accion), "")


def _con_atajo(titulo, accion):
    tecla = _tecla_accion(accion)
    return f"{titulo} ({tecla})" if tecla else titulo


def _actualizar_rotulos_atajos():
    for accion, (widget, titulo) in _rotulos_atajos.items():
        widget.configure(text=_con_atajo(titulo, accion))
    for widget, titulo, accion, activo in (
        (chk_traduccion, "🌐 Traducción", "traduccion", TRADUCCION_ACTIVA),
        (chk_puntuacion, "✒️ Puntuación", "puntuacion", PUNTUACION_ACTIVA),
    ):
        widget.configure(text=f"{_con_atajo(titulo, accion)}: {'ON' if activo else 'OFF'}")
    btn_sin_bordes.config(text=_con_atajo(
        "Mostrar bordes" if _marco_normal is not None else "Sin bordes", "bordes"))
    for i, vista in enumerate(("unica", "dividida", "separadas")):
        _menu_vistas.entryconfigure(i, accelerator=_tecla_accion(vista))
    partes = [f"{tecla}: {ACCIONES_ATAJO[accion]}" for tecla, accion in _atajos_activos().items()
              if accion in ("limpiar", "fuente", "motor")]
    if not _config_visual["motor_subtitulos"]:
        partes.append("Espacio: Cambiar idioma")
    partes.append("Ctrl+rueda: Tamaño")
    label_atajos.config(text=" | ".join(partes))


def _asignar_atajo(tecla, accion):
    atajos = _atajos_activos()
    tecla_idioma = _tecla_accion("idioma")
    anterior = atajos[tecla]
    if accion == anterior:
        return
    if accion is not None:
        otra = _tecla_accion(accion)
        if otra:
            atajos[otra] = anterior
    atajos[tecla] = accion
    _config_visual["atajos_funcion"] = atajos
    _actualizar_rotulos_atajos()
    if tecla_idioma != _tecla_accion("idioma"):
        liberar_atajo_global()
        registrar_atajo_global()
    guardar_configuracion()


def _ejecutar_atajo(accion, event):
    if accion is None:
        return
    if _edicion is not None and event.widget is _edicion["campo"] and event.keysym == "space":
        return
    if accion == "cerrar":
        return _cerrar_aplicacion(reiniciar=bool(event.state & 0x0001))
    if accion in NOMBRES_VISTA:
        return establecer_vista(accion)
    if accion == "motor":
        return cambiar_motor_subtitulos()
    if accion == "fuente":
        refrescar_lista_dispositivos()
        return "break"
    acciones = {"limpiar": limpiar_conversacion, "traduccion": alternar_traduccion_teclado,
                "puntuacion": alternar_puntuacion_teclado, "idioma": cambiar_idioma,
                "recursos": abrir_recursos,
                "bordes": alternar_sin_bordes}
    acciones[accion](event)
    return "break"


def registrar_atajo_global():
    global _hotkey_thread
    if _config_visual["motor_subtitulos"]:
        return

    if _hotkey_thread is not None:
        if _hotkey_thread.is_alive():
            return

    tecla = _tecla_accion("idioma")
    if not tecla:
        return
    _hotkey_thread = threading.Thread(target=_bucle_atajo_global, args=(tecla,),
                                      name="AtajoGlobal", daemon=True)

    _hotkey_thread.start()

def _bucle_atajo_global(tecla):
    global _hotkey_registrado
    global _hotkey_thread_id

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    mensaje = wintypes.MSG()
    user32.PeekMessageW(ctypes.byref(mensaje), None, 0, 0, 0)
    _hotkey_thread_id = ctypes.windll.kernel32.GetCurrentThreadId()

    _hotkey_registrado = bool(user32.RegisterHotKey( None, HOTKEY_ID, MOD_NOREPEAT, 0x70 + int(tecla[1:]) - 1))

    if not _hotkey_registrado:
        log.warning("No se pudo registrar %s. Error: %d", tecla, ctypes.get_last_error())
        _hotkey_thread_id = None
        return

    log.info("Atajo global %s registrado", tecla)

    try:
        while True:
            resultado = user32.GetMessageW( ctypes.byref(mensaje), None, 0, 0)
            if resultado == 0:
                break
            if resultado == -1:
                log.error("Error en GetMessageW")
                break

            if (mensaje.message == WM_HOTKEY and mensaje.wParam == HOTKEY_ID):
                cola_ui.put(("cambiar_idioma_manual", tecla))

    finally:
        user32.UnregisterHotKey(None, HOTKEY_ID)
        _hotkey_registrado = False
        _hotkey_thread_id = None

        log.info("Atajo global liberado")

def liberar_atajo_global():
    if _hotkey_thread_id is not None:
        ctypes.windll.user32.PostThreadMessageW(_hotkey_thread_id, WM_QUIT, 0, 0)

    if _hotkey_thread is not None:
        _hotkey_thread.join(timeout=1.0)

def establecer_tamaño_texto(tamaño):
    tamaño = max(8, min(32, tamaño))
    if tamaño != _config_visual["tamaño_texto"]:
        _config_visual["tamaño_texto"] = tamaño
        var_tamaño_texto.set(tamaño)
        aplicar_tema_visual()


def _zoom_con_rueda(event):
    if event.delta:
        pasos = max(1, abs(event.delta) // 120)
        establecer_tamaño_texto(var_tamaño_texto.get() + (pasos if event.delta > 0 else -pasos))
    return "break"


def _interlineado():
    valor = _config_visual["interlineado_px"]
    return valor if valor is not None else (6 if _config_visual["modo_tdah"] else 4)


def _aplicar_interlineado(panel):
    espacio = _interlineado()
    panel.configure(spacing1=0, spacing2=espacio, spacing3=espacio)
    panel.tag_configure("espacio_traduccion", spacing1=_config_visual["espacio_traduccion_px"])
    panel.tag_configure("espacio_cambio_idioma", spacing1=_config_visual["espacio_cambio_idioma_px"])
    panel.tag_configure("espacio_mismo_idioma", spacing1=_config_visual["espacio_mismo_idioma_px"])


def establecer_interlineado(valor):
    valor = max(0, min(24, valor))
    if valor != _interlineado():
        _config_visual["interlineado_px"] = valor
        aplicar_tema_visual()


def _interlineado_con_rueda(event):
    if event.delta:
        pasos = max(1, abs(event.delta) // 120)
        establecer_interlineado(_interlineado() + (pasos if event.delta > 0 else -pasos))
    return "break"


def _detener_desplazamiento():
    global _desplazamiento
    if _desplazamiento is not None:
        estado, _desplazamiento = _desplazamiento, None
        estado["panel"].after_cancel(estado["tarea"])
        estado["panel"].configure(cursor=estado["cursor"])


def _paso_desplazamiento(distancia, sostenido):
    exceso = max(0, abs(distancia) - 8)
    paso = min(72, (exceso + 3) // 4)
    return (paso if distancia >= 0 else -paso) * (2 if sostenido else 1)


def _iniciar_desplazamiento(event):
    global _desplazamiento
    if _desplazamiento is not None:
        _detener_desplazamiento()
        return "break"
    panel = event.widget
    panel.focus_set()
    estado = {"panel": panel, "origen": event.y_root, "sostenido": True,
              "arrastrado": False, "cursor": panel.cget("cursor")}
    _desplazamiento = estado
    panel.configure(cursor="sb_v_double_arrow")

    def avanzar():
        estado["tarea"] = panel.after(25, avanzar)
        if not panel.winfo_ismapped():
            _detener_desplazamiento()
            return
        distancia = panel.winfo_pointery() - estado["origen"]
        paso = _paso_desplazamiento(distancia, estado["sostenido"])
        if paso:
            if estado["sostenido"]:
                estado["arrastrado"] = True
            panel.yview_scroll(paso, "pixels")

    estado["tarea"] = panel.after(25, avanzar)
    return "break"


def _mover_con_rueda_presionada(event):
    estado = _desplazamiento
    if estado is not None and estado["panel"] is event.widget and estado["sostenido"]:
        if abs(event.y_root - estado["origen"]) > 8:
            estado["arrastrado"] = True
    return "break"


def _soltar_rueda(event):
    estado = _desplazamiento
    if estado is not None and estado["panel"] is event.widget and estado["sostenido"]:
        if estado["arrastrado"] or abs(event.y_root - estado["origen"]) > 8:
            _detener_desplazamiento()
        else:
            estado["sostenido"] = False
    return "break"


def _desplazar_con_tecla(event):
    if event.widget in _paneles_activos():
        panel = event.widget
    elif isinstance(event.widget, (tk.Text, tk.Entry, tk.Scale, ttk.Entry)):
        return
    else:
        panel = _panel_para_idioma(IDIOMA)
    _detener_desplazamiento()
    if event.keysym in ("Home", "End"):
        panel.yview_moveto(0 if event.keysym == "Home" else 1)
    else:
        panel.yview_scroll(-1 if event.keysym == "Prior" else 1, "pages")
    return "break"


def _api_marco():
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    api.GetAncestor.restype = wintypes.HWND
    api.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
    api.GetWindowLongW.restype = ctypes.c_long
    api.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
    api.SetWindowLongW.restype = ctypes.c_long
    api.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    api.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    api.MonitorFromRect.argtypes = (ctypes.POINTER(wintypes.RECT), wintypes.DWORD)
    api.MonitorFromRect.restype = wintypes.HMONITOR
    api.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT)
    return api, api.GetAncestor(ventana.winfo_id(), 2)  # GA_ROOT


def _rectangulo_marco(api, hwnd):
    rect = wintypes.RECT()
    if not api.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    return rect


def _ajustar_altura_minima(api, hwnd):
    exterior = _rectangulo_marco(api, hwnd)
    interior = wintypes.RECT()
    if not api.GetClientRect(hwnd, ctypes.byref(interior)):
        raise ctypes.WinError(ctypes.get_last_error())
    altura_marco = exterior.bottom - exterior.top - (interior.bottom - interior.top)
    ventana.minsize(ventana.minsize()[0], max(1, ALTURA_MINIMA_VENTANA - altura_marco))


def _colocar_marco(api, hwnd, rect, flags=0x14):
    if not api.SetWindowPos(hwnd, None, rect.left, rect.top, rect.right - rect.left,
                            max(ALTURA_MINIMA_VENTANA, rect.bottom - rect.top), flags):
        raise ctypes.WinError(ctypes.get_last_error())


def _guardar_estado_ventana():
    _config_visual["sin_bordes"] = _marco_normal is not None
    if _marco_normal is None:
        _config_visual["geometria_ventana"] = ventana.geometry()
    else:
        api, hwnd, _ = _marco_normal
        rect = _rectangulo_marco(api, hwnd)
        _config_visual["rectangulo_sin_bordes"] = [rect.left, rect.top, rect.right, rect.bottom]


def _restaurar_marco_guardado():
    api, hwnd = _api_marco()
    _ajustar_altura_minima(api, hwnd)
    if _config_visual["sin_bordes"]:
        guardado = _config_visual["rectangulo_sin_bordes"]
        alternar_sin_bordes()
        if (isinstance(guardado, list) and len(guardado) == 4
                and all(type(valor) is int for valor in guardado)):
            rect = wintypes.RECT(*guardado)
            if rect.right > rect.left and rect.bottom > rect.top and api.MonitorFromRect(ctypes.byref(rect), 0):
                _colocar_marco(api, hwnd, rect)
        _guardar_estado_ventana()
        guardar_configuracion()


def _cambiar_estilo_marco(api, hwnd, estilo):
    rect = _rectangulo_marco(api, hwnd)
    ctypes.set_last_error(0)
    if not api.SetWindowLongW(hwnd, -16, estilo) and ctypes.get_last_error():  # GWL_STYLE
        raise ctypes.WinError(ctypes.get_last_error())
    _colocar_marco(api, hwnd, rect, flags=0x34)
    _ajustar_altura_minima(api, hwnd)
    _colocar_marco(api, hwnd, rect)


def _crear_tirador(api, hwnd, borde, cursor, **posicion):
    tirador = tk.Frame(ventana, cursor=cursor, bg=_config_visual["fondo_ventana"])
    arrastre = None

    def iniciar(event):
        nonlocal arrastre
        rect = _rectangulo_marco(api, hwnd)
        arrastre = rect, event.x_root, event.y_root

    def mover(event):
        if arrastre is None:
            return
        rect, x, y = arrastre
        dx, dy = event.x_root - x, event.y_root - y
        izquierda, arriba, derecha, abajo = rect.left, rect.top, rect.right, rect.bottom
        if borde == "mover":
            izquierda, derecha = izquierda + dx, derecha + dx
            arriba, abajo = arriba + dy, abajo + dy
        else:
            minimo_ancho = ventana.minsize()[0]
            if "i" in borde:
                izquierda = min(izquierda + dx, derecha - max(280, minimo_ancho))
            if "d" in borde:
                derecha = max(derecha + dx, izquierda + max(280, minimo_ancho))
            if "b" in borde:
                abajo = max(abajo + dy, arriba + ALTURA_MINIMA_VENTANA)
        api.SetWindowPos(hwnd, None, izquierda, arriba, derecha - izquierda, abajo - arriba, 0x14)

    def soltar(event):
        nonlocal arrastre
        arrastre = None

    tirador.bind("<ButtonPress-1>", iniciar)
    tirador.bind("<B1-Motion>", mover)
    tirador.bind("<ButtonRelease-1>", soltar)
    tirador.place(**posicion)
    _tiradores.append(tirador)


def _aplicar_siempre_encima():
    encima = _marco_normal is not None and _config_visual["sin_bordes_siempre_encima"]
    ventana.attributes("-topmost", bool(encima))


def alternar_sin_bordes(event=None):
    global _marco_normal
    _cerrar_edicion()
    _detener_desplazamiento()
    _soltar_cuadro()
    if _marco_normal is None:
        if ventana.state() == "zoomed":
            ventana.state("normal")
            ventana.update_idletasks()
        api, hwnd = _api_marco()
        estilo = api.GetWindowLongW(hwnd, -16)
        _cambiar_estilo_marco(api, hwnd, estilo & ~0xC40000)  # WS_CAPTION | WS_THICKFRAME
        _marco_normal = api, hwnd, estilo
        ocultar_panel_superior()
        zona_transcripcion.pack_configure(padx=5, pady=5)
        _crear_tirador(api, hwnd, "mover", "fleur", x=0, y=0, relwidth=1, height=5)
        _crear_tirador(api, hwnd, "i", "sb_h_double_arrow", x=0, y=5, width=5, relheight=1, height=-10)
        _crear_tirador(api, hwnd, "d", "sb_h_double_arrow", relx=1, x=-5, y=5,
                      width=5, relheight=1, height=-10)
        _crear_tirador(api, hwnd, "b", "sb_v_double_arrow", x=0, rely=1, y=-5, relwidth=1, height=5)
        _crear_tirador(api, hwnd, "ib", "size_ne_sw", x=0, rely=1, y=-7, width=7, height=7)
        _crear_tirador(api, hwnd, "db", "size_nw_se", relx=1, x=-7, rely=1, y=-7, width=7, height=7)
    else:
        _cambiar_estilo_marco(*_marco_normal)
        _marco_normal = None
        for tirador in _tiradores:
            tirador.destroy()
        _tiradores.clear()
        zona_transcripcion.pack_configure(padx=20, pady=(5, 15))
        mostrar_panel_superior()
    _distribuir_paneles()
    _aplicar_siempre_encima()
    _guardar_estado_ventana()
    guardar_configuracion()
    return "break"


def _salir_sin_bordes(event=None):
    if _marco_normal is not None:
        return alternar_sin_bordes()


def _crear_panel_transcripcion(clave):
    panel = tk.Frame(zona_transcripcion)
    titulo = tk.Label(panel, anchor="w", padx=12)
    _registrar_fuente_ui(titulo, estilo="bold")
    transcripcion = tk.Text(panel, wrap="word", state="disabled", fg="white",
                             padx=15, pady=10, width=1, height=1)
    barra = tk.Scrollbar(panel, command=transcripcion.yview)
    transcripcion.barra_desplazamiento = barra
    transcripcion.configure(yscrollcommand=barra.set)
    barra.pack(side="right", fill="y")
    transcripcion.pack(fill="both", expand=True)
    transcripcion.mark_set("parcial_inicio", "end-1c")
    transcripcion.mark_gravity("parcial_inicio", tk.LEFT)
    transcripcion.tag_configure("pendiente", elide=True)
    transcripcion.tag_configure("original_en_edicion", elide=True)
    _enlazar_edicion_por_doble_clic(transcripcion)
    transcripcion.bind("<Control-MouseWheel>", _zoom_con_rueda)
    transcripcion.bind("<Alt-MouseWheel>", _interlineado_con_rueda)
    transcripcion.bind("<ButtonPress-2>", _iniciar_desplazamiento)
    transcripcion.bind("<B2-Motion>", _mover_con_rueda_presionada)
    transcripcion.bind("<ButtonRelease-2>", _soltar_rueda)
    for tecla in ("Prior", "Next", "Home", "End"):
        transcripcion.bind(f"<{tecla}>", _desplazar_con_tecla)
    transcripcion.bind("<Button-3>", _copiar_seleccion)
    for widget in (panel, titulo, transcripcion, barra):
        widget.bind("<Control-ButtonPress-1>",
                    lambda event: _iniciar_arrastre_cuadro(event, clave), add="+")
        widget.bind("<B1-Motion>", _mover_cuadro, add="+")
        widget.bind("<ButtonRelease-1>", _soltar_cuadro, add="+")
    return panel, titulo, transcripcion


def _orientacion_paneles():
    if (_marco_normal is not None
            and zona_transcripcion.winfo_height() > zona_transcripcion.winfo_width()):
        return "vertical"
    return "horizontal"


def _posiciones_paneles():
    orden = _orden_paneles()
    ancho = zona_transcripcion.winfo_width()
    alto = zona_transcripcion.winfo_height()
    vertical = _orientacion_paneles() == "vertical"
    largo = alto if vertical else ancho
    margen = (1 if _marco_normal is not None else 4) if len(orden) > 1 else 0
    posiciones = {}
    for i, clave in enumerate(orden):
        inicio = round(largo * i / len(orden)) + margen
        medida = max(1, round(largo * (i + 1) / len(orden)) - inicio - margen)
        posiciones[clave] = (0, inicio, ancho, medida) if vertical else (inicio, 0, medida, alto)
    return posiciones


def _colocar_panel(clave, posicion):
    x, y, ancho, alto = posicion
    _cuadros[clave][0].place(x=x, y=y, width=ancho, height=alto)


def _acomodar_paneles(event=None, animar=False):
    global _animacion_cuadros
    if _animacion_cuadros is not None:
        zona_transcripcion.after_cancel(_animacion_cuadros)
        _animacion_cuadros = None
    posiciones = _posiciones_paneles()
    if _arrastre_cuadro is not None:
        posiciones.pop(_arrastre_cuadro["clave"], None)
    if not animar:
        for clave, posicion in posiciones.items():
            _colocar_panel(clave, posicion)
        return

    origenes = {}
    for clave in posiciones:
        cuadro = _cuadros[clave][0]
        origenes[clave] = (cuadro.winfo_x(), cuadro.winfo_y(), cuadro.winfo_width(), cuadro.winfo_height())

    def paso(numero):
        global _animacion_cuadros
        avance = 1 - (1 - numero / 7) ** 2
        for clave, destino in posiciones.items():
            _colocar_panel(clave, tuple(round(a + (b - a) * avance)
                                         for a, b in zip(origenes[clave], destino)))
        _animacion_cuadros = (zona_transcripcion.after(16, paso, numero + 1)
                             if numero < 7 else None)

    paso(1)


def _iniciar_arrastre_cuadro(event, clave):
    global _arrastre_cuadro, _animacion_cuadros
    if _modo_vista() == "unica":
        return
    _cerrar_edicion()
    _detener_desplazamiento()
    if _animacion_cuadros is not None:
        zona_transcripcion.after_cancel(_animacion_cuadros)
        _animacion_cuadros = None
    cuadro = _cuadros[clave][0]
    _arrastre_cuadro = {"clave": clave, "dx": event.x_root - cuadro.winfo_rootx(),
                        "dy": event.y_root - cuadro.winfo_rooty(),
                        "ancho": cuadro.winfo_width(), "alto": cuadro.winfo_height()}
    cuadro.lift()
    return "break"


def _mover_cuadro(event):
    estado = _arrastre_cuadro
    if estado is None:
        return
    clave = estado["clave"]
    ancho, alto = estado["ancho"], estado["alto"]
    vertical = _orientacion_paneles() == "vertical"
    x = 0 if vertical else event.x_root - zona_transcripcion.winfo_rootx() - estado["dx"]
    y = event.y_root - zona_transcripcion.winfo_rooty() - estado["dy"] if vertical else 0
    _colocar_panel(clave, (x, y, ancho, alto))
    orden = _orden_paneles()
    centro = y + alto / 2 if vertical else x + ancho / 2
    largo = zona_transcripcion.winfo_height() if vertical else zona_transcripcion.winfo_width()
    indice = max(0, min(len(orden) - 1, int(centro * len(orden) / max(1, largo))))
    if indice != orden.index(clave):
        orden.remove(clave)
        orden.insert(indice, clave)
        _config_visual["orden_vistas"][_modo_vista()] = orden
        _acomodar_paneles(animar=True)
    return "break"


def _soltar_cuadro(event=None):
    global _arrastre_cuadro
    if _arrastre_cuadro is not None:
        _arrastre_cuadro = None
        _acomodar_paneles(animar=True)
        guardar_configuracion()
        return "break"


def _distribuir_paneles():
    vista = _modo_vista()
    compacto = _marco_normal is not None
    btn_sin_bordes.config(text=_con_atajo("Mostrar bordes" if compacto else "Sin bordes", "bordes"))
    for clave, (cuadro, titulo, panel) in _cuadros.items():
        if clave not in CUADROS_POR_VISTA[vista]:
            cuadro.place_forget()
        barra = panel.barra_desplazamiento
        titulo.pack_forget()
        if compacto:
            barra.pack_forget()
            panel.configure(padx=4, pady=3, borderwidth=0, highlightthickness=0)
        else:
            barra.pack(side="right", fill="y", before=panel)
            panel.configure(padx=15, pady=10,
                            borderwidth=panel.configure("borderwidth")[3],
                            highlightthickness=panel.configure("highlightthickness")[3])
            if vista != "unica":
                titulo.pack(fill="x", before=panel)
    if vista == "separadas":
        titulo_panel_primario.config(text="Transcripción en inglés")
        titulo_panel_español.config(text="Transcripción en español")
    else:
        titulo_panel_primario.config(text="Inglés → Español")
        titulo_panel_español.config(text="Español → Inglés")
    btn_intercambiar.config(state="normal" if vista == "dividida" else "disabled")
    btn_vista.config(text=NOMBRES_VISTA[vista] + " ▾")
    _acomodar_paneles()


def establecer_vista(vista):
    if vista != _modo_vista():
        _cerrar_edicion()
        _detener_desplazamiento()
        _soltar_cuadro()
        _config_visual["vista"] = vista
        _distribuir_paneles()
        _renderizar_todo()
        guardar_configuracion()
    return "break"


def intercambiar_paneles():
    if _modo_vista() == "dividida":
        _cerrar_edicion()
        _soltar_cuadro()
        _config_visual["orden_vistas"]["dividida"] = list(reversed(_orden_paneles()))
        _acomodar_paneles(animar=True)
        guardar_configuracion()


def abrir_recursos(event=None):
    global ventana_recursos_ref
    if ventana_recursos_ref is not None and ventana_recursos_ref.winfo_exists():
        ventana_recursos_ref.lift()
        ventana_recursos_ref.focus_set()
        return

    recursos = tk.Toplevel(ventana)
    ventana_recursos_ref = recursos
    recursos.title("Recursos de Terpi")
    recursos.transient(ventana)
    recursos.resizable(False, False)
    contenido = ttk.Frame(recursos, padding=16)
    contenido.pack(fill="both", expand=True)
    lectura = ttk.Label(contenido, width=44, justify="left")
    lectura.pack(anchor="w")
    ttk.Label(contenido, text=f"Arranque hasta la interfaz: {_duracion_arranque:.1f} s"
              f"   ·   Perfil activo: {_perfil_vosk_activo}").pack(anchor="w", pady=(8, 12))
    ttk.Separator(contenido).pack(fill="x")
    ttk.Label(contenido, text="Modelos Vosk para el próximo arranque").pack(anchor="w", pady=(10, 4))
    perfil = tk.StringVar(value=_config_visual["perfil_vosk"])

    def guardar_perfil():
        _config_visual["perfil_vosk"] = perfil.get()
        guardar_configuracion()

    ttk.Radiobutton(contenido, text="Ligero (inicio más rápido, menor precisión)",
                    variable=perfil, value="ligero", command=guardar_perfil).pack(anchor="w")
    ttk.Radiobutton(contenido, text="Completo (mayor precisión)",
                    variable=perfil, value="completo", command=guardar_perfil).pack(anchor="w")

    def medir():
        memoria = _proceso.memory_info()
        cpu = _proceso.cpu_percent() / (os.cpu_count() or 1)
        pico = getattr(memoria, "peak_wset", memoria.rss)
        lectura.config(text=f"CPU: {cpu:.1f} % del equipo"
                       f"\nRAM en uso: {memoria.rss / 2**20:,.0f} MiB"
                       f"\nPico de RAM: {pico / 2**20:,.0f} MiB"
                       f"\nHilos: {_proceso.num_threads()}")
        nonlocal tarea
        tarea = recursos.after(1000, medir)

    tarea = None
    _proceso.cpu_percent()
    medir()

    def cerrar():
        recursos.after_cancel(tarea)
        recursos.destroy()

    recursos.protocol("WM_DELETE_WINDOW", cerrar)


def construir_interfaz_principal():
    global combo_fuente, btn_reiniciar, var_traduccion, chk_traduccion
    global var_puntuacion, chk_puntuacion, label_estado, texto, texto_español
    global zona_transcripcion, panel_primario, panel_español
    global titulo_panel_primario, titulo_panel_español
    global barra_rapida, label_silencio, var_silencio
    global btn_vista, btn_intercambiar, barra_vista, var_tamaño_texto, _duracion_arranque
    global var_interlineado
    global frame_fuente_ref, frame_toggles_ref, frame_panel_superior
    global btn_sin_bordes, var_motor_subtitulos, _menu_vistas
    global frame_panel_inferior, label_atajos
    global frame_bienvenida
    global label_bienvenida, label_instrucciones
    
    if titulo_carga is not None:
        titulo_carga.destroy()
    if mensaje_carga is not None:
        mensaje_carga.destroy()
    if gif_carga is not None:
        gif_carga.destroy()

    
    ventana.bind("<Configure>",
                 lambda e: _on_resize_ventana() if e.widget == ventana else None)
    aplicar_fondo()

    frame_panel_superior = tk.Frame(ventana,
                                    bg=_config_visual["fondo_ventana"])
    frame_panel_superior.pack(fill="x",
                              padx=0,
                              pady=0)

    frame_fuente_ref = tk.Frame(frame_panel_superior,
                                bg=_config_visual["fondo_ventana"])
    frame_fuente_ref.pack(fill="x",
                          padx=20,
                          pady=(15, 5))

    lbl_fuente = tk.Label(frame_fuente_ref,
                          text="Fuente:",
                          bg=_config_visual["fondo_ventana"],
                          fg="#BBBBBB")
    _registrar_fuente_ui(lbl_fuente,
                         tamaño_offset=0)
    lbl_fuente.pack(side="left", padx=(0, 8))

    combo_fuente = ttk.Combobox(frame_fuente_ref,
                                state="readonly",
                                width=55,
                                font=(_config_visual["fuente_ui"], 10))
    combo_fuente.pack(side="left", padx=(0, 8))

    btn_reiniciar = tk.Button(frame_fuente_ref,
                              text="🔄 Refrescar (F5)",
                              bg="#2A2A2A",
                              fg="white",
                              activebackground="#3A3A3A",
                              activeforeground="white",
                              relief="flat")
    _registrar_fuente_ui(btn_reiniciar, tamaño_offset=-1)
    btn_reiniciar.pack(side="left")

    btn_ajustes = tk.Button(frame_fuente_ref,
                            text="⚙️",
                            bg="#2A2A2A",
                            fg="white",
                            activebackground="#3A3A3A",
                            activeforeground="white",
                            relief="flat",
                            command=abrir_ventana_ajustes)
    _registrar_fuente_ui(btn_ajustes, tamaño_offset=+1)
    btn_ajustes.pack(side="left", padx=(10, 0))

    btn_ocultar = tk.Button(frame_fuente_ref,
                            text="👁 Ocultar",
                            bg="#2A2A2A",
                            fg="white",
                            activebackground="#3A3A3A",
                            activeforeground="white",
                            relief="flat",
                            command=alternar_sin_bordes)
    _registrar_fuente_ui(btn_ocultar, tamaño_offset=-1)
    btn_ocultar.pack(side="right")

    frame_toggles_ref = tk.Frame(frame_panel_superior,
                                 bg=_config_visual["fondo_ventana"])
    frame_toggles_ref.pack(fill="x",
                           padx=20,
                           pady=(5, 5))

    var_traduccion = tk.BooleanVar(value=True)

    def alternar_traduccion():
        global TRADUCCION_ACTIVA
        TRADUCCION_ACTIVA = var_traduccion.get()
        rotulo = _con_atajo("🌐 Traducción", "traduccion")
        chk_traduccion.config(text=f"{rotulo}: {'ON' if TRADUCCION_ACTIVA else 'OFF'}")

    chk_traduccion = tk.Checkbutton(frame_toggles_ref,
                                    text="🌐 Traducción (F6): ON",
                                    variable=var_traduccion,
                                    command=alternar_traduccion,
                                    bg=_config_visual["fondo_ventana"],
                                    fg="#BBBBBB",
                                    activebackground=_config_visual["fondo_ventana"],
                                    activeforeground="white",
                                    selectcolor="#2A2A2A",
                                    relief="flat",
                                    highlightthickness=0)
    _registrar_fuente_ui(chk_traduccion, tamaño_offset=-1)
    chk_traduccion.pack(side="left", padx=(0, 12))

    var_puntuacion = tk.BooleanVar(value=True)

    def alternar_puntuacion():
        global PUNTUACION_ACTIVA
        PUNTUACION_ACTIVA = var_puntuacion.get()
        rotulo = _con_atajo("✒️ Puntuación", "puntuacion")
        chk_puntuacion.config(text=f"{rotulo}: {'ON' if PUNTUACION_ACTIVA else 'OFF'}")

    chk_puntuacion = tk.Checkbutton(frame_toggles_ref,
                                    text="✒️ Puntuación (F7): ON",
                                    variable=var_puntuacion,
                                    command=alternar_puntuacion,
                                    bg=_config_visual["fondo_ventana"],
                                    fg="#BBBBBB",
                                    activebackground=_config_visual["fondo_ventana"],
                                    activeforeground="white",
                                    selectcolor="#2A2A2A",
                                    relief="flat",
                                    highlightthickness=0)
    _registrar_fuente_ui(chk_puntuacion, tamaño_offset=-1)
    chk_puntuacion.pack(side="left")

    var_auto_id = tk.BooleanVar(value=_config_visual.get("deteccion_automatica_idioma", True))

    def alternar_auto_id():
        activo = var_auto_id.get()
        establecer_deteccion_automatica(activo)
        chk_auto_id.config(text="Auto ID: ON" if activo else "Auto ID: OFF")
    chk_auto_id = tk.Checkbutton(frame_toggles_ref,
                                 text="Auto ID: ON" if var_auto_id.get() else "Auto ID: OFF",
                                 variable=var_auto_id,
                                 command=alternar_auto_id,
                                 bg=_config_visual["fondo_ventana"],
                                 fg="#BBBBBB",
                                 activebackground=_config_visual["fondo_ventana"],
                                 activeforeground="white",
                                 selectcolor="#2A2A2A",
                                 relief="flat",
                                 highlightthickness=0)

    _registrar_fuente_ui(chk_auto_id, tamaño_offset=-1)
    chk_auto_id.pack(side="left", padx=(12,0))
    var_cambio_voz = tk.BooleanVar(value=_config_visual["detectar_cambio_de_voz"])

    def cambiar_sondeo():
        _config_visual["detectar_cambio_de_voz"] = var_cambio_voz.get()
        _reiniciar_sondeo_voz()
        guardar_configuracion()

    chk_voz = tk.Checkbutton(frame_toggles_ref, text="Cambio de voz (prueba)",
                             variable=var_cambio_voz, command=cambiar_sondeo,
                             state="normal" if _modelo_voz is not None else "disabled",
                             bg=_config_visual["fondo_ventana"], fg="#BBBBBB",
                             selectcolor="#2A2A2A", highlightthickness=0, relief="flat")
    _registrar_fuente_ui(chk_voz, tamaño_offset=-1)
    chk_voz.pack(side="left", padx=(12, 0))

    barra_vista = tk.Frame(frame_panel_superior, bg=_config_visual["fondo_ventana"])
    barra_vista.pack(fill="x", padx=20, pady=(0, 4))
    btn_vista = tk.Button(barra_vista, relief="flat")
    menu_vistas = _menu_vistas = tk.Menu(btn_vista, tearoff=False)
    for vista in ("unica", "dividida", "separadas"):
        menu_vistas.add_command(label=NOMBRES_VISTA[vista], accelerator=_tecla_accion(vista),
                                command=lambda vista=vista: establecer_vista(vista))
    btn_vista.config(command=lambda: menu_vistas.post(
        btn_vista.winfo_rootx(), btn_vista.winfo_rooty() + btn_vista.winfo_height()))
    btn_intercambiar = tk.Button(barra_vista, text="Intercambiar lados",
                                  command=intercambiar_paneles, relief="flat")
    btn_recursos = tk.Button(barra_vista, text="Recursos (F9)", command=abrir_recursos,
                              relief="flat")
    btn_sin_bordes = tk.Button(barra_vista, command=alternar_sin_bordes, relief="flat")
    for boton in (btn_vista, btn_intercambiar, btn_recursos, btn_sin_bordes):
        _registrar_fuente_ui(boton, tamaño_offset=-1)
        boton.pack(side="left", padx=(0, 7))

    label_estado = tk.Label(ventana,
                            text="",
                            bg=_config_visual["fondo_ventana"],
                            fg="#888888")
    _registrar_fuente_ui(label_estado, tamaño_offset=-1)
    label_estado.pack(anchor="w", padx=20)

    #  Barra inferior

    frame_panel_inferior = tk.Frame(ventana, bg=_config_visual["fondo_ventana"])
    frame_panel_inferior.pack(side="bottom",
        fill="x",
        padx=20,
        pady=(0, 8))
    label_atajos = tk.Label(frame_panel_inferior, text=("F2: Limpiar pantalla | "
                                                        "F5: Refrescar dispositivos | "
                                                        "F6: Traducción | "
                                                        "F7: Puntuación | "
                                                        "Espacio: Cambiar idioma | "
                                                        "Ctrl+rueda: Tamaño"),
                            bg=_config_visual["fondo_ventana"],
                            fg=_config_visual["color_boton_fg"],
                            anchor="center")
    _registrar_fuente_ui(label_atajos,
                         tamaño_offset=-1)

    label_atajos.pack(fill="x")

    var_tamaño_texto = tk.IntVar(value=_config_visual["tamaño_texto"])
    var_interlineado = tk.IntVar(value=_interlineado())
    zona_transcripcion = tk.Frame(ventana)
    zona_transcripcion.pack(fill="both", expand=True, padx=20, pady=(5, 15))
    zona_transcripcion.rowconfigure(0, weight=1)
    for clave in CUADROS_POR_VISTA["separadas"]:
        _cuadros[clave] = _crear_panel_transcripcion(clave)
    panel_primario, titulo_panel_primario, texto = _cuadros["en"]
    panel_español, titulo_panel_español, texto_español = _cuadros["es"]
    _cuadros["en-es"][1].config(text="Traducción inglés → español")
    _cuadros["es-en"][1].config(text="Traducción español → inglés")
    zona_transcripcion.bind("<Configure>", _acomodar_paneles)
    _distribuir_paneles()

    frame_bienvenida = tk.Frame(texto,
                                bg=_config_visual["fondo_texto"])
    ruta_ami_lista = _ruta_asset("assets/ami_lista.png")

    if os.path.exists(ruta_ami_lista):
        try:
            from PIL import Image, ImageTk

            with Image.open(ruta_ami_lista) as img:
                img = img.convert("RGBA")
                img.thumbnail((180, 180),
                Image.Resampling.LANCZOS)
            foto = ImageTk.PhotoImage(img)

            label_ami = tk.Label(frame_bienvenida,
                                 image=foto,
                                 bg=_config_visual["fondo_texto"],
                                 bd=0)

            label_ami.image = foto
            label_ami.pack(pady=(0 ,15))

        except Exception as e:
            log.warning("No se pudo cargar ami_lista.png  %s", e)

    label_bienvenida = tk.Label(frame_bienvenida,
                                text="¡Ami está lista!",
                                bg=_config_visual["fondo_texto"],
                                fg=_config_visual["color_ingles"])

    _registrar_fuente_ui(label_bienvenida,
                         tamaño_offset=5,
                         estilo="bold")

    label_bienvenida.pack(pady=(0 , 10))

    label_instrucciones = tk.Label(frame_bienvenida,
                                   text=("Reproduce audio en el dispositivo\n"
                                         "para comenzar a transcribir.\n"
                                         "Presiona Espacio para cambiar el idioma.\n"
                                         "Doble clic en un párrafo para editarlo."),
                                   bg=_config_visual["fondo_texto"],
                                   fg=_config_visual["color_parcial"],
                                   justify="center")

    _registrar_fuente_ui(label_instrucciones,
                         tamaño_offset=0)

    label_instrucciones.pack()
    mostrar_bienvenida()

    barra_rapida = tk.Frame(frame_panel_superior)
    barra_rapida.pack(fill="x", padx=20, pady=(0, 5))
    var_silencio = tk.IntVar(value=_config_visual["silencio_turno_seg"])
    label_silencio = tk.Label(barra_rapida, text="Silencio para cerrar (s)")
    _registrar_fuente_ui(label_silencio, tamaño_offset=-2)
    label_silencio.pack(side="left", padx=(0, 5))

    def ajustar_silencio():
        _config_visual["silencio_turno_seg"] = var_silencio.get()
        guardar_configuracion()

    selector_silencio = ttk.Spinbox(barra_rapida, from_=1, to=30, width=4,
                                    state="readonly", textvariable=var_silencio,
                                    command=ajustar_silencio)
    selector_silencio.pack(side="left")
    btn_limpiar = tk.Button(barra_rapida, text="Limpiar (F2)", relief="flat",
                            command=limpiar_conversacion)
    _registrar_fuente_ui(btn_limpiar, tamaño_offset=-1)
    btn_limpiar.pack(side="left", padx=(12, 0))
    _restaurar_marco_guardado()
    aplicar_tema_visual()
    _duracion_arranque = time.perf_counter() - _inicio_arranque
    log.info("Interfaz lista en %.2f s (%s).", _duracion_arranque, _perfil_vosk_activo)

    var_motor_subtitulos = tk.BooleanVar(value=_config_visual["motor_subtitulos"])
    _actualizar_titulo_motor()
    _rotulos_atajos.update({
        "fuente": (btn_reiniciar, "🔄 Refrescar"),
        "limpiar": (btn_limpiar, "Limpiar"),
        "recursos": (btn_recursos, "Recursos"),
    })
    _actualizar_rotulos_atajos()
    combo_fuente.bind("<<ComboboxSelected>>", al_cambiar_fuente)
    btn_reiniciar.config(command=refrescar_lista_dispositivos)

    ventana.bind("<ButtonPress-1>", _cerrar_edicion_al_pulsar_fuera, add="+")
    ventana.bind("<Escape>", _salir_sin_bordes)
    for tecla in ("Prior", "Next", "Home", "End"):
        ventana.bind(f"<{tecla}>", _desplazar_con_tecla)
    ventana.bind("<space>", lambda event: _ejecutar_atajo("idioma", event))
    for tecla in ATAJOS_FUNCION:
        def ejecutar(event, tecla=tecla):
            return _ejecutar_atajo(_atajos_activos()[tecla], event)

        ventana.bind(f"<{tecla}>", ejecutar)
        ventana.bind(f"<Shift-{tecla}>", ejecutar)
    registrar_atajo_global()

    if _config_visual["motor_subtitulos"]:
        ventana.after(0, _iniciar_lectores_subtitulos)
    else:
        ventana.after(0, refrescar_lista_dispositivos)
    ventana.after(TICK_PROCESAR_MS, procesar_audio)
    ventana.after(TICK_WATCHDOG_MS, vigilar_stream)
    ventana.after(TICK_BUFFER_MS, revisar_buffer)
    ventana.after(50, _procesar_cola_ui)


# ---------------------------------------------------------------------------
# Cierre de app
# ---------------------------------------------------------------------------
def _relanzar_terpi():
    comando = [sys.executable]
    if not getattr(sys, "frozen", False):
        comando.extend(("-I", os.path.join(CARPETA_PROGRAMA, "Terpi.py")))
    opciones = {} if ctypes.windll.kernel32.GetConsoleWindow() else {
        "creationflags": subprocess.CREATE_NO_WINDOW
    }
    subprocess.Popen(comando, cwd=CARPETA_PROGRAMA, **opciones)


def _cerrar_aplicacion(event=None, *, reiniciar=False):
    log.info("Cerrando Terpi...")
    try:
        try:
            _guardar_estado_ventana()
        except Exception as e:
            log.warning("No se pudo leer la geometría: %s", e)

        try:
            for job in ventana.tk.call("after", "info"):
                ventana.after_cancel(job)
        except Exception:
            pass

        _detener_lectores_subtitulos()
        cerrar_stream()

        while not audio_queue.empty():
            try:
                audio_queue.get_nowait()
            except queue.Empty:
                break

        _executor.shutdown(wait=False, cancel_futures=True)
        _executor_voxlingua.shutdown(wait=False, cancel_futures=False)

        liberar_atajo_global()
        guardar_configuracion()
        if reiniciar:
            _relanzar_terpi()
    except Exception as e:
        log.exception("Error durante el cierre: %s", e)
    finally:
        try:
            ventana.destroy()
        except Exception:
            pass
        os._exit(0)


ventana.protocol("WM_DELETE_WINDOW", _cerrar_aplicacion)


# ---------------------------------------------------------------------------
# Inicio
# ---------------------------------------------------------------------------

hilo_carga = threading.Thread(target=proceso_de_carga, daemon=True)
hilo_carga.start()

ventana.mainloop()
