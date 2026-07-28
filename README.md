# ufocam

Aplicación Windows/Linux para controlar una cámara Asecam MC800S_AF apuntada al cielo: descubrimiento ONVIF, video RTSP de baja latencia, PTZ, focus y configuración de encoder/imaging con presets Día/Noche. Pensada para búsqueda de anomalías (aviones, satélites, ovnis) al estilo *ufohunt*.

## Estado

- ✅ Investigación de hardware completa y verificada: [docs/INVESTIGACION_CAMARA.md](docs/INVESTIGACION_CAMARA.md) — **leer antes de tocar código que hable con la cámara**; este firmware tiene trampas (exposición solo-manual, clamps de fps, GOP forzado, telemetría PTZ falsa).
- ✅ Núcleo `ufocam.camera`: cliente ONVIF sin dependencias (SOAP ligero validado contra el hardware), discovery WS-Discovery, adaptador propietario `/setPTZCmd`, medidor de cadencia real.
- ✅ MVP funcional: pipeline PyAV de baja latencia (primer frame ~1 s, buzón de último frame), GUI PySide6 con HUD, panel PTZ (botones + teclado, ONVIF con fallback), panel de ajustes con rangos dinámicos y presets Día/Noche.
- ⚠️ Avería del hardware localizada: el filtro IR-cut no entra en el camino óptico, así que de día la imagen sale morada (falso color infrarrojo). El día/noche por software sí funciona — ver abajo.
- 🚧 Siguiente: validar en pantalla real (WSLg/Windows), prueba supervisada de focus/Lamp, apilado digital y detección, empaquetado PyInstaller.

## Uso rápido

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
cp .env.example .env   # y poner la contraseña real
set -a; source .env; set +a
.venv/bin/python -m ufocam            # la app
.venv/bin/python tools/dump_capabilities.py   # volcado de capacidades
```

Controles: flechas = pan/tilt · `+`/`-` = zoom · `RePág`/`AvPág` (o `*`/`/`) = foco cerca/lejos · Espacio = STOP · `S` = captura a disco (carpeta Imágenes/ufocam).

## Decisiones de diseño

| Tema | Decisión | Por qué |
|---|---|---|
| Transporte video | RTSP/RTP puerto 554, UDP con fallback TCP | medido: la vía más rápida; WebSocket/HIK descartados |
| Config de encoder | Siempre Media2 (`tr2:`) | Media1 de este firmware devuelve datos falsos |
| Exposición | Modo MANUAL | el techo AUTO se ignora silenciosamente |
| Núcleo ONVIF | stdlib puro, sin zeep/WSDL | evita el infierno WSDL multiplataforma; el firmware es un gSOAP plano |
| Verificación | medir el stream tras cada cambio | el firmware acepta valores que no entrega |
| Backend Qt en WSL | forzar `xcb` (XWayland) | en Wayland Qt no logra crear desplegables con captura de ratón |
| Día/noche | API propietaria `setIRCutManual_DayNight` | el `IrCutFilter` de ONVIF se acepta y no hace nada |

### El IR-cut y la imagen morada

El día/noche **no** se toca por ONVIF: la cámara acepta `IrCutFilter` ON/OFF/AUTO sin
error, el readback se queda siempre en `OFF` y la imagen no cambia. Lo único que
mueve el estado es `setIRCutManual_DayNight` (`DayMode`/`NightMode`), y solo obedece
con `IrcutMode=3` (Manual), así que los presets lo ponen ahí antes de pedir el modo.

Aparte, en esta unidad el filtro IR-cut **físico está atascado fuera del camino
óptico**: el infrarrojo llega al sensor las 24 h. Por eso de día se ve morado — es
falso color infrarrojo (la vegetación refleja mucho NIR y el verde se queda corto),
no un fallo de balance de blancos: la relación R/G varía con el material (1,9 en el
cielo, 6,4 en la vegetación), y un error de ganancia daría una relación constante.
El estado día/noche por software funciona bien (`NightMode` da U=V=128 exacto); lo
que no entra es el cristal. Remedio: `NightMode`, o `Saturación 0` para blanco y
negro limpio si se quiere seguir en modo día.

### Desplegables en WSLg

Bajo WSLg, Qt elige el backend Wayland y los `QComboBox` se rompen: Wayland solo
concede un *popup con captura* si el cliente presenta un serial de entrada de la
ventana con foco, y esta app no lo tiene (el cliente no puede activar su propia
ventana, y todos los widgets van con `NoFocus` para dejarle el teclado al PTZ).
Qt avisa con `Failed to create grabbing popup` y cae a una superficie normal, que
en Wayland el cliente no puede colocar y que ningún clic de fuera cierra: los
desplegables salen en cualquier parte del escritorio, se apilan y hacen falta
varios clics para elegir una opción.

`ufocam.__main__.force_x11_on_wsl()` pone `QT_QPA_PLATFORM=xcb` antes de importar
PySide6. Solo actúa en WSL y nunca pisa un `QT_QPA_PLATFORM` puesto a mano, así
que para volver a probar el fallo basta `QT_QPA_PLATFORM=wayland python -m ufocam`.
