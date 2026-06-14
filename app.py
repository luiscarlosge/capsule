#!/usr/bin/env python3
"""
City Cápsula — Kiosco de grabación de video
============================================
Flujo controlado por la persona:
    Inicio  ->  Cuenta regresiva (3-2-1)  ->  Grabación
            ->  Revisión  ->  [Volver a grabar | Eliminar | Guardar]

Stack: Python + PyQt6 (QtMultimedia, backend ffmpeg).
Una sola QMediaCaptureSession maneja la previsualización en vivo y la grabación
simultáneas; QMediaPlayer reproduce el clip para revisarlo. No se abren procesos
externos ni se compite por /dev/video0.

Hardware estándar: cámara Logitech UVC, micrófono USB, salida HDMI.
"""

import sys
import json
import shutil
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl, QTimer
try:
    # Disponibles en Qt 6.5+. En macOS son necesarias para que aparezca el
    # diálogo de permiso de cámara (Qt no lo solicita solo al iniciar QCamera).
    from PyQt6.QtCore import QCameraPermission, QMicrophonePermission
    _PERMISOS = True
except ImportError:
    _PERMISOS = False
from PyQt6.QtGui import QFont, QShortcut, QKeySequence
from PyQt6.QtWidgets import (
    QApplication, QWidget, QStackedWidget, QPushButton, QLabel,
    QVBoxLayout, QHBoxLayout, QSizePolicy,
)
from PyQt6.QtMultimedia import (
    QCamera, QMediaCaptureSession, QMediaRecorder, QAudioInput,
    QAudioOutput, QMediaDevices, QMediaPlayer, QMediaFormat,
)
from PyQt6.QtMultimediaWidgets import QVideoWidget

# ============================== CONFIGURACIÓN ==============================
MAX_DURACION_SEG = 60        # Tope de grabación; corta solo al llegar aquí.
CUENTA_REGRESIVA = 3         # Segundos de 3-2-1 antes de empezar a grabar.
# RESOLUCION:
#   None  -> usa la resolución NATIVA máxima de la cámara (respeta su relación
#            de aspecto; no estira la imagen). Recomendado.
#   (w,h) -> intenta usar ese tamaño SOLO si la cámara lo soporta de fábrica;
#            si no existe, cae al nativo máximo. Nunca fuerza tamaños inventados.
RESOLUCION = None
FPS = None                   # None = deja el FPS del formato nativo.

# Selección de dispositivo por nombre (substring, sin distinguir mayúsculas).
# Deja en None para usar el predeterminado del sistema.
CAMARA_PREFERIDA = None      # p. ej. "Logitech" / "C920"
MICROFONO_PREFERIDO = None   # p. ej. "USB"

# Carpetas (se crean al iniciar). Cámbialas a un disco aparte si quieres.
DIR_BASE = Path.home() / "CityCapsula"
DIR_GUARDADO = DIR_BASE / "grabaciones"
DIR_TEMP = DIR_BASE / "temp"

KIOSCO_PANTALLA_COMPLETA = True   # False mientras desarrollas.

# Paleta — un único acento cálido sobre neutro profundo (booth acogedor).
C_FONDO   = "#15171c"
C_PANEL   = "#1e2129"
C_TEXTO   = "#f2efe9"
C_TENUE   = "#8a8f9c"
C_ACENTO  = "#e8743b"   # naranja cálido: la acción protagonista
C_VERDE   = "#3f9d6a"   # confirmar / guardar
C_ROJO    = "#c0453b"   # eliminar
C_GRIS    = "#3a3f4b"   # secundario / regrabar
# =========================================================================


def _elegir(dispositivos, preferido):
    """Devuelve el dispositivo cuyo nombre contiene `preferido`, o el primero."""
    if not dispositivos:
        return None
    if preferido:
        for d in dispositivos:
            if preferido.lower() in d.description().lower():
                return d
    return dispositivos[0]


def boton(texto, color, alto=96):
    b = QPushButton(texto)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setMinimumHeight(alto)
    b.setMinimumWidth(240)
    b.setStyleSheet(f"""
        QPushButton {{
            background-color: {color};
            color: {C_TEXTO};
            border: none;
            border-radius: 16px;
            font-size: 26px;
            font-weight: 600;
            padding: 0 36px;
        }}
        QPushButton:pressed {{ background-color: {color}; padding-top: 3px; }}
        QPushButton:disabled {{ background-color: {C_GRIS}; color: {C_TENUE}; }}
    """)
    return b


class Capsula(QWidget):
    # Índices de pantallas en el QStackedWidget
    INICIO, CUENTA, GRABANDO, REVISION, GUARDADO = range(5)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("City Cápsula")
        self.setStyleSheet(f"background-color: {C_FONDO}; color: {C_TEXTO};")

        DIR_GUARDADO.mkdir(parents=True, exist_ok=True)
        DIR_TEMP.mkdir(parents=True, exist_ok=True)

        self.archivo_temp = None      # ruta real del clip recién grabado
        self.estaba_grabando = False  # para distinguir el stop inicial del real
        self.cuenta = CUENTA_REGRESIVA

        self._construir_pipeline()
        self._construir_ui()
        self._atajos()

        self.camara.start()
        self.stack.setCurrentIndex(self.INICIO)

    # ---------------------- Pipeline de captura/reproducción ----------------------
    def _construir_pipeline(self):
        cam_dev = _elegir(QMediaDevices.videoInputs(), CAMARA_PREFERIDA)
        mic_dev = _elegir(QMediaDevices.audioInputs(), MICROFONO_PREFERIDO)

        self.camara = QCamera(cam_dev) if cam_dev else QCamera()
        self.audio_in = QAudioInput(mic_dev) if mic_dev else QAudioInput()
        self.res_actual = self._aplicar_formato_camara(cam_dev)

        self.recorder = QMediaRecorder()
        fmt = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
        fmt.setVideoCodec(QMediaFormat.VideoCodec.H264)
        fmt.setAudioCodec(QMediaFormat.AudioCodec.AAC)
        self.recorder.setMediaFormat(fmt)
        self.recorder.setQuality(QMediaRecorder.Quality.HighQuality)
        # No forzamos resolución ni FPS al recorder: hereda los de la cámara,
        # conservando la relación de aspecto nativa (evita la imagen estirada).

        self.sesion = QMediaCaptureSession()
        self.sesion.setCamera(self.camara)
        self.sesion.setAudioInput(self.audio_in)
        self.sesion.setRecorder(self.recorder)

        # Nota: en PyQt6 las señales con argumento enum (recorderStateChanged,
        # mediaStatusChanged) pueden fallar al conectarse. Evitamos depender de
        # ellas: el fin de grabación se detecta por polling y el bucle de
        # reproducción se hace con setLoops().
        self.recorder.durationChanged.connect(self._tic_grabacion)
        self.recorder.actualLocationChanged.connect(
            lambda url: setattr(self, "archivo_temp", Path(url.toLocalFile()))
        )

        # Timer que espera a que la grabación termine de finalizar el archivo.
        self.timer_stop = QTimer(self)
        self.timer_stop.setInterval(120)
        self.timer_stop.timeout.connect(self._esperar_stop)

        # Reproductor para la revisión (en bucle mientras se decide)
        self.player = QMediaPlayer()
        self.audio_out = QAudioOutput()
        self.player.setAudioOutput(self.audio_out)
        self.player.setLoops(QMediaPlayer.Loops.Infinite)

        print("Cámara:", cam_dev.description() if cam_dev else "—")
        print("Micrófono:", mic_dev.description() if mic_dev else "—")
        print("Resolución:", self.res_actual or "(predeterminada)")

    def _aplicar_formato_camara(self, cam_dev):
        """
        Selecciona un formato que la cámara soporte de fábrica.
        Devuelve (ancho, alto) aplicado, o None si no se pudo determinar.
        Usar solo formatos nativos evita el estiramiento de la imagen.
        """
        if not cam_dev:
            return None
        formatos = cam_dev.videoFormats()
        if not formatos:
            return None

        elegido = None
        if RESOLUCION:                      # intenta calzar el tamaño pedido
            objetivo = tuple(RESOLUCION)
            candidatos = [
                f for f in formatos
                if (f.resolution().width(), f.resolution().height()) == objetivo
            ]
            if candidatos:
                elegido = max(candidatos, key=lambda f: f.maxFrameRate())

        if elegido is None:                 # si no, el nativo de mayor área
            elegido = max(
                formatos,
                key=lambda f: f.resolution().width() * f.resolution().height(),
            )

        self.camara.setCameraFormat(elegido)
        r = elegido.resolution()
        return (r.width(), r.height())

    # ------------------------------- Interfaz -------------------------------
    def _construir_ui(self):
        self.stack = QStackedWidget()
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.addWidget(self.stack)

        self.stack.addWidget(self._pantalla_inicio())     # 0
        self.stack.addWidget(self._pantalla_cuenta())      # 1
        self.stack.addWidget(self._pantalla_grabando())    # 2
        self.stack.addWidget(self._pantalla_revision())    # 3
        self.stack.addWidget(self._pantalla_guardado())    # 4

    def _titulo(self, texto, tam=64, color=None):
        l = QLabel(texto)
        l.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f = QFont()
        f.setPointSize(tam)
        f.setWeight(QFont.Weight.Bold)
        l.setFont(f)
        if color:
            l.setStyleSheet(f"color: {color};")
        return l

    def _pantalla_inicio(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.setSpacing(28)
        v.addStretch()
        v.addWidget(self._titulo("City Cápsula", 72))
        sub = QLabel("Graba tu mensaje. Tú tienes el control.")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet(f"color: {C_TENUE}; font-size: 24px;")
        v.addWidget(sub)
        v.addSpacing(40)
        b = boton("●  Iniciar grabación", C_ACENTO, alto=120)
        b.clicked.connect(self._ir_a_cuenta)
        v.addWidget(b, alignment=Qt.AlignmentFlag.AlignCenter)
        v.addStretch()
        return w

    def _pantalla_cuenta(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_cuenta = self._titulo("3", 200, C_ACENTO)
        aviso = QLabel("Prepárate…")
        aviso.setAlignment(Qt.AlignmentFlag.AlignCenter)
        aviso.setStyleSheet(f"color: {C_TENUE}; font-size: 28px;")
        v.addWidget(self.lbl_cuenta)
        v.addWidget(aviso)
        return w

    def _pantalla_grabando(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 18, 24, 24)
        v.setSpacing(16)

        barra = QHBoxLayout()
        rec = QLabel("●  GRABANDO")
        rec.setStyleSheet(f"color: {C_ROJO}; font-size: 26px; font-weight: 700;")
        self.lbl_tiempo = QLabel("00:00")
        self.lbl_tiempo.setStyleSheet("font-size: 26px; font-weight: 700;")
        barra.addWidget(rec)
        barra.addStretch()
        barra.addWidget(self.lbl_tiempo)
        v.addLayout(barra)

        self.preview = QVideoWidget()
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.sesion.setVideoOutput(self.preview)
        v.addWidget(self.preview, stretch=1)

        b = boton("■  Detener", C_GRIS, alto=88)
        b.clicked.connect(self._detener)
        v.addWidget(b, alignment=Qt.AlignmentFlag.AlignCenter)
        return w

    def _pantalla_revision(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 18, 24, 24)
        v.setSpacing(16)

        cab = QLabel("¿Cómo quedó?")
        cab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cab.setStyleSheet("font-size: 30px; font-weight: 700;")
        v.addWidget(cab)

        self.playback = QVideoWidget()
        self.playback.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.player.setVideoOutput(self.playback)
        v.addWidget(self.playback, stretch=1)

        fila = QHBoxLayout()
        fila.setSpacing(20)
        b_re = boton("↺  Volver a grabar", C_GRIS)
        b_del = boton("🗑  Eliminar", C_ROJO)
        b_save = boton("✓  Guardar video", C_VERDE)
        b_re.clicked.connect(self._volver_a_grabar)
        b_del.clicked.connect(self._eliminar)
        b_save.clicked.connect(self._guardar)
        fila.addWidget(b_re)
        fila.addWidget(b_del)
        fila.addWidget(b_save)
        v.addLayout(fila)
        return w

    def _pantalla_guardado(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self._titulo("✓", 120, C_VERDE))
        l = QLabel("¡Video guardado!")
        l.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.setStyleSheet("font-size: 34px; font-weight: 700;")
        v.addWidget(l)
        return w

    def _atajos(self):
        # Salida para desarrollo/operador. En kiosco real, retíralo.
        s = QShortcut(QKeySequence("Ctrl+Q"), self)
        s.activated.connect(QApplication.quit)

    # ------------------------------- Flujo -------------------------------
    def _ir_a_cuenta(self):
        self.cuenta = CUENTA_REGRESIVA
        self.lbl_cuenta.setText(str(self.cuenta))
        self.stack.setCurrentIndex(self.CUENTA)
        self.timer_cuenta = QTimer(self)
        self.timer_cuenta.timeout.connect(self._tic_cuenta)
        self.timer_cuenta.start(1000)

    def _tic_cuenta(self):
        self.cuenta -= 1
        if self.cuenta <= 0:
            self.timer_cuenta.stop()
            self._empezar_grabacion()
        else:
            self.lbl_cuenta.setText(str(self.cuenta))

    def _empezar_grabacion(self):
        self.lbl_tiempo.setText("00:00")
        self.stack.setCurrentIndex(self.GRABANDO)
        self.estaba_grabando = True
        self.recorder.record()

    def _tic_grabacion(self, ms):
        seg = ms // 1000
        self.lbl_tiempo.setText(f"{seg // 60:02d}:{seg % 60:02d}")
        if seg >= MAX_DURACION_SEG:
            self._detener()

    def _detener(self):
        if self.recorder.recorderState() == QMediaRecorder.RecorderState.RecordingState:
            self.estaba_grabando = True
            self.recorder.stop()
            self.timer_stop.start()   # espera a que el archivo se finalice

    def _esperar_stop(self):
        # Polling: cuando el recorder vuelve a Stopped, el clip ya está cerrado.
        if self.recorder.recorderState() == QMediaRecorder.RecorderState.StoppedState:
            self.timer_stop.stop()
            if self.estaba_grabando:
                self.estaba_grabando = False
                QTimer.singleShot(150, self._abrir_revision)

    def _abrir_revision(self):
        if not self.archivo_temp or not self.archivo_temp.exists():
            self.stack.setCurrentIndex(self.INICIO)
            return
        self.player.setSource(QUrl.fromLocalFile(str(self.archivo_temp)))
        self.player.play()
        self.stack.setCurrentIndex(self.REVISION)

    # --------------------------- Acciones de revisión ---------------------------
    def _volver_a_grabar(self):
        self._descartar_temp()
        self._ir_a_cuenta()

    def _eliminar(self):
        self._descartar_temp()
        self.stack.setCurrentIndex(self.INICIO)

    def _guardar(self):
        self.player.stop()
        if not self.archivo_temp or not self.archivo_temp.exists():
            self.stack.setCurrentIndex(self.INICIO)
            return
        ts = datetime.now()
        nombre = f"capsula_{ts:%Y%m%d_%H%M%S}{self.archivo_temp.suffix}"
        destino = DIR_GUARDADO / nombre
        shutil.move(str(self.archivo_temp), str(destino))

        meta = {
            "id": ts.strftime("%Y%m%d_%H%M%S"),
            "creado": ts.isoformat(timespec="seconds"),
            "archivo": nombre,
            "duracion_seg": self.player.duration() // 1000,
            "resolucion": (f"{self.res_actual[0]}x{self.res_actual[1]}"
                           if self.res_actual else "nativa"),
        }
        destino.with_suffix(".json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        self.archivo_temp = None
        self.stack.setCurrentIndex(self.GUARDADO)
        QTimer.singleShot(2500, lambda: self.stack.setCurrentIndex(self.INICIO))

    def _descartar_temp(self):
        self.player.stop()
        self.player.setSource(QUrl())
        if self.archivo_temp and self.archivo_temp.exists():
            try:
                self.archivo_temp.unlink()
            except OSError:
                pass
        self.archivo_temp = None


def _mostrar_ventana(app):
    """Construye y muestra la ventana (la cámara arranca aquí dentro)."""
    app._ventana = Capsula()   # guardada en app para que no la recoja el GC
    if KIOSCO_PANTALLA_COMPLETA:
        app._ventana.showFullScreen()
        app._ventana.setCursor(Qt.CursorShape.BlankCursor)  # oculta el puntero
    else:
        app._ventana.resize(1280, 800)
        app._ventana.show()


def _pedir_permisos(app):
    """
    Solicita cámara y micrófono en cadena y, al terminar, abre la ventana.
    En macOS dispara los diálogos del sistema; en Linux checkPermission
    devuelve Granted y arranca de inmediato.
    """
    if not _PERMISOS:
        _mostrar_ventana(app)
        return

    def pedir_microfono(*_):
        perm = QMicrophonePermission()
        if app.checkPermission(perm) == Qt.PermissionStatus.Undetermined:
            app.requestPermission(perm, lambda *_: _mostrar_ventana(app))
        else:
            _mostrar_ventana(app)

    perm_cam = QCameraPermission()
    if app.checkPermission(perm_cam) == Qt.PermissionStatus.Undetermined:
        app.requestPermission(perm_cam, pedir_microfono)
    else:
        pedir_microfono()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("City Cápsula")
    _pedir_permisos(app)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
