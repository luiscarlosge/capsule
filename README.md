# City Cápsula

Kiosco de grabación de video con interfaz de pantalla completa. Diseñado para instalaciones públicas donde las personas graban mensajes cortos de forma autónoma.

## Descripción

City Cápsula es una aplicación de escritorio que convierte cualquier computador con cámara y micrófono en una cabina de grabación de video autoservicio. La persona controla todo el flujo: iniciar, revisar, volver a grabar o guardar.

### Flujo de uso

```
Inicio → Cuenta regresiva (3-2-1) → Grabación → Revisión → [Volver a grabar | Eliminar | Guardar]
```

### Características

- Interfaz de kiosco a pantalla completa, sin distracciones
- Cuenta regresiva visual antes de grabar
- Grabación con límite configurable (60 segundos por defecto)
- Revisión inmediata del video con reproducción en bucle
- Guardado con metadatos en JSON (fecha, duración, resolución)
- Selección automática de cámara y micrófono (o por nombre)
- Compatible con cámaras USB estándar (Logitech, etc.)

### Stack técnico

- Python 3.10+
- PyQt6 (QtMultimedia con backend ffmpeg/gstreamer)
- Formato de salida: MP4 (H.264 + AAC)

---

## Instalación

### macOS

```bash
# 1. Instalar Homebrew si no lo tienes
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 2. Instalar Python 3.10+ y ffmpeg
brew install python@3.12 ffmpeg

# 3. Clonar el repositorio
git clone https://github.com/<tu-usuario>/capsule.git
cd capsule

# 4. Crear entorno virtual
python3 -m venv venv
source venv/bin/activate

# 5. Instalar dependencias
pip install -r requirements.txt
```

> **Nota macOS:** La primera vez que ejecutes la app, el sistema te pedirá permiso para acceder a la cámara y al micrófono. Acepta ambos.

### Ubuntu / Debian

```bash
# 1. Instalar dependencias del sistema
sudo apt update
sudo apt install -y python3 python3-pip python3-venv \
    ffmpeg libxcb-cursor0 libxcb-xinerama0 \
    libegl1 libgstreamer1.0-0 gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
    gstreamer1.0-plugins-ugly gstreamer1.0-libav

# 2. Clonar el repositorio
git clone https://github.com/<tu-usuario>/capsule.git
cd capsule

# 3. Crear entorno virtual
python3 -m venv venv
source venv/bin/activate

# 4. Instalar dependencias
pip install -r requirements.txt
```

> **Nota Ubuntu:** Si usas Wayland y la cámara no aparece, prueba ejecutando con `QT_QPA_PLATFORM=xcb python3 app.py`.

---

## Uso

```bash
# Activar el entorno virtual (si no está activo)
source venv/bin/activate

# Ejecutar la aplicación
python3 app.py
```

### Atajos de teclado

| Atajo | Acción |
|-------|--------|
| `Ctrl+Q` | Cerrar la aplicación |

### Configuración

Edita las constantes al inicio de `app.py` para ajustar el comportamiento:

| Variable | Descripción | Default |
|----------|-------------|---------|
| `MAX_DURACION_SEG` | Duración máxima de grabación (segundos) | `60` |
| `CUENTA_REGRESIVA` | Segundos de countdown antes de grabar | `3` |
| `RESOLUCION` | Resolución forzada `(ancho, alto)` o `None` para nativa | `None` |
| `CAMARA_PREFERIDA` | Substring del nombre de la cámara | `None` |
| `MICROFONO_PREFERIDO` | Substring del nombre del micrófono | `None` |
| `KIOSCO_PANTALLA_COMPLETA` | Pantalla completa al iniciar | `True` |

### Dónde se guardan los videos

```
~/CityCapsula/
├── grabaciones/    ← videos guardados (.mp4) + metadatos (.json)
└── temp/           ← clips temporales durante grabación
```

---

## Licencia

MIT
