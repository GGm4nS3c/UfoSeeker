"""Catálogo de los controles que el web UI de la cámara ofrece sobre `<Capture>`.

Es una traducción declarativa de `js/cameraConfig.js` y de `getSystemControlString`
(la lista de capacidades que publica *esta* cámara). Todo rango sale de ahí, no de
suposiciones: los sliders de imagen son 0-255 porque los `FineSlider` del firmware
se construyen con `steps: 255`, la obturación es 10-10000 porque su slider declara
`range: [10, 10000]`, el recorte es 0-256 y las sensibilidades 0-100.

Controles deliberadamente ausentes, por estar muertos en el MC800S_AF (comprobado
contra la `functionList` real y contra el propio HTML del firmware):

  `rotate`                     el web lo esconde: falta `rotate_enable`.
  `bManualGain` / `gainValue`  cero referencias en el HTML/JS; además la cámara
                               acepta el valor por ONVIF y lo ignora.
  `WDRStartTime`/`WDREndTime`  existen en el XML pero el web no los expone.
  `led_brightness_alarm`       necesita `advance_light_ctrl`, que no está.
  `isp_mode_color`/`_night`    necesitan `ispmode`, que no está.

Lo que sí está y ONVIF no alcanza: obturación, WDR, antivaho, reducción de ruido,
IR-cut real, iluminador y recorte del sensor.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SLIDER = "slider"
CHOICE = "choice"
TIME = "time"

# Enumeraciones tal cual las lista el <select> del firmware.
_ON_OFF = (("Desactivado", 0), ("Activado", 1))


@dataclass(frozen=True)
class Control:
    """Un control del web UI y cómo se guarda en `<Capture>`."""

    attr: str
    label: str
    kind: str = SLIDER
    minimum: int = 0
    maximum: int = 255
    choices: tuple[tuple[str, int], ...] = ()
    tooltip: str = ""
    # (atributo, valores_que_lo_habilitan): fuera de eso el firmware lo ignora
    depends: tuple[str, tuple[int, ...]] | None = None


@dataclass(frozen=True)
class Group:
    title: str
    controls: tuple[Control, ...] = field(default_factory=tuple)


IMAGEN = Group(
    "Imagen",
    (
        Control("Brightness", "Brillo"),
        Control("Contrast", "Contraste"),
        Control("Saturation", "Saturación",
                tooltip="A 0 la imagen queda en blanco y negro: más señal por píxel "
                        "para objetos débiles, a cambio de perder el color."),
        Control("Sharpness", "Nitidez",
                tooltip="El web lo llama «EEMode». Subirlo inventa bordes: para puntos "
                        "débiles suele crear falsos positivos."),
        Control("TNF", "Reducción de ruido 2D",
                tooltip="Etiquetas cruzadas en el firmware: el control «2D» del web "
                        "escribe TNF (temporal). Emborrona objetos en movimiento."),
        Control("SNF", "Reducción de ruido 3D",
                tooltip="El control «3D» del web escribe SNF (espacial). Puede borrar "
                        "puntos aislados débiles: justo lo que buscamos."),
        Control("BackLight", "Compensación de contraluz (BLC)"),
        Control("HLC", "Atenuación de luces intensas (HLC)"),
        Control("WDRMode", "Modo WDR", CHOICE, choices=(("Desactivado", 0), ("WDR", 1))),
        Control("WDRValue", "Nivel de WDR", depends=("WDRMode", (1,))),
        Control("DfrogFlag", "Antiniebla", CHOICE, choices=_ON_OFF),
        Control("DfrogValue", "Nivel de antiniebla", depends=("DfrogFlag", (1,))),
        Control("HFlip", "Espejo horizontal", CHOICE, choices=_ON_OFF),
        Control("VFlip", "Espejo vertical", CHOICE, choices=_ON_OFF),
    ),
)

EXPOSICION = Group(
    "Exposición",
    (
        Control("shutter_mode", "Modo de obturación (día)", CHOICE,
                choices=(("Automático", 0), ("Manual", 1))),
        Control("shutter_speed_day", "Obturación día", SLIDER, 10, 10000,
                depends=("shutter_mode", (1,)),
                tooltip="Microsegundos. El web se detiene en 10 ms; por ONVIF el "
                        "firmware acepta hasta 100 ms."),
        Control("shutter_mode_night", "Modo de obturación (noche)", CHOICE,
                choices=(("Automático", 0), ("Manual", 1))),
        Control("shutter_speed_night", "Obturación noche", SLIDER, 10, 10000,
                depends=("shutter_mode_night", (1,))),
        Control("forct_antiflicker", "Antiparpadeo forzado", CHOICE, choices=_ON_OFF,
                tooltip="Ata la exposición a la red eléctrica (50/60 Hz). Apagado deja "
                        "libre la exposición larga."),
        Control("TVSystem", "Frecuencia de red", CHOICE,
                choices=(("60 Hz (NTSC)", 0), ("50 Hz (PAL)", 1))),
        Control("videoEncodeMode", "Modo de imagen", CHOICE,
                choices=(("Normal", 0), ("Forzar fps", 1), ("Superestrellas", 2)),
                tooltip="«Superestrellas» prioriza sensibilidad sobre fps: el modo "
                        "interesante para cielo nocturno."),
        Control("ispadvmode", "Modo ISP avanzado", CHOICE,
                choices=(("Normal", 0), ("Evitar sobreexposición de caras", 1),
                         ("Matrícula", 2))),
        Control("face_exposure_sensitivity", "Sensibilidad antisobreexposición",
                SLIDER, 0, 100, depends=("ispadvmode", (1,))),
        Control("cropxpix", "Recorte horizontal", SLIDER, 0, 256),
        Control("cropypix", "Recorte vertical", SLIDER, 0, 256),
    ),
)

IRCUT = Group(
    "IR-cut e iluminador",
    (
        Control("IrcutMode", "Modo IR-cut", CHOICE,
                choices=(("Activo", 0), ("Día y noche", 1), ("Pasivo", 2), ("Manual", 3)),
                tooltip="«Manual» es el único modo en el que el botón Día/Noche obedece."),
        Control("IrcutNightStartTime", "Inicio de la noche", TIME,
                depends=("IrcutMode", (1,))),
        Control("IrcutNightEndTime", "Fin de la noche", TIME,
                depends=("IrcutMode", (1,))),
        Control("IrcutSensitivity", "Sensibilidad del IR-cut", SLIDER, 0, 100),
        Control("IrcutKeepColor", "Mantener color de noche", CHOICE,
                choices=(("No", 0), ("Sí", 1))),
        Control("IrcutOpenLedDelay", "Umbral de encendido del foco", SLIDER, 0, 100),
        Control("led_mode", "Tipo de iluminador", CHOICE,
                choices=(("Infrarrojo puro", 0), ("Luz blanca pura", 1),
                         ("Doble luz inteligente", 2)),
                tooltip="Para cielo nocturno el infrarrojo no ilumina nada útil a "
                        "distancia, pero sí atrae insectos al plano de enfoque."),
        Control("led_brightness_mode", "Modo de brillo del foco", CHOICE,
                choices=(("Manual", 1), ("Automático", 2), ("Bajo consumo", 3))),
        Control("led_brightness_value", "Brillo del foco", SLIDER, 0, 100,
                depends=("led_brightness_mode", (1,))),
        Control("light_off_sensitivity", "Sensibilidad de apagado de luz", SLIDER, 0, 100),
    ),
)

GROUPS = (IMAGEN, EXPOSICION, IRCUT)

# --- balance de blancos: tres ganancias empaquetadas en un solo entero ---

WB_ATTR = "WB_RGB"


def unpack_wb(value: int) -> tuple[int, int, int, int]:
    """Descompone `WB_RGB` en (modo, rojo, verde, azul).

    El firmware mete las tres ganancias de 8 bits en un entero y usa el byte alto
    como interruptor de manual/automático.
    """
    return (value >> 24) & 0xFF, (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF


def pack_wb(mode: int, red: int, green: int, blue: int) -> int:
    """Inversa de `unpack_wb`."""
    return ((mode & 0xFF) << 24) | ((red & 0xFF) << 16) | ((green & 0xFF) << 8) | (blue & 0xFF)
