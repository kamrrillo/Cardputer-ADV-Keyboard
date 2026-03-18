# Cardputer ADV — MicroPython Keyboard Driver

If you landed here because `hardware.Keyboard` does absolutely nothing on your
Cardputer ADV, you're in the right place.

---

## What's going on

The Cardputer ADV replaced the original v1.x GPIO keyboard matrix with a
**TCA8418** — a dedicated I2C keyboard controller at address `0x34`.
UIFlow2 (at least up to v2.4.2) doesn't know about this and loads the old
GPIO matrix driver instead. The result is that `Keyboard()` instantiates
without errors, `is_change()` never triggers, and you spend a very long time
wondering if your hardware is broken.

It isn't. You can confirm the TCA8418 is alive and well:

```python
from machine import Pin, SoftI2C
i2c = SoftI2C(scl=Pin(9), sda=Pin(8), freq=400000)
print(i2c.scan())
# [0x18, 0x34, 0x69]
# 0x34 is the TCA8418 — it's there, just never initialized
```

The other thing nobody tells you: the TCA8418 boots in sleep mode. Without an
explicit init sequence it will never report a keypress, even if the I2C
communication is working fine.

---

## The dirty kernel problem (and how to fix it)

If `sys.version` shows `v1.25.0-dirty` and flashing UIFlow2 through M5Burner
doesn't seem to change anything, the issue is that M5Burner writes to `0x10000`
but leaves the original bootloader at `0x0` untouched. The old bootloader holds
a hardware lock on GPIOs 41/42 (the v1.x I2C bus), and the "dirty" label never
goes away.

The fix is to wipe everything first:

```bash
# Put the device in download mode: hold G0, press Reset, release both
esptool.py --chip esp32s3 --port /dev/ttyACM0 --baud 460800 erase_flash

# Flash stock MicroPython to 0x0 — this installs a clean bootloader
esptool.py --chip esp32s3 --port /dev/ttyACM0 --baud 460800 \
  write_flash -z 0x0 ESP32_GENERIC_S3-20241129-v1.24.1.bin

# Now open M5Burner and flash UIFlow2 for Cardputer ADV normally
```

After this, `sys.version` will still say `dirty` — that's fine, it's M5Stack's
custom build. What matters is that `os.uname().machine` now says
`M5STACK Cardputer with ESP32-S3-FN8` instead of `Generic ESP32S3 module`.

---

## The driver

Drop `cardputer_adv_keyboard.py` on your device:

```bash
mpremote cp cardputer_adv_keyboard.py :cardputer_adv_keyboard.py
```

Basic usage:

```python
from cardputer_adv_keyboard import Cardputer_Keyboard
import time

kb = Cardputer_Keyboard()

while True:
    for key in kb.poll():
        if key == 'KEY_UP':
            pass   # navigate up
        elif key == '\n':
            pass   # enter
        elif key == '\x08':
            pass   # backspace
        elif len(key) == 1:
            pass   # printable character
    time.sleep_ms(15)
```

If you just need to wait for a single keypress:

```python
k = kb.wait_key()           # blocks until a key is pressed
k = kb.wait_key(5000)       # same, but returns None after 5 seconds
```

---

## Key reference

| Key | Normal | fn held |
|-----|--------|---------|
| esc | `KEY_ESC` | `KEY_ESC` |
| tab | `KEY_TAB` | `KEY_TAB` |
| enter | `\n` | `\n` |
| del | `\x08` | `\x08` |
| space | ` ` | ` ` |
| ↑ (next to l) | `KEY_UP` | `;` |
| ← | `KEY_LEFT` | `,` |
| ↓ | `KEY_DOWN` | `.` |
| → | `KEY_RIGHT` | `/` |
| numbers | `1 2 3 ...` | `! @ # ...` |
| Aa | caps lock toggle | — |
| fn / ctrl / opt / alt | modifiers, not emitted | — |

---

## Keycode map

The TCA8418 scans by column, not by row, so the keycodes are not sequential
across a row. This map was captured by pressing every key individually and
reading the FIFO:

```
ROW 1   esc  1   2   3   4   5   6   7   8   9   0   -   =   del
         1   5  11  15  21  25  31  35  41  45  51  55  61  65

ROW 2   tab  q   w   e   r   t   y   u   i   o   p   [   ]   \
         2   6  12  16  22  26  32  36  42  46  52  56  62  66

ROW 3   fn   Aa  a   s   d   f   g   h   j   k   l   ↑   '  enter
         3   7  13  17  23  27  33  37  43  47  53  57  63  67

ROW 4  ctrl opt alt  z   x   c   v   b   n   m   ←   ↓   →  space
         4   8  14  18  24  28  34  38  44  48  54  58  64  68
```

---

## Hardware details

| | |
|---|---|
| Device | M5Stack Cardputer ADV (Stamp-S3) |
| Keyboard chip | TCA8418 — I2C `0x34`, SDA=8, SCL=9, IRQ=11 |
| Firmware | UIFlow2 v2.4.2 |
| MicroPython | v1.25.0-dirty (M5Stack build) |

---

## References

- [bmorcelli/Launcher — interface.cpp](https://github.com/bmorcelli/Launcher/blob/main/boards/m5stack-cardputer/interface.cpp) — where the TCA8418 conflict was first documented
- [m5stack/uiflow-micropython](https://github.com/m5stack/uiflow-micropython/tree/master/m5stack/modules/startup/cardputeradv) — UIFlow2 startup code for reference
- TCA8418 datasheet — Texas Instruments SLVSAL4
