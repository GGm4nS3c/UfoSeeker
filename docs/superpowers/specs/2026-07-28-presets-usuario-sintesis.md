# Restricciones de diseño: presets definidos por el usuario

Documento para quien vaya a diseñar la función. **No es un diseño**: es la lista de lo que cualquier diseño tiene que respetar, con la evidencia que lo obliga. Todas las rutas son de `/home/ggm4n/ufocam`.

---

## 1. Qué puede y qué NO puede capturar un preset

### 1.1 La superficie real son 4 bloques + 1 acción, y se leen en 2 viajes

| Bloque | Se lee en | Se escribe en |
|---|---|---|
| `<Capture>` (36 controles de `catalog.GROUPS` + `WB_RGB`) | `video_config.py:120` `read_document()` | `SET_CAPTURE` (`video_config.py:40`) |
| `<EncodeConfig Stream="N">` (10 atributos por flujo) | mismo `read_document()` | `SET_ENCODE` (`video_config.py:41`) |
| `<AdvanceEncodeConfig>` (`EncodeProfile`, `DisablePrivateData`) | mismo `read_document()` | `SET_ENCODE` |
| Exposición ONVIF (modo + µs) | `onvif_client.py:200` `get_exposure()` | `onvif_client.py:210` / `:222` |
| **Día/noche (acción, no valor)** | **no se lee** | `SET_DAY_NIGHT` (`video_config.py:42`, `:201-205`) |

Un `read_document()` (`video_config.py:120`) trae de golpe `<Capture>`, los tres `<EncodeConfig>`, `<AdvanceEncodeConfig>` y `<CodeList>`. La exposición ONVIF es el segundo viaje (`settings_panel.py:449-455`). **No existe ningún `set` atómico**: capture y encode viven en el mismo documento pero se guardan por endpoints distintos (`video_config.py:175-199`).

### 1.2 Lista de ajustes SIN readback — un preset no puede fotografiarlos

1. **Estado día/noche real.** No existe `get_day_night` en `video_config.py` (solo `set_day_night`, `:201-205`), y el `<Capture>` del MC800S_AF no trae ningún atributo con ese estado (documento literal en `tests/test_settings_panel.py:29-38`). El único getter relacionado, `AsecamOnvif.get_ircut()` (`onvif_client.py:231`), está medido como mentiroso: **devuelve siempre `OFF` incluso con la cámara en noche real** (`docs/INVESTIGACION_CAMARA.md:107`, bug #12). → El preset debe llevar un campo explícito que **pregunte al usuario** (`Día` / `Noche` / `no tocar`), como ya hace `presets.py:28`. Y para ese campo el editor nunca podrá mostrar "esto es lo que hay puesto ahora".
2. **`ExposureTime` en modo AUTO.** Devuelve el eco del último valor manual, no el que el auto está usando (`docs/INVESTIGACION_CAMARA.md:105`, bug #11 en `:175`). El panel **no lo esquiva**: `_load_exposure` (`settings_panel.py:574-579`) adopta ese eco en `exp_value` y en `_exposure_snapshot` aunque el modo sea AUTO. → El esquema necesita `exposure_us: int | None` y **`None` obligatorio con AUTO**; es una regla que hay que añadir y validar, no un invariante que el código garantice hoy.
3. **`IrCutFilter` de ONVIF.** Escritura inerte y readback falso (`onvif_client.py:235-245`: "Comprobado contra el hardware: no hace nada"). Fuera del preset, sin excepciones. La única palanca real es `set_day_night` + `IrcutMode=3`.
4. **Orientación PTZ.** `GetStatus` devuelve siempre (0,0) (`onvif_client.py:11`, `docs:156`). No hay AbsoluteMove fiable. → El preset es **solo configuración**; la UI no puede prometer "guarda la vista actual". Si algún día se quiere, va por los 255 presets nativos del firmware (`docs:157`, sin probar) como **entidad separada**.
5. **Foco.** Solo disparo continuo, sin getter (`proprietary.py:27-28`; `GetMoveOptions` ofrece solo Continuous, `docs:108`).
6. **Bitrate por ONVIF.** `BitrateLimit=0` para el flujo principal (`settings_panel.py:5-10`): imposible de verificar por esa vía.
7. **Atributos que el catálogo omite a propósito** (`catalog.py:9-17`): `gainValue`, `WDRStartTime`, `rotate`, `led_brightness_alarm`, `isp_mode_*`. Están omitidos por estar **medidos como muertos** en este hardware, no por olvido; algunos ni viven en `<Capture>`. Escribirlos choca con el `KeyError` deliberado de `video_config.py:238-240`.
8. **Flujo 3.** Esta cámara solo declara los flujos 1 y 2 (`tests/test_settings_panel.py:21-26`), aunque el panel construye tres (`settings_panel.py:58-62`).

### 1.3 Reglas de forma para lo que SÍ se captura

- **`WB_RGB` se guarda como el entero crudo**, no desglosado. Es un único atributo que empaqueta modo+R+G+B en cuatro bytes (`catalog.py:150-161`); el panel lo parte en cuatro widgets (`settings_panel.py:277-288`) pero lo reempaqueta y lo diffea como **un solo campo** (`settings_panel.py:601-607`). La escritura es todo-o-nada: no existe mandar "solo la ganancia roja". Guardar el entero evita además el recorte mudo de `settings_panel.py:556` (`self.wb_mode.adopt(1 if mode else 0)`), que colapsa a 0/1 un byte que `unpack_wb` devuelve como 0-255.
- **`Resolution` se guarda como la CADENA exacta que devolvió la cámara.** El firmware mezcla formatos en el mismo `<CodeList>`: `"3840X2160"` y `"1080P"` conviven para el mismo flujo y códec (`tests/test_settings_panel.py:39-42`). Las opciones se crean como `(c.resolution, c.resolution)` (`settings_panel.py:390`) y `select()` empareja con `findData`, exacto (`controls.py:137-143`); el diff compara cadenas (`settings_panel.py:616,626`). Un `"1920X1080"` reconstruido **no casaría con `"1080P"`** y `select()` devolvería False sin mover nada. Contrapartida asumida: un preset con alias no se puede verificar contra el stream, porque `_parse_resolution` devuelve `(0,0)` (`settings_panel.py:796-801`) y `main_window.py:266-268` sale antes de comparar.
- **El preset debe guardar la tripleta completa (flujo, códec, resolución) antes de fps/bitrate**, porque los límites son propiedad de la cámara, no del preset: `StreamCapability(stream, codec, resolution, fps_min/max, bitrate_min/max)` (`video_config.py:60-77`), y `<CodeList>` es de solo lectura (no hay `write_capabilities`).
- **`EncodeProfile` es global, no por flujo** (`settings_panel.py:184-186`, tooltip "compartido por los tres flujos"). Va en la sección `advanced`, no dentro de cada flujo. Dos presets que difieran solo en el perfil se pisan entre flujos.
- **Tipos admitidos: solo `int` y `str`.** Nunca `bool` de JSON. `_mutate` interpola sin coerción (`video_config.py:238`: `f'{key}="{value}"'`), y el diff es textual (`settings_panel.py:599`, `:626`): un `True` cargado del archivo escribiría `Attr="True"` en el XML y además siempre parecería cambiado (`str(True) != '1'`). Las tuplas degradan a listas en JSON.
- **Registrar qué flujos y qué atributos existían al capturar**, más modelo/firmware (`onvif_client.py:65-68` `device_information()`), para poder avisar al aplicar en otra unidad.

### 1.4 Campos mutuamente excluyentes

`día/noche` e `IrcutMode` son el mismo ajuste y no pueden coexistir libres: `set_day_night` solo obedece con `IrcutMode=3` (`presets.py:70`, `docs` §7.1, bug #13), mientras que `IrcutNightStartTime`/`EndTime` solo existen con `IrcutMode=1` (`catalog.py:122-125`). Un preset con `día/noche = Noche` **y** `IrcutMode=1` se pisa a sí mismo en cualquier orden, y el usuario no tiene forma de verlo porque el día/noche no se relee. Modelado correcto: el campo día/noche depende de `IrcutMode==3` y queda vacío ("no tocar") con cualquier otro modo.

### 1.5 De dónde se captura: widgets, no snapshots

La fuente canónica es `_widget_value` (`settings_panel.py:779-786`), que ya produce exactamente las formas de los snapshots (`"1"/"0"` para checkbox, `"HH:mm:ss"` para TimeField, el userData original para ChoiceBox).

**No capturar desde `_capture_snapshot`/`_stream_snapshot`.** Esos dicts solo se refrescan en `_on_loaded` (`settings_panel.py:462-464`, `:473`): guardarían el estado de la cámara en la última lectura y **descartarían en silencio los ajustes que el usuario tiene en pantalla sin aplicar**, que es justo lo contrario del objetivo. Caso especialmente engañoso: `_exposure_snapshot` guarda `self.exp_value.value()` (`settings_panel.py:579`), es decir el valor del **widget**, no el de la cámara.

Sí es correcto (y necesario) capturar el valor de un control **deshabilitado**: `_load_capture` (`settings_panel.py:536-552`) rellena todos los widgets del catálogo antes de que `_refresh_dependencies()` (`:482`) aplique el gris. Un `shutter_speed_day` en gris con `shutter_mode=Automático` contiene un valor real, y es el que se activará si el preset pone el maestro en Manual.

Dos huecos de `_widget_value`: **no cubre el balance de blancos** (`wb_*` no están en `_capture_widgets`) ni `DisablePrivateData` (`<AdvanceEncodeConfig>` sin widget, presente en el documento real: `tests/test_settings_panel.py:28`). No es corrupción: `_mutate` reenvía el documento entero y solo sustituye lo nombrado (`video_config.py:233-241`), así que lo no mapeado se conserva.

---

## 2. Trampas al cargar valores guardados en los widgets, en orden de ejecución

### Orden obligatorio

```
0.  guarda: self._loaded  (settings_panel.py:647) y no estar en busy
1.  silenciar/acumular self.status  (bandera de "carga en curso")
2.  <Capture>: MAESTROS antes que DEPENDIENTES
3.  WB: los cuatro campos como una unidad (o el entero crudo)
4.  por cada flujo:
      EncodeFormat (con blockSignals)   -> _stream_shape_changed(keep_resolution=False)
      Resolution vía select()           -> COMPROBAR el bool devuelto
      _stream_limits_changed(stream)    -> explícito, obligatorio
      FrameRate / BitRate
      Initquant / qp_enable / qp_min / qp_max   (rango fijo, indiferentes al orden)
      Enable
5.  exposición ONVIF: comprobar _exposure_snapshot is None ANTES
6.  llamar a mano self._exposure_hint(self.exp_value.value())
7.  emitir UN único status con todo lo que no se pudo aplicar
8.  día/noche: camino aparte, DESPUÉS (o antes de todo, ver 2.10)
```

### 2.1 `setValue()` recorta en silencio y no emite nada

`BoundedSlider.setValue` (`controls.py:73-79`) bloquea slider y spin: no comprueba rango (el recorte lo hace el QSpinBox) y **no emite `valueChanged`**. Medido: `setValue(12288)` sobre rango (512, 8192) → 8192 sin una palabra. Caso real: preset 1080p@60 aplicado desde 4K, si se manda fps antes que la resolución, 60 se recorta a 20; el cambio posterior de resolución ensancha el rango pero ya no mueve el valor, así que tampoco emite el status de `:421-424`, y `_collect_changes` (`:625-627`) compara 20 contra el snapshot 20 y **no manda `FrameRate`**. La cámara se queda a 20 fps sin aviso. Viola directamente la regla del proyecto.

### 2.2 `adopt()` es para valores de la CÁMARA, prohibido para presets

- `BoundedSlider.adopt` **ensancha el rango** (`controls.py:106`: `self.set_range(min(low, value), max(high, value))`). Un preset viejo con bitrate 12288 guardado en 4K ensancharía la barra por encima de lo que `<CodeList>` declara para 1080P, y ese número acabaría enviado.
- `ChoiceBox.adopt` **inventa una opción** `"X (no listado)"` (`controls.py:153-154`) y la selecciona. Ese valor fantasma entra en `_collect_changes` (`:615-616`) y se escribe a la cámara. Peor: un códec fantasma dispara `_stream_shape_changed` (`:381-394`), que deja el desplegable de resolución vacío y haría viajar `Resolution` como `None`.
- Además el aviso de `adopt` **miente sobre el origen**: dice "la cámara devuelve X".

El aplicador necesita **su propio verbo**: colocar dentro del rango vigente, recortar o rechazar, y AVISAR — el idioma que ya existe en `_stream_limits_changed` (`settings_panel.py:407-424`).

### 2.3 `select()` devuelve False y hoy nadie lo comprueba

`controls.py:137-143`: si el valor no está en la lista devuelve `False` y **deja intacta la selección**. Contrato fijado por `tests/test_settings_panel.py:283-287`. Los dos llamadores actuales lo descartan (`controls.py:132`, `settings_panel.py:392`). Un preset con `Resolution="3072X2048"` sobre un códec que no la lista dejaría la **resolución anterior** puesta (o la primera del códec nuevo si antes se cambió `EncodeFormat`, porque `set_choices` hace `clear()+addItem()` y su `select(previous)` interno también falla dejando índice 0), y luego fps y bitrate se reajustarían contra la resolución equivocada. El aviso de `:421-424` sí saltaría, pero **hablando de la resolución incorrecta**.

### 2.4 `_stream_limits_changed` devuelve sin decir nada cuando no hay fila

`settings_panel.py:401-406`: si el par (códec, resolución) no está en `<CodeList>` (el caso "preset de otra cámara"), `cap is None` y hace `return` inmediato — no toca rangos, no recorta, **no emite nada**. Es decir: "adopt lo marca `(no listado)`" y "`_stream_limits_changed` recorta con aviso" son **excluyentes**, nunca ocurren juntos. No confiar en esa red.

### 2.5 Los `status` intermedios mienten

`_stream_limits_changed` (`:396-429`) mezcla recortar y emitir. La carga lo invoca hasta **tres veces por flujo**: desde `_stream_shape_changed` (`:394`), desde el `currentIndexChanged` que dispara `Resolution.adopt` (`:509`) y desde la llamada explícita (`:512`). Hoy genera avisos espurios contra los valores de construcción (fps=1, kbps=64, líneas `:206`/`:208`) que nadie ve **por accidente**: las tres emisiones caen en la misma invocación síncrona de `_on_loaded` y la última tapa a las anteriores. Al cargar un preset esos avisos **sí serán visibles y serán mentira** ("no admite lo anterior" hablando de valores que el preset está descartando). Acumular en lista, emitir uno al final. **No usar `QSignalBlocker`**: recibe un QObject, no una Signal, y bloquearía también `applied`.

### 2.6 El gris es estado DERIVADO y `_set_busy(False)` lo destruye

`settings_panel.py:321-322` reenciende en bloque todo `self._interactive` sin criterio. Por eso `_on_loaded` encadena `_refresh_dependencies()` (`:482`) y `_refresh_stream_enabled()` por flujo (`:483-484`). Pero **dos caminos no lo hacen**: `_on_apply_error` (`:725`) y el éxito de `_force_day_night` (`:761`, `lambda m: (self._set_busy(False), self.status.emit(...))`). Tras cualquiera de ellos quedan editables controles que el firmware ignora, y `_collect_changes` los envía (medido: `{'WDRValue': 200}` con `WDRMode=0`).

Hay **cuatro** fuentes de gris, no tres: `depends` del catálogo + WB + exposición ONVIF (`_refresh_dependencies`, `:330-348`), flujo activo (`_refresh_stream_enabled`, `:356-370`), QP manual (`_refresh_qp_enabled`, `:350-354`) y **"esta cámara no expone este control"** (`_load_capture`, `:543-544`) / **"ONVIF no respondió"** (`_load_exposure`, `:569-571`), que ninguna de las tres funciones restaura. Si se extrae un `_refresh_all_enabled()`, debe cubrir las cuatro y llamarse también desde `:725` y `:761`.

Nota: un cargador que solo escriba valores con `select`/`adopt`/`setChecked` **no necesita refrescar a mano**: las señales de `:232-241`, `:274`, `:283` y `:300` disparan los refrescos solas, y `ChoiceBox.select()` emite `currentIndexChanged` de forma síncrona sin bloquearla. Medido: `WDRMode=1` + `WDRValue=200` llega completo **en cualquiera de los dos órdenes**.

### 2.7 `isEnabled()` no es la comprobación fiable de "esta cámara no lo tiene"

`_load_capture` marca gris el control ausente (`:543-544`) pero `_set_busy(False)` (`:481`) lo reactiva cinco líneas después, porque los widgets de captura viven en `_interactive` (`:255`) y, a diferencia de `_disable_stream` (`:490-495`), **nadie los saca de la lista**. Solo los que tienen `depends` se vuelven a apagar. Medido quitando `HLC` del documento: `isEnabled=True` con el tooltip "Esta cámara no expone este control" puesto.

Conservar **las dos** comprobaciones, como hace `:596`: `control.attr in self._capture_snapshot` detecta lo que la cámara no expone; `isEnabled()` detecta lo que el firmware ignoraría por `depends`.

### 2.8 Asimetría del filtro `isEnabled()` — capture sí, flujos y WB no

`_collect_changes` descarta los controles de `<Capture>` deshabilitados (`:596`) pero:
- el bucle de flujos (`:613-627`) **no consulta `isEnabled()`**: `qp_min`/`qp_max` con QP en Automático y los widgets de un flujo apagado se envían igual;
- el bloque WB (`:601-607`) **tampoco**: medido, poner el modo en Ganancias manuales, subir rojo a 200 y volver a Automático deja `wb_red.isEnabled()=False` con `value()=200`, y el diff sale `{'WB_RGB': 13140096}`.

Hay que unificar el criterio y, sobre todo, **avisar de lo descartado**: un preset con `WDRValue=200` y `WDRMode=0` se pierde hoy en silencio, y eso es exactamente el "recorte mudo" que el proyecto prohíbe.

### 2.9 La exposición ONVIF tiene una ventana ciega

`_on_applied` llama `self._on_loaded((document, None))` (`:695`), lo que fuerza `_load_exposure(None)` → `_exposure_snapshot = None` (`:572`), y acto seguido `_set_busy(False)` (`:481`) y `_refresh_dependencies` (`:482`) **rehabilitan** `exp_mode`/`exp_value`. En esa ventana `_exposure_change()` (`:639`) devuelve `None` y cualquier ajuste de exposición se descarta en silencio; si era el único cambio, el panel dice "No hay nada que cambiar" (`:653`). La cierra `_reload_exposure_after_apply` (`:718-722`), cuyo handler de error es `lambda _e: None`. Un preset que incluya exposición debe comprobar `_exposure_snapshot is None` explícitamente y avisar; no fiarse del gris.

Además, `BoundedSlider` no emite `valueChanged` desde `setValue`/`adopt`, así que **`_exposure_hint` no se repinta solo**: hoy `_load_exposure` (`:566-579`) no lo llama y la etiqueta se queda con el fps calculado en el constructor (`:306`). Regla general: **ningún refresco puede depender de `valueChanged` de un `BoundedSlider`**.

### 2.10 El día/noche va por su propio camino y su orden importa

No es un atributo de `<Capture>`, no entra en `_collect_changes` y no tiene widget. Secuencia probada (`presets.py:69-84`): escribir `IrcutMode=3` → **releer y verificar** que quedó en 3 → `set_day_night`. Y va **antes del encoder y de la exposición**, porque cambiar de día a noche mueve el obturador por su cuenta y así el preset tiene la última palabra (`presets.py:63-64`, fijado por `tests/test_presets.py:80-84`).

Ojo: un preset que aplique por diff no mandará `IrcutMode=3` si la cámara ya está en Manual, mientras que `presets.py:70` lo escribe incondicionalmente para poder releerlo. Hay que replicar el ciclo escribir→releer→actuar, no solo el diff.

Y `settings_panel.py:750` (`if isinstance(ircut, ChoiceBox) and ircut.current_value() != 3`) mira el **widget**, no el snapshot: falla en las dos direcciones (deja pasar una orden condenada e informa "Forzado: X" en falso; y bloquea una orden que sí funcionaría). Además hardcodea `3` en vez de `IRCUT_MANUAL`.

### 2.11 `_mutate` es atómico y falla al PRIMER atributo desconocido

`video_config.py:238-240` lanza `KeyError` antes de cualquier POST, y en `write_all` todas las mutaciones ocurren antes del primer envío (`:188-199`). Bueno: nunca se escribe basura. Malo: **un solo atributo obsoleto descarta los otros veinte**, el bucle corta en el primero (descubrir N huérfanos exige N intentos), y el usuario ve `Error al aplicar: KeyError: "la cámara no expone el atributo 'X'"` (`worker.py:26` + `settings_panel.py:724-727`). El aplicador debe **filtrar el preset contra los snapshots recién leídos y avisar de una sola vez de todos los campos omitidos**, en lenguaje humano. Nunca pasar el preset crudo a `write_all`.

### 2.12 Encoder por la vía propietaria, no por ONVIF

`presets.py:103` (`onvif.set_encoder(...)`) es la última escritura ONVIF del encoder que queda en producción, y contradice la cabecera del panel (`settings_panel.py:5-10`). Consecuencias medibles de mantenerla: `onvif_client.py:128` emite `ConstantBitRate="false"` **a fuego** (todo preset fuerza VBR en silencio), `BitrateLimit=0` hace el bitrate no verificable, y `Profile` por ONVIF solapa al `EncodeProfile` propietario. Migrar a `<EncodeConfig>`+`<AdvanceEncodeConfig>` añade H265+, QP, CBR/VBR y los flujos 2 y 3.

**Lo que NO se migra:** la exposición sigue por ONVIF a propósito (el obturador propietario para en 10 ms, `catalog.py:89-96`; ONVIF llega a 100 ms), y `set_day_night` es un endpoint aparte en texto plano.

**Lo que se pierde al migrar y hay que reimplementar:** la guarda `gov_length >= fps_limit` de `onvif_client.py:117-121`. Por la vía propietaria el GOP es `Initquant`, un `BoundedSlider(1, 200)` fijo (`settings_panel.py:209`) **sin ninguna validación**, y el firmware castiga sustituyendo el GOP por 4×fps (`docs` §6). Validar `Initquant >= FrameRate` **al GUARDAR**, con aviso.

### 2.13 `restart` debe salir del diff, no ser `True` fijo

`_apply_preset` pasa `restart=True` constante (`settings_panel.py:743`), mientras `_apply_custom` lo calcula (`:657`, `_restart_needed` en `:789-793`). Eso convierte cada pulsación de preset en un derribo del pipeline (`main_window.py:261-262`: `QTimer.singleShot(2500, self.pipeline.restart)` + verificación a 10 s), aunque el preset solo baje la saturación. Con prioridad 1 = latencia, es inaceptable.

Antes de exponer un icono barato/caro hay que **añadir `led_mode` al predicado**: está medido que reinicia el encoder y tira el RTSP (`docs:178`, bug #14) y es un control de `<Capture>` (`catalog.py:130`) que `_restart_needed` nunca inspecciona. Sin medir, y por tanto no declarables como baratos: `EncodeProfile` y los cambios en flujos 2/3.

### 2.14 `BitRateControl`: normalización asimétrica

`settings_panel.py:526-527` normaliza `CVBR`→`VBR` **en el widget**, pero el snapshot se guarda crudo (`:473`) y el diff compara texto plano (`:626`). Reproducido inyectando `CVBR` en el DOC: sin tocar nada, `_collect_changes()` devuelve `{1: {'BitRateControl': 'VBR'}}` y **ningún preset podría ser jamás un no-op**. Arreglo: normalizar el snapshot al guardarlo, no el widget al cargarlo.

---

## 3. Restricciones de persistencia multiplataforma

### 3.1 Ubicación

- **`QStandardPaths.StandardLocation.AppConfigLocation`**, sin subdirectorio extra: el nombre de app ya viene incluido. Medido con la PySide6 6.11.1 del `.venv`: `/home/ggm4n/.config/ufocam`; en Windows `C:\Users\<USER>\AppData\Local\ufocam`. Respeta `$XDG_CONFIG_HOME` absoluto.
- **PROHIBIDO reutilizar el patrón de `main_window.py:294-297`** (`PicturesLocation`). En el Windows de este usuario, Imágenes/Documentos/Escritorio están **redirigidos a OneDrive** (registro comprobado: `My Pictures = C:\Users\Corre\OneDrive\Imágenes`; `C:\Users\Corre\Pictures` no existe). `presets.json` acabaría sincronizado, y con Files On-Demand una lectura de archivo deshidratado bloquea el hilo GUI segundos. Sí se reutiliza el **patrón** (`writableLocation(...) or str(Path.home())` + `mkdir`), no la constante.
- **La ruta se resuelve de forma perezosa, dentro de una función.** La cadena `__main__.py:70` → `main_window.py:33` → `settings_panel.py:54` importa el módulo de presets **antes** de crear la `QApplication` (`__main__.py:72`) y de `setApplicationName("ufocam")` (`:73`). Medido sin QApplication: `AppConfigLocation` devuelve `/home/ggm4n/.config` pelado y el archivo quedaría suelto entre la config de otros programas — fallo **silencioso**.
- **Nunca llamar a `setOrganizationName` una vez publicado el formato.** La ruta se compone anexando organización y luego aplicación: medido, añadir `setOrganizationName("ufocam-org")` mueve el directorio a `~/.config/ufocam-org/ufocam` y los presets "desaparecen" sin error. Hoy el repo no lo llama en ninguna parte.
- **`destino.parent.mkdir(parents=True, exist_ok=True)` antes de escribir.** Qt no crea el directorio (medido: no existe en el primer arranque), y `tempfile.mkstemp(dir=<inexistente>)` lanza `FileNotFoundError` justo la primerísima vez que el usuario guarda un preset.

### 3.2 Escritura atómica

```
destino.parent.mkdir(parents=True, exist_ok=True)
fd, tmp = tempfile.mkstemp(dir=destino.parent, prefix=".presets-", suffix=".tmp")
os.write(fd, datos_bytes) -> os.fsync(fd) -> os.close(fd)
[os.chmod(tmp, 0o644)]  # mkstemp crea 0600 y el destino hereda los permisos del temporal
os.replace(tmp, destino)   # NUNCA os.rename
finally: os.unlink(tmp) si algo falló a medias
```

- **`os.rename` no sirve**: en Windows lanza siempre `FileExistsError` si el destino existe. La propia doc remata: "If you want cross-platform overwriting of the destination, use `replace()`".
- **El temporal va en el MISMO directorio**, no en `%TEMP%`: ambos fallan entre volúmenes (verificado aquí: `OSError [Errno 18] Invalid cross-device link`), y CPython llama a `MoveFileExW` con `MOVEFILE_REPLACE_EXISTING` pero **sin** `MOVEFILE_COPY_ALLOWED`.
- **`os.replace` con ~3 reintentos (0.1/0.2/0.4 s) capturando `OSError`**: en Windows no hay unlink-on-open y un handle de Defender sobre el `.tmp` recién cerrado da `PermissionError`. El modo de fallo es "no se reemplaza", nunca "queda a medias". Si tras los reintentos falla, **avisar con la ruta** por la barra de estado y quedarse el preset en memoria. Precedente del patrón en el repo: `video/pipeline.py:135-150` y `onvif_client.py:111-142`.
- `fsync` del directorio contenedor es solo POSIX (`os.open(dir, O_DIRECTORY)`), en Windows da `PermissionError`: si se hace, va condicionado. Prioridad baja: el repo ni siquiera hace fsync de las capturas PNG.

### 3.3 Encoding y corrupción

- **Escribir `utf-8`** (mejor `json.dumps(...).encode("utf-8")` + `write_bytes`, que evita la traducción `\n`→`\r\n` del modo texto). **Leer `utf-8-sig`.** Asimetría deliberada: un `presets.json` con BOM leído con `utf-8` revienta con `JSONDecodeError: Unexpected UTF-8 BOM` (medido), mensaje que parece corrupción y no lo es; `utf-8-sig` también lee bien un archivo sin BOM, así que no cuesta nada. Notepad antiguo y `Out-File -Encoding utf8` de PowerShell 5.1 dejan BOM.
- `utf-8-sig` **no arregla UTF-16**: `>` en PowerShell 5.1 escribe UTF-16LE y falla con `UnicodeDecodeError`. Ese caso solo lo cubre la cuarentena.
- **Capturar `json.JSONDecodeError`, `UnicodeDecodeError` y `OSError`**, y en los tres: renombrar a `presets.json.corrupto-<sello>`, arrancar con lista vacía y **avisar** por `status` (`settings_panel.py:90` → `main_window.py:183`). Tratarlo como "no hay presets" pierde todos los presets de quien abrió el archivo con notepad.
- **Archivo ausente = caso normal de primer arranque**: lista vacía en silencio. La regla de "nada de recortes mudos" habla de valores, no de un archivo que aún no existe.
- Bug latente relacionado que conviene arreglar de paso: `__main__.py:15` hace `env_file.read_text()` **sin `encoding=`**; en un Windows cp1252 una contraseña con acento se decodifica como mojibake y da un 401 con mensaje engañoso. Verificable en CI con `python -X warn_default_encoding -W error::EncodingWarning` (probado: dispara ahí y en `tools/dump_capabilities.py:53`).

### 3.4 Esquema

- **Versionado y abierto**: pares atributo→valor, no un dataclass cerrado. `Preset` cubre 9 perillas (`presets.py:16-29`); el panel expone ~45 y la fuente es declarativa y crece (`catalog.py:143`).
- **Round-trip de claves desconocidas**: el cargador las conserva y las reescribe, para que una versión vieja no trunque presets creados por una nueva. Pero **al aplicar nunca se mandan a ciegas** (ver 2.11).
- **`esquema` mayor que el soportado → solo lectura + aviso**, nunca sobrescribir.
- **Claves de flujo**: `json.loads` devuelve `"1"` (str). Guardar una lista `[{"stream": 1, "cambios": {...}}]` o hacer `int(k)` explícito. El fallo tiene dos caras y **la primera es muda**: `_find_stream` compara con `str(stream)` (`video_config.py:228`) así que la escritura funciona, pero `streams.get(MAIN_STREAM, {})` (`settings_panel.py:657`) devuelve `{}` con `MAIN_STREAM=1` int, `_restart_needed` da `False` y **el panel deja de avisar del reinicio de vídeo**. El `KeyError: '1'` solo salta en `_stream_widgets[stream]` (`:611`) y `_check_qp_order` (`:684`). Nada de esto aparece en la sesión donde se creó el preset: solo tras reiniciar la app.
- **El nombre es un CAMPO, no una ruta.** Un único archivo elimina de raíz `/`, `\`, `..`, `CON`/`NUL`/`PRN`/`AUX`/`COM1`, los puntos y espacios finales que Windows recorta en silencio, y la asimetría de mayúsculas. El label que ya existe hoy, `"🌙 Noche / búsqueda"` (`presets.py:33`), **contiene una barra**. Duplicados: rechazar o preguntar, **nunca sobrescritura muda** (un dict indexado por nombre pisa sin avisar).
- **Lista negra, nunca en el archivo**: contraseña en claro (`config.py:23`), `soap_token()` (`auth.py:19`, DES-ECB con clave fija `WebLogin` incrustada en el firmware), el MD5 de la cookie (`proprietary.py:46`), cualquier `rtsp://` sin redactar, y el resultado de `stream_uri()` (trae `?password=<MD5>`, credencial reutilizable por replay, `docs:174`). Como mucho, host/IP. Ya existe `rtsp_url_redacted` (`config.py:30-32`). Nota lateral: `tools/dump_capabilities.py:42` escribe `stream_uri` sin redactar en un JSON de disco — fuga real y existente.
- **Las excepciones se ven crudas en la barra de estado**: `worker.py:26` emite `traceback.format_exc(limit=3)` y los consumidores publican `err.splitlines()[-1]` (`settings_panel.py:724-727`). Los mensajes del módulo deben llevar **ruta y causa en una sola línea**, y nunca el contenido del archivo ni los valores.

---

## 4. Restricciones de interfaz

### 4.1 NoFocus e `_interactive` (regla dura)

- Todo widget nuevo nace con `Qt.FocusPolicy.NoFocus` **y entra en `self._interactive`**. Lo segundo no es opcional: `_interactive` gobierna el habilitado (`settings_panel.py:311` y `:321`) y es lo que recorre el guardián `tests/test_settings_panel.py:238-243`.
- Ningún widget de Qt nace NoFocus por defecto: medido en PySide6 6.11.1, `QListWidget`/`QPushButton`/`QLineEdit`/`QCheckBox` = 11 (StrongFocus), `QComboBox`/`QSpinBox`/`QTimeEdit` = 15 (WheelFocus), `QTabWidget`/`QToolButton` = 1 (TabFocus).
- **El guardián NO es recursivo**: `tests/test_settings_panel.py:242-243` comprueba el `focusPolicy()` del widget de primer nivel. Un compuesto (al estilo de `BoundedSlider`, un QWidget NoFocus con QSlider=11 y QSpinBox=15 dentro) **pasaría el test aunque sus hijos robaran el teclado**. Por eso `controls.py:43-44` apaga el foco de cada hijo a mano; cualquier compuesto de presets debe hacer lo mismo.
- Quedarse fuera de `_interactive` no es solo "escaparse del test": `_apply_preset` (`:731`) y `_force_day_night` (`:747`) **no tienen ninguna guarda de reentrada**; el único candado contra la doble pulsación es el `setEnabled(False)` de `_set_busy`.

### 4.2 Teclas vetadas

`ptz_panel.py:21-33` (`_KEYMAP`) reclama Up, Down, Left, Right, Plus, Minus, Slash, Asterisk, PageUp, PageDown, más Espacio (`:171`). Y `:165` captura **además por texto** (`event.text() in ("+","-","/","*")`), así que queda vetada cualquier pulsación que **produzca** esos caracteres (en teclado español, Shift+7 = `/`). Sumar la `S` de captura (`main_window.py:176`). **Libres**: F1–F12 y las cifras de la fila superior sin modificadores (el numérico con BloqNum apagado emite Key_Up/Down/PageUp/PageDown y se lo lleva el PTZ). No existe ningún otro `setShortcut`/`QShortcut` en el repo.

### 4.3 El nombre del preset exige un modal

Un `QLineEdit` permanente y enfocable en el dock se comería todas las teclas del PTZ. Solución: `QInputDialog.getText` o un `QDialog` propio, con el precedente de `discovery_dialog.py:37-38` usado desde `main_window.py:316-317`. **Efecto lateral a documentar**: abrir el modal desactiva la ventana y dispara `main_window.py:345-349` → `ptz_service.emergency_stop()`, es decir, "Guardar preset" **corta cualquier movimiento PTZ en curso**. Es deseable (la regla ya está escrita en `services/ptz.py:6` y `docs:207`), pero hay que decirlo.

**Descartada la edición en línea** (`setEditTriggers` abre un editor delegado que recibe `setFocus` explícito): además de robar el foco, no desactiva la ventana, así que un movimiento iniciado con tecla mantenida seguiría corriendo indefinidamente (su keyRelease iría al editor y `PtzService._active` nunca se limpiaría).

Menú contextual para renombrar/borrar: viable, pero **no es neutro** — un `QMenu` captura el teclado mientras está abierto y no dispara el `emergency_stop` de `ActivationChange` porque un popup no desactiva la ventana. Se acepta solo porque lo abre el ratón y es transitorio.

### 4.4 Forma del contenedor

- **`QHBoxLayout` descartado para N presets.** El dock cuelga de un `QScrollArea` con `setWidgetResizable(True)` y `ScrollBarAlwaysOff` en horizontal (`main_window.py:155-158`), y el groupbox de presets queda fuera de los `_scrolled()` de las pestañas. Qt respeta el `minimumSizeHint` de los `QPushButton`, así que lo que sobra **se recorta y queda inalcanzable**: presets que el usuario creó y ya no puede pulsar. Crecer en vertical, que es donde el dock sí scrollea.
- **`QListWidget` con NoFocus es plenamente utilizable con ratón** (medido: `setCurrentRow` funciona, `itemClicked`/`itemDoubleClicked` conectables, `verticalScrollBar().focusPolicy()` es 0).
- **La caja de presets se queda fuera del `QTabWidget`.** Un preset abarca varias pestañas a la vez (los fijos tocan Codificador, Exposición e IR-cut), así que debe verse desde cualquiera. Además, convertirla en pestaña rompe `tests/test_ui_smoke.py:39` (`_tabs.count() == 4`).

### 4.5 WSLg y QComboBox

Bajo WSLg los `QComboBox` se rompen y por eso se fuerza `xcb` (`__main__.py:60`, con la nota de `:46`: "Con `xcb` el popup se crea con captura y basta uno"). El forzado es **condicional**: se retira si el usuario ya exportó `QT_QPA_PLATFORM`, si no hay `WAYLAND_DISPLAY`, si no hay `DISPLAY` o si no es WSL (`:52-59`). Si se usa un combo para elegir preset: conectar **`activated`** (solo lo emite el usuario), nunca `currentIndexChanged`, y bloquear señales al repoblar — precedentes en `settings_panel.py:389-393` y `:501-504`.

### 4.6 Reconstruir la botonera

`_build_presets()` (`settings_panel.py:151`) se llama **una sola vez**, desde `:118`, y las `QHBoxLayout` internas `row` (`:154`) y `forced` (`:163`) son **variables locales**: no queda ninguna asa para repoblar. Hay que promover el layout (y el groupbox) a atributo y separar construcción de `_refresh_presets()`, que debe rehacer **solo** la fila de presets: el mismo groupbox aloja los botones Forzar día/noche (`:163-171`), que no son presets.

Tres cuidados al repoblar:
1. **Quitar los botones viejos de `_interactive` antes de destruirlos** (patrón de `_disable_stream`, `:490-495`, la única ruta de borrado que existe). Si no, `_set_busy` (`:321`) y `_set_enabled_until_loaded` (`:311`) llamarán `setEnabled()` sobre objetos C++ ya borrados → `RuntimeError` de PySide6.
2. **Reaplicar el estado enabled** tras repoblar: los botones nuevos nacen habilitados y `_set_enabled_until_loaded(False)` solo se ejecuta en `:139`, dentro del constructor.
3. NoFocus + alta en `_interactive` en cada botón nuevo.

### 4.7 `_build_presets` corre antes de que existan los widgets de control

Se invoca en `:118`, y las pestañas que llenan `_stream_widgets` (`:243`) y `_capture_widgets` (`:254`) se construyen en `:121-123`. Durante `_build_presets` ambos dicts están vacíos y no existen `self.profile`, `self.wb_*` ni `self.exp_*`. **No hace falta mover `:118`**: para enumerar controles basta `catalog.GROUPS` (datos de módulo), y para leer valores no sirve reordenar nada (los widgets siguen vacíos hasta `self._loaded = True` en `:480`). La costura correcta es la consulta diferida en el handler del clic, como hace `_force_day_night` (`:749`). Si aun así se moviera, ojo: `layout.addWidget` añade al final, haría falta `insertWidget(0, ...)`.

Y los dos dicts **no son inventario completo**: balance de blancos (`:279-282`), exposición ONVIF (`:292-293`) y `EncodeProfile` (`:182`) viven como atributos sueltos.

### 4.8 Coste del reinicio de vídeo

`main_window.py:253-262`: mensaje de estado + `QTimer.singleShot(2500, self.pipeline.restart)` + `_verify_applied` a los 10 s. El firmware tarda 2-4 s (`docs:147`); el "~5 s" es solo el texto del panel (`:661`, `:735`).

- **Barato** (en caliente): todo `<Capture>` **excepto `led_mode`**, más BitRate, BitRateControl, Initquant, qp_* y los flujos 2/3.
- **Caro**: códec, resolución, fps o Enable del flujo 1.
- **Caro y mal clasificado**: `led_mode` — hoy `_restart_needed` da `False`, `main_window` corta en `:253` sin reconectar, y la caída solo la recoge el backoff exponencial del pipeline (`video/pipeline.py:135-150`), más lento que la reconexión deliberada. **No es una caída permanente**, es un parpadeo más largo; pero antes de pintar un icono barato/caro hay que arreglar el predicado.

---

## 5. Pruebas: qué conservar, qué cambia, qué falta

### 5.0 Restricciones del entorno de pruebas (condicionan el diseño)

- `tests/conftest.py` hace solo dos cosas: `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")` (`:12`) y una `QApplication` de sesión (`:17-22`). **No hay pytest-qt** (`pyproject.toml:17-21`) ni bombeo de eventos. Los callbacks de `run_async` llegan por conexión encolada desde un hilo del `QThreadPool` y **nunca se disparan** sin event loop.
- Consecuencia: la lógica "preset + foto de la cámara → qué se manda" debe ser **invocable síncronamente**, sea como función pura de módulo (lo que hoy hace `presets.apply_preset`, cubierta por dobles) o llamando al callback directo (lo que hace el fixture: `panel._on_loaded((DOC, None))`, `tests/test_settings_panel.py:59`). Si vive dentro del closure `work()`, quedará tan sin cobertura como `_apply_preset` hoy.
- **La ruta del almacén debe ser inyectable.** `conftest.py:22` crea `QApplication([])` **sin nombre**: medido, bajo pytest `applicationName()` es `'conftest.py'` y `AppConfigLocation` da `/home/ggm4n/.config/conftest.py` — dentro de la config real del usuario. `QStandardPaths.setTestModeEnabled(True)` también evita el destrozo, pero devuelve `~/.qttest/config/conftest.py`, no `.../ufocam`.
- **`SettingsPanel` se construye con 4 posicionales en 4 sitios**: `tests/test_settings_panel.py:53-58`, `tests/test_ui_smoke.py:36-38`, `tests/test_ui_smoke.py:61-63` y `src/ufocam/ui/main_window.py:142-144`. Si el almacén entra como parámetro **requerido**, el de `test_settings_panel.py:53` es una fixture → **28 tests rotos** (26 + 2). Entra con default después de `parent`, o por `set_presets()`.
- **Probar contra `FakeCamera(VideoConfig)` con documento XML real** (`tests/test_video_config.py:46-62`), **no contra `FakeVideo`** (`tests/test_presets.py:18-34`), que es duck-typed y no tiene documento: el `KeyError` de `video_config.py:240` **nunca se ejercita desde presets**.
- **Dos constantes `DOC` distintas y ambas se quedan donde están.** `tests/test_settings_panel.py:18-48` es la copia literal del MC800S_AF (36 atributos). `tests/test_video_config.py:24-43` es un fixture **sintético** de 7 atributos (contiene `gainValue`, que `catalog.py:13-14` documenta como inexistente en esta cámara, una fila `CodeList` "ROTA" y una cola `<Cola>` que la cámara no emite) y tres pruebas están cableadas a su contenido exacto. Si se centraliza algo en `conftest.py`, solo el DOC real.

### 5.1 Conservar (adaptando el objeto, no borrando)

| Prueba | Qué fija | Cómo se adapta |
|---|---|---|
| `tests/test_presets.py` (5 funciones, 6 casos) | Los 5 invariantes del **mecanismo** día/noche: `IrcutMode=3` → verificar readback → `set_day_night`; día/noche antes que encoder y exposición; aviso si no queda en Manual; un fallo de red no tumba códec ni exposición; **cero rastro del IR-cut de ONVIF** (`:109-113`) | Construir un `Preset` local en la propia prueba en vez de importar `DAY`/`NIGHT`. Solo se cae la parametrización `("night","day")`. `NIGHT_MODE`/`DAY_MODE` vienen de `camera.video_config` y sobreviven |
| `test_settings_panel.py:213-218` | Un control deshabilitado no se envía | Se conserva tal cual; su gemela para flujos **no existe** y hace falta |
| `test_settings_panel.py:283-287` | `select()` devuelve False sin mover la selección | Se conserva; ahora el aplicador **sí** debe consumir ese bool |
| `test_settings_panel.py:85-93` | Bajar de resolución avisa si recorta el bitrate | Se conserva como modelo del idioma "recortar y avisar" |
| `test_settings_panel.py:238-243` | NoFocus en todo `_interactive` | Se conserva **y se endurece** (ver 5.3) |
| `test_settings_panel.py:158-176` | Sin tocar nada no hay nada que enviar | Se conserva; es la base de "aplicar un preset igual al estado actual no manda nada" |

Sobre `test_no_queda_ni_rastro_del_ircut_de_onvif`: lo que protege es el **fake mudo** (`FakeOnvif` sin `set_ircut`, `tests/test_presets.py:37-58`), no el `assert not hasattr(...)`, que es el fusible que impide que alguien "arregle" un fallo futuro añadiendo el método. Conviene reforzarlo con `assert avisos == []`, porque `presets.py` usa `except Exception` genéricos y un atajo futuro envuelto convertiría el `AttributeError` en un aviso con el test en verde.

### 5.2 Cambian de forma (y una es una trampa de cobertura)

- **`tests/test_camera_rules.py:40-44` `test_presets_respect_gov_rule`** — es un bucle sobre `presets.PRESETS.values()`. Si `PRESETS` pasa a ser el almacén del usuario (vacío en instalación limpia), la prueba queda **VERDE sin ejecutar ninguna assert**. Hoy no es regresión silenciosa a nivel de suite porque `:47-50` y `tests/test_presets.py` fallan ruidosamente; pero en cuanto se borren esos por obsoletos, este sobrevive como **cobertura fantasma**. → Convertir en "un preset con `gov < fps` se rechaza o avisa **al guardarse**". Ojo: la regla no está garantizada por construcción ni hoy — la vía manual del panel ya la permite violar (`FrameRate` 1-60 e `Initquant` 1-200 sin validación cruzada, `settings_panel.py:206-219`, escritos por `write_all` que nunca pasa por `set_encoder`).
- **`tests/test_camera_rules.py:47-50` `test_day_preset_exposure_allows_60fps`** — afirma un valor de un preset de fábrica. → Convertir en validación al guardar: exposición vs fps (100 ms ⇒ 10 fps). El cálculo ya existe en `settings_panel.py:372-374`, pero hoy es una etiqueta viva del slider (`_exposure_hint`, conectada en `:299`), no un aviso al guardar ni cruzada con el `FrameRate` por flujo.
- **`tests/test_ui_smoke.py:56-71`** (todos los botones tienen algo conectado) — con el almacén vacío deja de ver los botones por-preset. Los estáticos ("Guardar", "Borrar", "Renombrar") sí quedan cubiertos. → Fixture con dos presets precargados.
- **`tests/test_ui_smoke.py:39`** (`_tabs.count() == 4`) — solo cambia si los presets pasan a pestaña. Ver 4.4: mejor que no.

### 5.3 Nuevas (mínimo)

**Persistencia**
- `test_los_presets_se_guardan_en_la_ruta_inyectada_y_no_en_el_perfil_del_usuario`
- `test_ida_y_vuelta_guardar_cargar_devuelve_el_mismo_preset`
- `test_un_archivo_de_presets_corrupto_no_impide_arrancar_y_avisa`
- `test_un_archivo_con_bom_se_lee_bien` / `test_un_archivo_utf16_se_pone_en_cuarentena_y_avisa`
- `test_un_archivo_ilegible_por_permisos_no_tumba_el_panel`
- `test_guardar_es_atomico_un_corte_no_deja_el_archivo_a_medias`
- `test_un_preset_guardado_por_una_version_futura_con_campos_de_mas_se_carga_ignorando_lo_desconocido`
- `test_las_claves_de_flujo_sobreviven_la_ida_y_vuelta_como_enteros`
- `test_un_nombre_con_barras_y_puntos_no_escribe_fuera_del_directorio`, `test_un_nombre_reservado_de_windows_se_guarda_y_recupera_igual`, `test_un_nombre_con_emoji_y_acentos_sobrevive_la_ida_y_vuelta`, `test_nombre_vacio_o_solo_espacios_se_rechaza_con_aviso`, `test_dos_presets_con_el_mismo_nombre_no_se_pisan_en_silencio`

**Aplicación**
- `test_un_preset_de_1080p_a_60_fps_no_lo_recorta_por_el_tope_de_20_del_4k` — **este es el canario correcto**, no el bitrate 8192 (8192 está dentro del rango de 4K y es el máximo de 1080P: pasa con cualquier orden). Datos del firmware: 4K H265 = 512-12288 kbps y 5-20 fps; 1080P = 224-8192 y 5-60 (`tests/test_settings_panel.py:39-42`). Complemento por el lado bajo: bitrate 224 se sube a 512 si el panel está en 4K.
- `test_un_preset_fija_codec_y_resolucion_antes_que_fps_y_bitrate`
- `test_un_preset_con_un_codec_que_esta_camara_no_ofrece_avisa_en_vez_de_ignorarse`
- `test_un_preset_con_un_valor_fuera_del_rango_actual_avisa_y_recorta_al_tope_de_la_camara` (gemela de `:85-93`, **no** de `:147`)
- `test_un_preset_con_un_atributo_que_la_camara_no_expone_aplica_el_resto_y_avisa` + `test_ese_preset_no_lanza_keyerror_al_escribir`
- `test_un_preset_no_manda_valores_de_un_flujo_apagado` (o su contraria explícita)
- `test_un_preset_avisa_de_los_valores_que_descarta_por_dependencia`
- `test_aplicar_un_preset_igual_al_estado_actual_no_manda_nada` (y no reinicia el vídeo)
- `test_un_preset_que_solo_toca_la_imagen_no_reinicia_el_video` + `test_un_preset_que_cambia_la_resolucion_si_lo_reinicia` (gemelas de `test_settings_panel.py:223-232`)
- `test_un_preset_con_dia_noche_pone_el_ircut_en_manual_antes_de_pedirlo` + `test_un_preset_sin_dia_noche_no_toca_el_ircut`
- `test_aplicar_un_preset_de_usuario_no_toca_el_ircut_de_onvif` (fake mudo)
- `test_aplicar_un_preset_avisa_de_lo_que_el_firmware_dejo_en_otro_valor` (fake que devuelve un documento distinto al pedido)
- `test_guardar_un_preset_con_gov_menor_que_fps_avisa` + `test_guardar_un_preset_con_exposicion_incompatible_con_los_fps_avisa`

**UI**
- `test_guardar_un_preset_lo_anade_a_la_fila_sin_recargar_la_camara`
- `test_borrar_un_preset_no_deja_su_boton_en_interactive`
- `test_set_busy_sigue_funcionando_tras_borrar_un_preset` y `test_set_enabled_until_loaded_sigue_funcionando_tras_borrar_un_preset`
- `test_reconstruir_la_fila_de_presets_no_hace_crecer_interactive` (`len(panel._interactive)` estable tras N reconstrucciones)
- **Endurecer el guardián de foco**: `panel.findChildren((QComboBox, QSpinBox, QSlider, QLineEdit, QAbstractButton))` con lista blanca explícita, en vez de fiarlo a `_interactive`.
- `test_el_gris_se_recalcula_tras_set_busy_false` (hoy **ningún** test lo cubre; `test_settings_panel.py:249` solo prueba `_set_busy(True)`).

---

## 6. Las TRES decisiones donde más fácil es equivocarse

### 6.1 Por qué vía se escribe el encoder: ONVIF `set_encoder` vs `write_all` propietario

**La decisión**: el encoder va por `<EncodeConfig>` + `<AdvanceEncodeConfig>` (`video.write_all`), no por ONVIF.

**Por qué es fácil equivocarse**: hay **dos autoridades contradictorias dentro del propio repo**. El docstring del panel dice "El codificador va por el API propietario, no por ONVIF" (`settings_panel.py:5-10`), pero `docs/INVESTIGACION_CAMARA.md:16` y `:145` **todavía recomiendan Media2 como "la vía correcta"**, y el único código de presets que existe hoy (`presets.py:103`) usa ONVIF. Quien empiece leyendo la documentación o copiando `apply_preset` elegirá mal, y con razones aparentes.

**Qué se rompe si se elige ONVIF**:
- `onvif_client.py:128` emite `ConstantBitRate="false"` **a fuego**: cada preset fuerza VBR y deshace en silencio el CBR que el usuario dejó puesto.
- `BitrateLimit=0` en el flujo principal: el bitrate escrito es **imposible de verificar**.
- El `Preset` de 11 campos no puede guardar H265+, QP, CBR/VBR ni los flujos 2 y 3.
- Representaciones incompatibles que hay que traducir en cada aplicación: `width/height` int vs `Resolution` cadena, `gov_length` vs `Initquant`, `profile="High"` (`onvif_client.py:124`) vs `EncodeProfile` int (`settings_panel.py:72`).
- Y lo decisivo para la prioridad 1: **`_restart_needed` inspecciona el diff del `<EncodeConfig>` propietario** (`:789-793`), y una escritura ONVIF no genera ninguno. Sin migrar, no se puede calcular el restart y todo preset seguirá siendo caro por construcción.

**Lo que NO se migra** (error simétrico, igual de fácil): la exposición sigue por ONVIF (el obturador propietario para en 10 ms, `catalog.py:89-96`), y `set_day_night` es un endpoint aparte. **Lo que hay que reimplementar**: la guarda `gov >= fps` de `onvif_client.py:117-121`, que se pierde al salir de ONVIF.

**Coste real, sin exagerarlo**: el preset fijo son 11 peticiones HTTP contadas; `write_all` lo baja a **8** si el preset conserva día/noche y exposición, y a 5 solo si se limita a capture/encode. Sobre esta LAN de ~1 ms de RTT (`docs:12`) eso son decenas de ms — **la razón fuerte no es el tiempo de pared** (los segundos vienen del reinicio del encoder, común a ambos caminos, y el panel no se congela porque todo va en `run_async`). La razón es la del propio docstring de `write_all` (`video_config.py:181-186`): evitar releer el documento entre escrituras, porque cada relectura abre la ventana a pisar cambios ajenos, y `apply_preset` reescribe el documento completo por leer-modificar-reescribir **dos veces**.

### 6.2 Cómo se captura y cómo se aplica: widgets vs snapshots vs escritura directa

**La decisión**: capturar de los **widgets** (`_widget_value`), aplicar **a los widgets** y reutilizar el camino de `_apply_custom` (diff + `write_all` + `_restart_needed`). Hay que elegir **una** de las dos vías y documentarla; mezclarlas es lo que produce el desastre.

**Por qué es fácil equivocarse**: las tres opciones parecen equivalentes y cada una tiene un argumento superficial correcto.
- "Capturo de `_capture_snapshot`, así me llevo también los atributos que el catálogo no expone" → **falso y peligroso**: el snapshot solo se refresca en `_on_loaded` (`:462-464`), así que guardaría el estado de la cámara **en la última lectura** y descartaría en silencio lo que el usuario tiene en pantalla sin aplicar; los atributos que el catálogo omite están omitidos por estar **medidos como muertos** (`catalog.py:9-17`) y escribirlos choca con el `KeyError` de `video_config.py:147-152`.
- "Escribo directo con `write_all`, que no consulta `isEnabled()`" → gana en que no depende de un estado de habilitación que hoy se puede quedar rancio (`_set_busy(False)` sin refresco, ver 2.6), pero **pierde el diff contra los snapshots** y **pierde la validación de rango**; y hereda el aviso falso de `_on_applied`.
- "Cargo en widgets, es lo natural" → correcto, pero **no sale gratis**: hay que arreglar el gris derivado, sustituir `adopt` por un verbo propio, comprobar el bool de `select()`, silenciar los `status` intermedios y avisar de los descartes por `depends`.

**Argumento que hay que descartar por falso**: se suele decir que "un preset aplicado por widgets pierde el dependiente si no se pone el maestro primero y se refresca a mano". **Medido: es falso.** `WDRMode=1` + `WDRValue=200` llega completo en cualquiera de los dos órdenes y sin llamar a `_refresh_dependencies()`, porque `settings_panel.py:274` conecta `currentIndexChanged` del maestro al refresco y `ChoiceBox.select()` emite la señal sin bloquearla. **La pérdida real es más estrecha**: un preset que guarde un valor dependiente **sin** guardar un maestro que lo habilite (p. ej. `WDRValue=200` con `WDRMode=0`) se descarta en silencio — y eso hay que avisarlo.

**Lo que se gana eligiendo widgets**: el diff sale gratis (regla dura), el restart se deriva del diff (prioridad 1), y **se arregla de paso un bug vivo**: `_on_applied` construye `solicitado` leyendo los widgets (`:691-694`), que en `_apply_preset` nunca se movieron. Simulado con el DOC real: con la cámara en 3840X2160/20fps/GOP80 y un preset que deja 1080P/60/GOP60, `applied` emite `['resolución: pediste 3840X2160, quedó en 1080P', 'fps: pediste 20, quedó en 60', 'GOP: pediste 80, quedó en 60']` — **la ventana acusa al usuario de haber pedido lo que había antes, y cuanto mejor funciona el preset, más acusaciones**.

**Alternativa aceptable si se prefiere escritura directa**: pasar `solicitado` como argumento explícito a `_on_applied` y extender la comparación al diff completo. Hoy solo cubre 5 de los 10 campos del flujo principal (`:701-706`): quedan sin verificar `Enable`, `BitRateControl`, `qp_*`, los flujos 2 y 3 enteros, todo `<Capture>`, `EncodeProfile` y la exposición.

### 6.3 Cómo se modela el día/noche

**La decisión**: es una **acción de solo escritura con precondición**, no un valor de control. Va como campo explícito del preset (`Día` / `Noche` / `no tocar`), se ejecuta con su propia secuencia y **antes** del encoder y la exposición.

**Por qué es fácil equivocarse**: `IrcutMode` **sí** es un atributo de `<Capture>` y **sí** aparece en el catálogo (`catalog.py:119`), así que parece obvio que basta con guardarlo entre los demás y ya está. Es la trampa más limpia del sistema, porque:
- **No hay ningún readback que la delate.** No existe `get_day_night`; `get_ircut` miente `OFF` (`onvif_client.py:231-233`); el `<Capture>` no trae el estado. Un preset que "casi funciona" es indistinguible de uno que funciona.
- Un preset que solo escriba `<Capture>` pondrá `IrcutMode=3` y **nunca llamará a `setIRCutManual_DayNight`**: el día/noche simplemente no se aplica, y la cámara se queda donde estuviera.
- Al revés, llamar a `set_day_night` sin `IrcutMode=3` hace que **el firmware se trague la orden en silencio** (bug #13, `docs:177`, fijado por `tests/test_presets.py:87-97`).
- Guardar además `IrcutMode=1` con horarios (`catalog.py:122-125`) produce un preset que **se pisa a sí mismo en cualquier orden**, porque `_apply_day_night` escribe `IrcutMode=3` incondicionalmente al inicio (`presets.py:70`).
- Con un aplicador por **diff**, `IrcutMode=3` no se manda si la cámara ya está en Manual — pero `presets.py:70` lo escribe siempre precisamente **para poder releerlo** y verificar (`:74-78`). El ciclo escribir→releer→actuar no es opcional.
- El **orden** también es contraintuitivo: el día/noche va **primero**, antes del encoder y la exposición, porque cambiar de modo mueve el obturador por su cuenta y así el preset tiene la última palabra (`presets.py:63-64`).

**Añadido**: en esta unidad el ICR está atascado y `DayMode` no devuelve el color; el B/N limpio se consigue con `Saturation=0`, que **sí** es un campo del catálogo y sí conviene guardar en el preset.

---

## Anexo: confusiones que el diseño debe evitar (refutadas, pero peligrosas)

1. **`_capture_snapshot` no es "lo que el usuario ve"**, es la última lectura de la cámara. Y `_exposure_snapshot` (`settings_panel.py:579`) guarda el valor del **widget**, no el de la cámara, y solo llama a `adopt` si `micros` es truthy (`:577`) — con `exposure_time_us=0` absorbe lo que el widget mostrara.
2. **`_stream_limits_changed` no "siempre avisa"**: con `cap is None` hace `return` mudo (`:401-406`), y ese es justo el caso "preset de otra cámara". No construir la seguridad sobre ese aviso.
3. **`led_mode` no deja el vídeo caído**: `video/pipeline.py:_run()` reconecta solo con backoff exponencial (1 s → tope 10 s) y `_read_stream` abre con `timeout=(6.0, 6.0)`. El coste es un parpadeo más largo que la reconexión deliberada de `main_window.py:261`, no una pantalla negra permanente.
4. **QSettings no está descartada por "dependencias"**: PySide6 ya es dependencia dura y el repo ya usa `QStandardPaths` (`main_window.py:11`). La regla "100% stdlib" de `pyproject.toml:7-9` está acotada a `src/ufocam/camera/`, no al proyecto. Las razones reales para preferir JSON son el tipado explícito al restaurar (`select` usa `findData` con igualdad exacta, `controls.py:139`; `setValue` exige int, `:73-79`) y que el archivo sea texto editable y copiable — no las dependencias.
5. **`os.path.dirname(sys.executable)` no es `sys._MEIPASS`** y no se borra al salir; es el patrón canónico de app portable de PyInstaller. El argumento para `AppConfigLocation` es OneDrive y la separación config/datos, no ese.
6. **El botón "Guardar preset" no necesita una guarda de ocupado propia** si se registra en `_interactive`: `_set_busy(True)` ya lo apaga y Qt no entrega eventos de ratón a un botón deshabilitado. El error sería **no registrarlo** creyendo que así se evita que se apague.