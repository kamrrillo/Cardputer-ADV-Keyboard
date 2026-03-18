# Cardputer ADV — Driver de Teclado para MicroPython

Driver nativo para el chip **TCA8418** del M5Stack Cardputer ADV.
Resuelve la incompatibilidad de teclado que afecta a todos los proyectos
MicroPython/UIFlow2 corriendo en el modelo ADV.

---

## El problema

### Hardware diferente, driver igual

El **Cardputer v1.x** usa una **matriz GPIO directa** para el teclado:
7 pines de entrada × 3 pines de salida, leídos por polling.

El **Cardputer ADV** reemplazó esa matriz por un chip dedicado:
el **TCA8418**, un controlador de teclado I2C de 8×8 teclas.

El problema es que UIFlow2 (al menos hasta la versión 2.4.2) instala
el **driver del v1.x** en el ADV. Esto se confirma inspeccionando el
objeto `Keyboard()` en REPL:

```python
from hardware import Keyboard
kb = Keyboard()
print(kb.__dict__)
# {'input_list': [Pin(13), Pin(15), Pin(3), ...], 'output_list': [Pin(8), ...]}
```

Los pines que aparecen son los de la matriz GPIO del v1, no el I2C del ADV.
El resultado: `kb.is_change()` nunca detecta nada, sin importar qué tecla
se presione.

### El kernel "dirty" (problema adicional)

Al flashear UIFlow2 desde M5Burner sin borrar previamente el dispositivo,
el firmware se escribe en la partición `0x10000` pero el **bootloader
original permanece en `0x0`**. Esto causa que `sys.version` reporte
`v1.25.0-dirty` y que el driver I2C del sistema mantenga un lock
sobre los GPIOs 41/42 (bus I2C del v1.x), impidiendo cualquier
comunicación I2C en esos pines.

**Síntomas del kernel dirty:**
- `SoftI2C(scl=41, sda=42).scan()` devuelve ghosting `[8..119]`
  o vacío `[]`
- El Launcher funciona pero el REPL reporta versión antigua
- M5Burner aparentemente flashea con éxito pero nada cambia

---

## Solución al kernel dirty

Antes de instalar UIFlow2, es necesario borrar completamente el flash:

```bash
# 1. Entrar a modo download: mantener G0, presionar Reset, soltar ambos
# 2. Borrar todo el flash (elimina el bootloader corrupto)
esptool.py --chip esp32s3 --port /dev/ttyACM0 --baud 460800 erase_flash

# 3. Flashear MicroPython oficial desde 0x0 (limpia el bootloader)
esptool.py --chip esp32s3 --port /dev/ttyACM0 --baud 460800 \
  write_flash -z 0x0 ESP32_GENERIC_S3-20241129-v1.24.1.bin

# 4. Verificar que el kernel quedó limpio
# mpremote repl → sys.version debe decir v1.24.1 sin "dirty"

# 5. Abrir M5Burner y flashear UIFlow2 para Cardputer ADV
#    Esto escribe sobre el bootloader limpio correctamente
```

Después del proceso, `sys.version` reportará `v1.25.0-dirty` de nuevo,
pero este "dirty" es **normal y esperado** — es la compilación
personalizada de M5Stack con drivers del Cardputer integrados.
Se distingue del dirty problemático porque `os.uname().machine`
ahora dirá `M5STACK Cardputer with ESP32-S3-FN8` en lugar de
`Generic ESP32S3 module`.

---

## Solución al driver de teclado

### Descubrimiento de los pines reales

El Cardputer ADV tiene dos buses I2C:
- **GPIOs 41/42**: bus del v1.x (AW9523B en el modelo original)
- **GPIOs 8/9**: bus del ADV con el TCA8418

El bus correcto se encontró haciendo un scan exhaustivo:

```python
from machine import Pin, SoftI2C
i2c = SoftI2C(scl=Pin(9), sda=Pin(8), freq=400000)
print(i2c.scan())
# ['0x18', '0x34', '0x69']
# 0x18 = AW9523B (LED/power), 0x34 = TCA8418 (teclado), 0x69 = IMU
```

### Por qué el TCA8418 no responde sin inicialización

El TCA8418 arranca en **modo sleep**. Sin una secuencia de inicialización
explícita, el chip no reporta ningún evento aunque se presionen teclas.
UIFlow2 no ejecuta esta inicialización al usar `hardware.Keyboard` en el ADV.

La secuencia necesaria configura los pines en modo keypad y habilita
las interrupciones:

```python
i2c.writeto_mem(0x34, 0x1D, bytes([0xFF]))  # KP_GPIO1: pines como keypad
i2c.writeto_mem(0x34, 0x1E, bytes([0xFF]))  # KP_GPIO2: pines como keypad
i2c.writeto_mem(0x34, 0x1F, bytes([0x00]))  # KP_GPIO3: no usado
i2c.writeto_mem(0x34, 0x09, bytes([0x00]))  # GPI event mode: off
i2c.writeto_mem(0x34, 0x01, bytes([0x3E]))  # CFG: habilitar keypad + IRQ
```

### Mapa de keycodes

Los keycodes del TCA8418 **no son secuenciales por fila**. El chip
barre por columnas, así que el keycode de cada tecla se obtiene
experimentalmente presionando cada tecla y leyendo el FIFO:

```python
# Leer eventos crudos del FIFO
evt = i2c.readfrom_mem(0x34, 0x04, 1)[0]
pressed = bool(evt & 0x80)   # bit 7 = pressed/released
keynum  = evt & 0x7F         # bits 6:0 = keycode
```

El mapa completo del Cardputer ADV, capturado empíricamente:

```
FILA 1  esc  1   2   3   4   5   6   7   8   9   0   -   =   del
        1    5   11  15  21  25  31  35  41  45  51  55  61  65

FILA 2  tab  q   w   e   r   t   y   u   i   o   p   [   ]   \
        2    6   12  16  22  26  32  36  42  46  52  56  62  66

FILA 3  fn   Aa  a   s   d   f   g   h   j   k   l   ↑   '   enter
        3    7   13  17  23  27  33  37  43  47  53  57  63  67

FILA 4  ctrl opt alt z   x   c   v   b   n   m   ←   ↓   →   space
        4    8   14  18  24  28  34  38  44  48  54  58  64  68
```

Capas secundarias (activadas manteniendo `fn`):
- `↑` → `;`   |   `←` → `,`   |   `↓` → `.`   |   `→` → `/`
- Números → símbolos `! @ # $ % ^ & * ( )`
- Letras → mayúsculas (equivalente a tener `Aa` activo)

---

## Instalación y uso

Copiar `cardputer_adv_keyboard.py` al dispositivo:

```bash
mpremote cp cardputer_adv_keyboard.py :cardputer_adv_keyboard.py
```

### Uso básico (loop non-blocking)

```python
from cardputer_adv_keyboard import Cardputer_Keyboard
import time

kb = Cardputer_Keyboard()

while True:
    for key in kb.poll():
        if key == 'KEY_UP':
            print("arriba")
        elif key == 'KEY_DOWN':
            print("abajo")
        elif key == '\n':
            print("enter")
        elif key == '\x08':
            print("borrar")
        elif len(key) == 1:
            print("char:", key)
    time.sleep_ms(15)
```

### Uso bloqueante (menús simples)

```python
from cardputer_adv_keyboard import Cardputer_Keyboard

kb = Cardputer_Keyboard()

print("Presiona una tecla...")
k = kb.wait_key()
print("Recibido:", repr(k))

# Con timeout de 5 segundos
k = kb.wait_key(timeout_ms=5000)
if k is None:
    print("Timeout")
```

### Referencia de teclas especiales

| Tecla física | Valor devuelto | Con fn |
|---|---|---|
| esc | `'KEY_ESC'` | `'KEY_ESC'` |
| tab | `'KEY_TAB'` | `'KEY_TAB'` |
| enter / ok | `'\n'` | `'\n'` |
| del | `'\x08'` | `'\x08'` |
| space | `' '` | `' '` |
| ↑ (junto a l) | `'KEY_UP'` | `';'` |
| ← | `'KEY_LEFT'` | `','` |
| ↓ | `'KEY_DOWN'` | `'.'` |
| → | `'KEY_RIGHT'` | `'/'` |
| fn | modificador | — |
| Aa | toggle caps | — |
| ctrl / opt / alt | ignorados | — |

---

## Entorno de pruebas

| Campo | Valor |
|---|---|
| Hardware | M5Stack Cardputer ADV (Stamp-S3) |
| Chip teclado | TCA8418 (I2C 0x34, SDA=8, SCL=9, IRQ=11) |
| Firmware | UIFlow2 v2.4.2 |
| MicroPython | v1.25.0-dirty (compilación M5Stack) |
| Sistema operativo | Linux (Ubuntu) |
| Herramientas | mpremote, esptool, M5Burner |

---

## Créditos y referencias

- Diagnóstico del conflicto de TCA8418:
  [bmorcelli/Launcher — interface.cpp](https://github.com/bmorcelli/Launcher/blob/main/boards/m5stack-cardputer/interface.cpp)
- Driver UIFlow2 de referencia:
  [m5stack/uiflow-micropython — startup/cardputeradv](https://github.com/m5stack/uiflow-micropython/tree/master/m5stack/modules/startup/cardputeradv)
- Hoja de datos TCA8418: Texas Instruments SLVSAL4
