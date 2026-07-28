# Investigación empírica de la Asecam MC800S_AF

**Fecha:** 2026-07-25 · **IP durante las pruebas:** 192.168.200.152 · **Método:** todas las cifras de este documento fueron **medidas contra el hardware real** (ffprobe/ffmpeg 8.1 + SOAP crudo), no copiadas de especificaciones. La cámara quedó restaurada a su configuración original al terminar.

Complementa y corrige al documento de handoff (`ASECAM_ONVIF_CONTROL_HANDOFF.md`), que describe un estado anterior de la cámara (H264 1080p60); hoy está configurada en H265 4K.

---

## 1. Resumen ejecutivo

- **Protocolo de video más rápido:** RTSP/RTP nativo por el puerto 554 (UDP con fallback a TCP). WebSocket (12351) y HIK (8000) descartados por capas extra/protocolo cerrado.
- **El transporte NO es el cuello de botella.** A 1.4 Mbps sobre LAN de 1 ms de RTT, UDP y TCP rinden igual en régimen estable (medido: cadencia idéntica, 0 pérdida de paquetes). La latencia vive en: exposición del sensor → fps, GOP, y buffer del reproductor.
- **La escalera resolución↔fps del firmware** (sección 5) es el dato de diseño central: 1080p permite 60 fps reales; 4K está capado a 20.
- **Exposición vía ONVIF: solo funciona el modo MANUAL.** El techo `MaxExposureTime` en modo AUTO se acepta pero se ignora (bug de firmware).
- **PTZ ONVIF funciona de verdad** (verificado con movimiento físico + diff de imagen). El feedback de posición es falso (siempre 0,0).
- **Media2 es funcional** y es la vía correcta para configurar H265/H264, GOP, resolución y fps.

---

## 2. Identificación del dispositivo

| Campo | Valor (GetDeviceInformation) |
|---|---|
| Manufacturer | `ONVIF_ICAMERA` |
| Model | `MC800S_AF` |
| Firmware | `V3.3.0.2 build 2023-12-26` |
| Serial | `EF00000005047B34` |
| HardwareId | `1419d68a-1dd2-11b2-a105-F00005047B34` |
| Servidor RTSP | LIVE555 v2011.05.25 (`ANJVISION`) |
| Stack SOAP | gSOAP 2.8 |

Autenticación ONVIF **deshabilitada**: todas las operaciones (incluidas las de escritura) funcionan sin credenciales. La app debe soportar WS-Security para cuando se habilite, y advertir de esta condición insegura.

## 3. Servicios ONVIF anunciados (GetServices)

| Servicio | XAddr | Estado verificado |
|---|---|---|
| Device | `:80/Device` | ✅ funciona |
| Media (ver10) | `:80/Media` | ✅ funciona (no expresa H265; lo esconde en `Extension`) |
| **Media2 (ver20)** | `:80/Media2` | ✅ funciona — **usar esta para encoder** (H265 nativo, responde con prefijo `trt2:`) |
| Imaging | `:80/Imaging` | ⚠️ parcial (ver sección 7) |
| PTZ | `:80/PTZ` | ✅ ContinuousMove/Stop reales; GetStatus falso |
| Events | `:80/Event` | sin probar |
| Analytics | `:80/Analytics` | sin probar |
| DeviceIO | `:80/DeviceIO` | sin probar |
| Search/Replay/Recording | `:80/...` | sin probar (grabación en SD) |

El endpoint gSOAP es único: acepta cualquier operación en cualquier ruta (`/onvif/media_service`, `/Media2`, etc. son equivalentes).

WS-Discovery multicast (`239.255.255.250:3702`): ✅ responde ProbeMatch (2881 bytes) — el descubrimiento automático es viable.

## 4. Transporte de video — mediciones

URLs: `rtsp://<user>:<pass>@IP:554/stream0` (principal) y `/stream1` (sub). Sin SRTP/RTSPS: todo va en claro (irrelevante aquí: LAN aislada, prioridad = latencia).

| Métrica | RTSP/TCP | RTSP/UDP |
|---|---|---|
| Cadencia estable | 12 fps (83 ms/frame exactos)¹ | idéntica |
| Pérdida de paquetes (15 s) | — | 0 |
| Primera imagen | ~2.2 s consistente² | hasta ~6.7 s³ |
| Bitrate 4K observado | 0.9–1.4 Mbps | idéntico |

¹ Con la configuración nocturna original (exposición auto ~83 ms). No es límite del transporte.
² La cámara arranca cada sesión TCP en un I-frame; con GOP corto el arranque medido baja a **0.65–0.76 s** (1080p60/GOP 240) y menos con GOP 60.
³ Por UDP la sesión entra a mitad de GOP y espera el siguiente IDR. Con GOP de 1 s la diferencia desaparece.

**Decodificación** (CPU del equipo de desarrollo): 4K HEVC por software ≈ 15 ms/frame — no acumula retraso. Sin B-frames en ningún modo probado (`has_b_frames=0`) → decodificación con delay cero posible.

**WSL2:** en modo NAT el RTP/UDP de retorno y el multicast NO atraviesan. Con `networkingMode=mirrored` (`.wslconfig`) + apertura del firewall Hyper-V, ambos funcionan (validado). La app nativa en Windows/Debian no tiene este problema.

## 5. Escalera resolución ↔ fps (medida, no teórica)

Con exposición corta (10 ms manual) para liberar al sensor, pidiendo siempre 60 fps:

| Resolución | fps que acepta el firmware | fps reales medidos | ms/frame |
|---|---|---|---|
| 3840×2160 (4K) | clampa a **20** | 20.0 | 50 |
| 3072×2048 | clampa a **25** | 25.0 | 40 |
| 2592×1944 | acepta 30 | **25.3** ⚠️ | 40 |
| 2560×1440 | acepta 30 | 29.1 | 34 |
| 2304×1296 | acepta 30 | 30.0 | 33 |
| **1920×1080** | acepta **60** | **59.9** | **17** |
| 1280×720 | acepta 60 | 60.0 | 17 |

- Vale para **ambos códecs**: H265 1080p60 medido a 59.91 fps — no hace falta bajar a H264 para tener 60 fps.
- ⚠️ 2592×1944 anuncia 30 pero entrega ~25: verificar siempre con medición, no confiar en el valor aceptado.
- Substream: tope 30 fps anunciado (720×480 máx). Con exposición larga, TODOS los modos quedan limitados por el sensor (p. ej. 83 ms → 12 fps globales).

## 6. GOP (GovLength) — comportamiento del firmware

- Rango anunciado: 1–200. Realidad: el firmware **rechaza GOP < 1×fps** y lo sustituye por 4×fps (su default). Medido: pedir 30 @60fps → escribe 240; pedir 60 @60fps → acepta 60; a 25 fps forzó 75 (3×25).
- Configuración de fábrica: GOP 80 @ fps 20 = 4 s entre keyframes → arranques de ~2.2 s y recuperación lenta.
- **Recomendación app: GOP = 1×fps siempre** (60@60, 20@20). Arranque y reconexión < 1 s sin coste apreciable a estos bitrates.

## 7. Imaging — qué funciona y qué no

Estado de fábrica encontrado: Exposure AUTO (techo 100 ms, usando ~83 ms de noche), IrCutFilter OFF, Brightness/Contrast/Saturation/Sharpness 128, WDR OFF, **Defogging OFF y NoiseReduction 0** (ideal para no borrar estrellas — no tocar por defecto).

| Operación | Resultado |
|---|---|
| `GetImagingSettings` / `GetOptions` | ✅ |
| Exposición **MANUAL** (`Mode=MANUAL` + `ExposureTime`) | ✅ **funciona y cambia los fps al instante** (verificado: 10 000 µs → la cámara pasó de 12 a 20 fps) |
| Techo AUTO (`MaxExposureTime` con `Mode=AUTO`) | ❌ responde OK pero **ignora el cambio** (probado con request mínimo y con eco completo) |
| Rango de exposición | 100–100 000 µs (0.1–100 ms). **100 ms es tope duro** → máx. sensibilidad nocturna = 10-12 fps |
| Lectura de `ExposureTime` en AUTO | ⚠️ obsoleta: reporta el último valor manual fijado, no el que el auto está usando (verificado: reportaba 10 000 µs con el stream a 83 ms/frame) |
| `Exposure.Gain` | ❌ no anunciado en GetOptions — ganancia no controlable vía ONVIF |
| IrCutFilter | ❌ **inerte** (probado): acepta ON/OFF/AUTO sin error, el readback se queda siempre en `OFF` —incluso con la cámara en noche real y B/N— y la imagen no cambia. Ver 7.1 |
| Focus vía Imaging | `GetMoveOptions`: **solo Continuous**, Speed 1–10. Actuación física no probada (pendiente prueba supervisada; el signo de dirección hay que verificarlo mirando la imagen) |
| Focus config | AutoFocusMode=MANUAL, NearLimit 1, FarLimit 10 |

**Implicación para los presets:** el modo "Noche" y "Día" de la app debe implementarse con **exposición MANUAL** (la única que obedece). Si el usuario quiere "auto", la app puede reimplementar un auto-exposure propio midiendo brillo del frame y ajustando ExposureTime (lazo lento), o simplemente dejar AUTO de fábrica sabiendo que el techo es 100 ms fijo.

### 7.1 Día/noche: el software obedece, el filtro físico no

Cinco palancas probadas en caliente contra la cámara, todas reversibles y restauradas:

| Palanca | Resultado |
|---|---|
| `IrcutMode` 0/1/2/3 (API propietaria) | R−G = +99.7 en los cuatro — imagen idéntica |
| `setIRCutManual_DayNight` Day/Night | **Night = gris perfecto (U=V=128 exacto)**; Day = magenta |
| Iluminador IR 100/50/0 % | R/G = 3.71 / 3.78 / 3.78 — no aporta nada |
| ONVIF `IrCutFilter` ON/AUTO/OFF | acepta, readback siempre `OFF`, color sin cambios |
| Transición noche→día forzada por horario | conmuta B/N ↔ color al instante, pero vuelve con R/G = 4.02 |

Conclusión: la **máquina de estados día/noche funciona**; lo que no entra nunca en el
camino óptico es el **cristal IR-cut** (actuador ICR atascado — avería clásica). El
infrarrojo llega al sensor las 24 h, y de día eso da **falso color infrarrojo**: la
vegetación refleja mucho NIR, el verde se queda corto y sale magenta. Diagnóstico que
lo distingue de un error de balance de blancos: la relación R/G **varía con el
material** (1.9 en el cielo, 6.4 en la vegetación); una ganancia mal puesta daría una
relación constante en todo el cuadro — por eso el WB manual no lo arregla.

Remedios: `NightMode` (B/N limpio), o `Saturation = 0` si se quiere seguir en día
(medido: R=G=B=110.1). Efecto secundario aprovechable: sin filtro hay ~13× menos
dispersión Rayleigh a 850 nm que a 450 nm ((850/450)⁴), así que el cielo diurno sale
más oscuro y los objetos contrastan mejor. Contrapartida: el foco IR y el visible no
caen en el mismo plano, así que el AF elige un compromiso.

**Vía correcta para la app:** `VideoConfig.set_day_night()` con `IrcutMode=3` (Manual)
puesto antes. Es lo que hace `services.presets`; el `set_ircut` de ONVIF se conserva
solo por si otro firmware sí lo implementa.

## 8. Encoder — reglas verificadas

- **Usar Media2** (`SetVideoEncoderConfiguration` con `tr2:`): acepta `Encoding` H264/H265, resolución, `GovLength`, `FrameRateLimit`, `BitrateLimit`, `Quality` (10–100), perfil.
- Bitrate: Main 512–12288 kbps; Sub 64–2048 (H264) / 64–1024 (H265). CBR/VBR vía atributo `ConstantBitRate`.
- Los cambios aplican **en caliente** (~2-4 s, reinicia el stream RTSP → el reproductor debe reconectar). Persistencia tras reboot: no probada.
- Media1 (`trt:`) funciona para lectura pero miente: reporta `Encoding=H264` cuando el stream es H265 y `gov=0`. No usarla para encoder.
- Tras cada Set: **releer y medir** (la cámara puede aceptar y clampar — sección 5).
- Un Set devolvió `HTTP 400` transitorio con la cámara ocupada reconfigurando; reintentar con backoff resolvió.

## 9. PTZ ONVIF — verificado con movimiento real

- `ContinuousMove` + `Stop` sobre perfil `MainStream`: ✅ **la cámara se mueve físicamente** (verificado por diff de imagen antes/después: 47.8 sobre fondo nocturno, retorno aproximado al invertir velocidad).
- Espacios: velocidad continua PanTilt X/Y ∈ [-1, 1], Zoom ∈ [-1, 1]. `PTZTimeout` configurable 1 s–1 min (la cámara auto-para si no recibes Stop — red de seguridad útil).
- `GetStatus`: ❌ posición **siempre (0,0)** — feedback falso. No construir nada sobre posición absoluta/relativa aunque los espacios estén anunciados; `AbsoluteMove`/presets requieren prueba aparte antes de fiarse.
- Home supported=true, 255 presets anunciados (sin probar).
- **Comandos auxiliares anunciados: `tt:Wiper|On/Off`, `tt:Lamp|On/Off`** → `Lamp` es el candidato a control del LED IR (incertidumbre #7 del handoff). Probar `SendAuxiliaryCommand` con verificación visual.
- Fallback propietario `/setPTZCmd` sigue disponible (validado en el handoff); mantenerlo como backend alternativo y para focus si ONVIF falla.

## 10. Tabla de bugs/peculiaridades del firmware

| # | Peculiaridad | Mitigación en la app |
|---|---|---|
| 1 | `MaxExposureTime` AUTO ignorado (OK silencioso) | usar exposición MANUAL; verificar todo Set con Get |
| 2 | GOP < 1×fps sustituido por 4×fps | pedir siempre GOP ≥ 1×fps |
| 3 | fps aceptado ≠ fps entregado (2592×1944: 30→25.3) | medir cadencia real tras aplicar |
| 4 | `GetStatus` PTZ posición siempre 0,0 | UI solo con control por velocidad, sin posición |
| 5 | Media1 miente (codec H264, gov 0) | usar Media2 para todo lo de encoder |
| 6 | SDP anuncia `x-framerate: 20` con 12 reales | ignorar metadatos del SDP, medir |
| 7 | HTTP 400 transitorio durante reconfiguración | reintentos con backoff |
| 8 | UDP entra a mitad de GOP | primera conexión por TCP o GOP corto |
| 9 | ONVIF auth deshabilitada acepta escrituras anónimas | warning de seguridad en la UI |
| 10 | `GetStreamUri` (Media2) devuelve la URL con credenciales embebidas (`?username=admin&password=<MD5>`) | sanear SIEMPRE antes de logs; el MD5 es credencial reutilizable |
| 11 | `ExposureTime` leído en modo AUTO es obsoleto (eco del último valor manual, no el valor vivo) | inferir la exposición real desde la cadencia medida del stream |
| 12 | ONVIF `IrCutFilter` acepta y no hace nada; el readback miente (siempre `OFF`) | día/noche solo por `setIRCutManual_DayNight` (sección 7.1) |
| 13 | `setIRCutManual_DayNight` se ignora en silencio salvo con `IrcutMode=3` | ponerlo en Manual y releerlo antes de pedir el modo |
| 14 | Cambiar `led_mode` reinicia el encoder y tira el RTSP (`led_brightness_value` no) | reconectar el pipeline tras tocarlo, o no tocarlo |

## 11. Presets recomendados para los botones "Día" / "Noche"

Los controles de la app son **libres dentro de los rangos anunciados** (la UI se construye desde GetOptions/Options de Media2); estos presets solo fijan valores por defecto:

**🌙 Noche / búsqueda** (máxima sensibilidad — configuración casi idéntica a la de fábrica):
- Encoder: H265 · 3840×2160 · 20 fps · **GOP 20** (mejora vs fábrica: 80) · 6000 kbps VBR · Quality 50
- Exposición: MANUAL 80 000–100 000 µs (≈10-12 fps efectivos) — o AUTO de fábrica si se prefiere adaptación con luna
- Día/noche: **`NightMode`** por la vía propietaria (deja el B/N, sección 7.1) · NoiseReduction 0 · Defog OFF · WDR OFF
- Latencia esperada: ~150-250 ms glass-to-glass; sensibilidad máxima
- Para objetos aún más tenues: apilado digital de N frames en la app (el tope de 100 µs–100 ms es de firmware)

**☀️ Día / seguimiento** (mínima latencia para PTZ sobre aviones/objetos rápidos):
- Encoder: H265 · 1920×1080 · 60 fps · **GOP 60** · 4000-6000 kbps · Quality 50
- Exposición: MANUAL 1 000–5 000 µs (día) — 16.7 ms máx. para no bajar de 60 fps
- Día/noche: **`DayMode`** (en esta unidad no devuelve el color: el ICR está atascado, sección 7.1 — `Saturation 0` para B/N limpio)
- Latencia esperada: ~60-100 ms glass-to-glass (17 ms/frame medidos)

**Modo intermedio posible** ("día con detalle"): 2304×1296 @ 30 fps reales (33 ms/frame) si 1080p se queda corto de resolución.

El substream (720×480, hasta 30 fps, 0.16 Mbps) queda libre para el panel de detección/análisis en paralelo sin tocar la vista principal.

## 12. Reglas de diseño derivadas (para la app)

1. Pipeline de video: RTP → decoder con buffer cero (jitter buffer mínimo), descartando frames atrasados. Con libVLC, `network-caching` ≤ 100 ms (default 1000). Preferir GStreamer/FFmpeg para control fino.
2. UDP y TCP seleccionables con auto-fallback; primera conexión TCP (arranque en I-frame) es un atajo válido.
3. Todo Set (encoder/imaging) sigue el ciclo **leer opciones → aplicar → releer → medir → rollback si no reaparece el stream**.
4. La UI de rangos se genera dinámicamente desde las Options de Media2/Imaging, nunca hardcodeada — pero con la escalera de la sección 5 como documentación de lo esperable.
5. PTZ: press → `ContinuousMove`, release → `Stop`, con `PTZTimeout` como red de seguridad y stop de emergencia al perder foco/conexión.
6. Backend por operación: ONVIF primero, `/setPTZCmd` propietario como fallback (y para focus hasta validar Imaging.Move).
7. Nunca fiarse de valores aceptados: la fuente de verdad es la medición del stream.

## 13. Pendientes de investigación

1. `SendAuxiliaryCommand tt:Lamp|On/Off` → ¿controla el LED IR? (verificación visual)
2. ~~Cambio de IrCutFilter ON/OFF en caliente~~ → **resuelto en la sección 7.1**: ONVIF inerte, la vía real es `setIRCutManual_DayNight`, y el filtro físico está atascado fuera
3. Focus ONVIF `Imaging.Move` Continuous: ¿mueve la lente?, ¿qué signo es near/far? (con observación de imagen)
4. Persistencia de `SetVideoEncoderConfiguration` y de imaging tras reboot
5. `AbsoluteMove`/presets PTZ: ¿funcionan pese al GetStatus falso?
6. Servicio Events (detección de movimiento nativa → posible trigger de grabación)
7. ¿Los tokens propietarios `userid/passwd` de `/setPTZCmd` caducan tras reboot?
8. Audio (PCMU 8 kHz anunciado en SDP) — ¿interesa grabarlo?
