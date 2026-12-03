"""Lectura de subtítulos por UI Automation y reconstrucción del borrador."""

import ctypes
from ctypes import wintypes
from datetime import datetime
from importlib.util import find_spec
from threading import Event, Thread
import time
import unicodedata


FUENTES = {
    "INGLÉS": ("Windows", ("subtitulos en directo", "subtitulos en vivo",
                            "windows live captions", "live captions", "live caption"),
               ("subtitulos automaticos", "subtitulado instantaneo", "chrome caption")),
    "ESPAÑOL": ("Chrome", ("subtitulos automaticos", "subtitulado instantaneo",
                             "chrome captions", "chrome caption", "live caption"),
                ("subtitulos en directo", "subtitulos en vivo", "windows live captions",
                 "live captions")),
}
ESTADOS = (
    "el subtitulado instantaneo esta visible",
    "utiliza el boton de cambio de ventana para enfocar",
    "el subtitulado instantaneo no esta disponible",
    "subtitulos automaticos no esta disponible",
    "subtitulos automaticos no estan disponibles",
    "subtitulos automaticos", "automatic subtitles", "translating", "traduciendo",
)


def disponible():
    return find_spec("uiautomation") is not None and find_spec("comtypes") is not None


def _normalizar(texto):
    return "".join(c for c in unicodedata.normalize("NFKD", texto)
                   if not unicodedata.combining(c)).casefold().strip()


def _ventana_subtitulos(auto, pistas, excluir):
    opciones = []
    for control in auto.GetRootControl().GetChildren():
        try:
            if control.ControlTypeName != "WindowControl":
                continue
            nombre = _normalizar(control.Name or "")
            if not nombre or any(pista in nombre for pista in excluir):
                continue
            coincidencia = max((len(pista) for pista in pistas if pista in nombre), default=0)
            if coincidencia:
                opciones.append(((nombre in pistas, coincidencia), control))
        except Exception:
            continue
    if opciones:
        return max(opciones, key=lambda item: item[0])[1]

    # Algunas ventanas nativas de Chrome tienen título, pero no aparecen como
    # WindowControl en la raíz de UI Automation.
    api = ctypes.windll.user32
    candidatos = []
    callback_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    api.EnumWindows.argtypes = (callback_t, wintypes.LPARAM)
    api.IsWindowVisible.argtypes = (wintypes.HWND,)
    api.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)

    @callback_t
    def guardar(hwnd, _):
        if api.IsWindowVisible(hwnd):
            titulo = ctypes.create_unicode_buffer(512)
            api.GetWindowTextW(hwnd, titulo, len(titulo))
            if _normalizar(titulo.value) in pistas:
                candidatos.append(hwnd)
        return True

    api.EnumWindows(guardar, 0)
    for hwnd in candidatos:
        try:
            return auto.ControlFromHandle(hwnd)
        except Exception:
            continue
    return None


def _limpiar_captura(texto):
    lineas = []
    for linea in (texto or "").splitlines():
        normal = _normalizar(linea)
        if (normal and not any(normal in pistas for _, pistas, _ in FUENTES.values())
                and not any(normal == aviso or normal.startswith(aviso + " ") for aviso in ESTADOS)):
            lineas.append(linea.strip())
    return " ".join(lineas)


def _leer_subtitulos(ventana, es_windows):
    textos = []
    alternativos = []

    def buscar(control, profundidad=0):
        # Igual que en Glass, el límite corresponde a textos encontrados,
        # de modo que nodos sin texto no impidan llegar al subtítulo.
        if profundidad > 12 or len(textos) >= 250:
            return
        try:
            tipo = control.ControlTypeName
            if tipo == "TextControl":
                texto = _limpiar_captura(control.Name or "")
                if texto and texto not in textos:
                    textos.append(texto)
            elif not es_windows and tipo in ("DocumentControl", "EditControl"):
                alternativos.append(control)
            for hijo in control.GetChildren():
                buscar(hijo, profundidad + 1)
        except Exception:
            return

    buscar(ventana)
    if es_windows:
        return max(textos, key=len, default="")
    if textos:
        return " ".join(textos)
    for control in alternativos:
        try:
            rango = control.GetTextPattern().DocumentRange
            texto = _limpiar_captura(rango.GetText(4096))
            if texto:
                return texto
        except Exception:
            continue
    return ""


class LectoresSubtitulos:
    def __init__(self, cola):
        self.cola = cola
        self.detener = Event()
        self.hilo = None

    def iniciar(self):
        self.hilo = Thread(target=self._leer, name="Subtítulos de Windows y Chrome", daemon=True)
        self.hilo.start()

    def cerrar(self):
        self.detener.set()
        if self.hilo is not None:
            self.hilo.join(timeout=0.25)

    def _leer(self):
        try:
            import uiautomation as auto
            with auto.UIAutomationInitializerInThread():
                self._consultar(auto)
        except Exception as error:
            for idioma in FUENTES:
                self.cola.put(("estado_subtitulos", self, idioma, f"UI Automation: {error}"))

    def _consultar(self, auto):
        fuentes = {idioma: {"ventana": None, "previo": None, "estado": None,
                            "ultimo_texto": time.monotonic(), "buscar": 0}
                   for idioma in FUENTES}
        while not self.detener.is_set():
            for idioma, (nombre, pistas, excluir) in FUENTES.items():
                fuente = fuentes[idioma]
                ahora = time.monotonic()
                if ahora < fuente["buscar"]:
                    continue
                try:
                    ventana = fuente["ventana"]
                    nueva = ventana is None or not ventana.Exists(0)
                    if nueva:
                        ventana = fuente["ventana"] = _ventana_subtitulos(auto, pistas, excluir)
                    if ventana is None:
                        nuevo_estado = f"Activa los subtítulos en {nombre}."
                        fuente["buscar"] = ahora + 0.7
                    else:
                        texto = _leer_subtitulos(ventana, idioma == "INGLÉS")
                        detalle = "leyendo texto" if texto else "ventana detectada, esperando texto"
                        nuevo_estado = f"Subtítulos de {nombre} · {detalle}"
                        if texto:
                            fuente["ultimo_texto"] = ahora
                            if texto != fuente["previo"]:
                                fuente["previo"] = texto
                                self.cola.put(("texto_subtitulos", self, idioma, texto,
                                               datetime.now(), ahora, nueva))
                        elif ahora - fuente["ultimo_texto"] > 8:
                            fuente["ventana"] = None
                except Exception:
                    fuente["ventana"] = None
                    fuente["buscar"] = ahora + 0.7
                    nuevo_estado = f"Volviendo a buscar subtítulos en {nombre}…"
                if nuevo_estado != fuente["estado"]:
                    fuente["estado"] = nuevo_estado
                    self.cola.put(("estado_subtitulos", self, idioma, nuevo_estado))
            self.detener.wait(0.12)


def _clave(palabra):
    return palabra.casefold().strip(".,:;!?…¿¡()[]“”\"")


class BorradorSubtitulos:
    def __init__(self, base=""):
        self.anterior = base.split()
        self.inicio = len(self.anterior)
        self.fijo = []
        self.hora = None
        self.ultimo_cambio = None

    @property
    def texto(self):
        return " ".join(self.fijo + self.anterior[self.inicio:])

    def incorporar(self, texto, hora, ahora):
        nuevo = texto.split()
        if not nuevo or nuevo == self.anterior:
            return
        antes = self.texto
        prev = list(map(_clave, self.anterior))
        sig = list(map(_clave, nuevo))
        comun = 0
        for a, b in zip(prev, sig):
            if a != b:
                break
            comun += 1
        solape = 0
        misma_primera = bool(prev and sig and prev[0] and sig[0]
                             and (prev[0].startswith(sig[0]) or sig[0].startswith(prev[0])))
        reformulacion_breve = self.hora is not None and not self.fijo and len(prev) <= 3
        if not comun and prev and not misma_primera:
            for n in range(min(len(prev), len(sig)), 0, -1):
                if prev[-n:] == sig[:n]:
                    solape = n
                    break
        if not comun and prev and not misma_primera and (solape or not reformulacion_breve):
            descartadas = len(prev) - solape
            self.fijo.extend(self.anterior[self.inicio:descartadas])
            self.inicio = max(0, self.inicio - descartadas)
        else:
            self.inicio = min(self.inicio, len(nuevo))
        self.anterior = nuevo
        if self.texto and self.texto != antes:
            if self.hora is None:
                self.hora = hora
            self.ultimo_cambio = ahora

    def sellar(self):
        texto, hora = self.texto, self.hora
        self.fijo.clear()
        self.inicio = len(self.anterior)
        self.hora = self.ultimo_cambio = None
        return texto, hora
