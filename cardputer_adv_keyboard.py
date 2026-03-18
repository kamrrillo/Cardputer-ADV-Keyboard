# SPDX-License-Identifier: MIT
# cardputer_adv_keyboard.py
#
# Driver nativo TCA8418 para M5Stack Cardputer ADV en MicroPython/UIFlow2
# Autores: kamrrillo + Claude (Anthropic)
# Probado en: UIFlow2 v2.4.2, MicroPython v1.25.0-dirty, M5STACK Cardputer ADV
#
# Uso mínimo:
#   from cardputer_adv_keyboard import Cardputer_Keyboard
#   kb = Cardputer_Keyboard()
#   while True:
#       for key in kb.poll():
#           print(key)
#
# Teclas especiales devueltas como strings:
#   'KEY_ESC', 'KEY_TAB', 'KEY_UP', 'KEY_DOWN', 'KEY_LEFT', 'KEY_RIGHT'
#   'KEY_FN', 'KEY_CAPS'  (solo para referencia, no se emiten al usuario)
#   '\n' = Enter,  '\x08' = Backspace/Del,  ' ' = Space
#
# Modificadores:
#   fn   → activa la capa secundaria de cada tecla (símbolos / flechas)
#   Aa   → toggle caps lock (afecta solo letras)

from machine import Pin, SoftI2C

# ── Dirección y registros del TCA8418 ────────────────────────
_TCA_ADDR    = 0x34
_REG_CFG     = 0x01   # Configuración general
_REG_INT     = 0x02   # Estado de interrupción
_REG_FIFO    = 0x04   # FIFO de eventos de tecla
_REG_KP_GP1  = 0x1D   # KP_GPIO1: asignar pines a modo keypad
_REG_KP_GP2  = 0x1E   # KP_GPIO2
_REG_KP_GP3  = 0x1F   # KP_GPIO3
_REG_GPI_EM1 = 0x09   # GPI event mode

# ── Pines físicos del Cardputer ADV ──────────────────────────
_PIN_SDA = 8
_PIN_SCL = 9
_PIN_IRQ = 11   # Interrupción activa en bajo (PULL_UP interno)

# ── KEYMAP ───────────────────────────────────────────────────
# Formato: keycode -> (capa_normal, capa_fn)
#
# Layout físico del teclado (4 filas):
#
# FILA 1  esc  1   2   3   4   5   6   7   8   9   0   -   =   del
# FILA 2  tab  q   w   e   r   t   y   u   i   o   p   [   ]   \
# FILA 3  fn   Aa  a   s   d   f   g   h   j   k   l   ↑   '   enter
# FILA 4  ctrl opt alt z   x   c   v   b   n   m   ←   ↓   →   space
#
# Los keycodes NO son secuenciales — el TCA8418 los emite
# en orden de columna (barrido por columnas), no por fila:
#   Col1 → keycodes 1, 5, 11, 15, 21, 25, 31, 35, 41, 45, 51, 55, 61, 65
#   Col2 → keycodes 2, 6, 12, 16, 22, 26, 32, 36, 42, 46, 52, 56, 62, 66
#   Col3 → keycodes 3, 7, 13, 17, 23, 27, 33, 37, 43, 47, 53, 57, 63, 67
#   Col4 → keycodes 4, 8, 14, 18, 24, 28, 34, 38, 44, 48, 54, 58, 64, 68

KEYMAP = {
    # ── FILA 1: números y símbolos ────────────────────────────
    1:  ('KEY_ESC', 'KEY_ESC'),
    5:  ('1', '!'),
    11: ('2', '@'),
    15: ('3', '#'),
    21: ('4', '$'),
    25: ('5', '%'),
    31: ('6', '^'),
    35: ('7', '&'),
    41: ('8', '*'),
    45: ('9', '('),
    51: ('0', ')'),
    55: ('-', '_'),
    61: ('=', '+'),
    65: ('\x08', '\x08'),       # del → backspace

    # ── FILA 2: qwerty ───────────────────────────────────────
    2:  ('KEY_TAB', 'KEY_TAB'),
    6:  ('q', 'Q'),
    12: ('w', 'W'),
    16: ('e', 'E'),
    22: ('r', 'R'),
    26: ('t', 'T'),
    32: ('y', 'Y'),
    36: ('u', 'U'),
    42: ('i', 'I'),
    46: ('o', 'O'),
    52: ('p', 'P'),
    56: ('[', '{'),
    62: (']', '}'),
    66: ('\\', '|'),

    # ── FILA 3: asdf + modificadores ─────────────────────────
    3:  ('KEY_FN',   'KEY_FN'),  # fn — modificador, no emite char
    7:  ('KEY_CAPS', 'KEY_CAPS'),# Aa — toggle caps lock
    13: ('a', 'A'),
    17: ('s', 'S'),
    23: ('d', 'D'),
    27: ('f', 'F'),
    33: ('g', 'G'),
    37: ('h', 'H'),
    43: ('j', 'J'),
    47: ('k', 'K'),
    53: ('l', 'L'),
    57: ('KEY_UP', ';'),         # ↑ normal  /  ; con fn
    63: ("'", '"'),
    67: ('\n', '\n'),            # enter

    # ── FILA 4: modificadores + zxcv + flechas ───────────────
    4:  ('KEY_CTRL',  'KEY_CTRL'),
    8:  ('KEY_OPT',   'KEY_OPT'),
    14: ('KEY_ALT',   'KEY_ALT'),
    18: ('z', 'Z'),
    24: ('x', 'X'),
    28: ('c', 'C'),
    34: ('v', 'V'),
    38: ('b', 'B'),
    44: ('n', 'N'),
    48: ('m', 'M'),
    54: ('KEY_LEFT',  ','),      # ← normal  /  , con fn
    58: ('KEY_DOWN',  '.'),      # ↓ normal  /  . con fn
    64: ('KEY_RIGHT', '/'),      # → normal  /  / con fn
    68: (' ', ' '),              # space
}


class Cardputer_Keyboard:
    """
    Driver para el teclado del M5Stack Cardputer ADV.

    El Cardputer ADV usa un chip TCA8418 (I2C, dirección 0x34)
    en lugar de la matriz GPIO directa del Cardputer v1.x.
    UIFlow2 carga el driver equivocado para el ADV, por lo que
    este driver lo reemplaza completamente.

    Parámetros opcionales:
        sda   (int): pin SDA (default 8)
        scl   (int): pin SCL (default 9)
        irq   (int): pin IRQ (default 11)
        freq  (int): frecuencia I2C en Hz (default 400000)
    """

    def __init__(self, sda=_PIN_SDA, scl=_PIN_SCL,
                 irq=_PIN_IRQ, freq=400000):
        self._i2c  = SoftI2C(scl=Pin(scl), sda=Pin(sda), freq=freq)
        self._irq  = Pin(irq, Pin.IN, Pin.PULL_UP)
        self._addr = _TCA_ADDR
        self.fn    = False
        self.caps  = False
        self._buf  = []
        self._init_tca()

    # ── I2C helpers ──────────────────────────────────────────
    def _wr(self, reg, val):
        self._i2c.writeto_mem(self._addr, reg, bytes([val]))

    def _rd(self, reg):
        return self._i2c.readfrom_mem(self._addr, reg, 1)[0]

    # ── Inicialización del TCA8418 ───────────────────────────
    def _init_tca(self):
        """
        Configura el TCA8418 en modo keypad de 8×8.
        Sin esta secuencia el chip permanece en sleep y
        no reporta ninguna tecla.
        """
        self._wr(_REG_KP_GP1,  0xFF)  # todos los pines de GP1 como keypad
        self._wr(_REG_KP_GP2,  0xFF)  # todos los pines de GP2 como keypad
        self._wr(_REG_KP_GP3,  0x00)  # GP3 no usado en el Cardputer ADV
        self._wr(_REG_GPI_EM1, 0x00)  # sin GPIO event mode
        self._wr(_REG_CFG,     0x3E)  # KE_IEN + INT_CFG + OVR_FLOW_IEN
                                       # + K_LCK_EN + AI

    # ── Lectura del FIFO ─────────────────────────────────────
    def _drain_fifo(self):
        """
        Lee hasta 16 eventos del FIFO interno del TCA8418.
        Cada evento es un byte: bit7 = pressed, bits[6:0] = keycode.
        """
        for _ in range(16):
            evt = self._rd(_REG_FIFO)
            if evt == 0:
                break
            pressed = bool(evt & 0x80)
            keynum  = evt & 0x7F
            self._process(keynum, pressed)
        self._wr(_REG_INT, 0xFF)  # limpiar todos los flags de interrupción

    def _process(self, keynum, pressed):
        entry = KEYMAP.get(keynum)
        if entry is None:
            return
        normal, with_fn = entry

        # Modificadores: actualizan estado interno y no emiten char
        if normal == 'KEY_FN':
            self.fn = pressed
            return
        if normal == 'KEY_CAPS':
            if pressed:
                self.caps = not self.caps
            return
        if normal in ('KEY_CTRL', 'KEY_OPT', 'KEY_ALT'):
            return

        # Solo emitir en flanco de bajada (press), no en release
        if not pressed:
            return

        # Resolver capa
        if self.fn:
            char = with_fn
        elif self.caps and len(normal) == 1 and normal.isalpha():
            char = normal.upper()
        else:
            char = normal

        self._buf.append(char)

    # ── API pública ──────────────────────────────────────────
    def poll(self):
        """
        Llama en el loop principal.
        Devuelve una lista (puede estar vacía) con los caracteres
        o teclas especiales detectados desde la última llamada.

        Ejemplo:
            keys = kb.poll()
            for k in keys:
                if k == 'KEY_UP':
                    ...
                elif len(k) == 1:
                    buffer += k
        """
        if self._irq.value() == 0 or self._rd(_REG_INT) & 0x01:
            self._drain_fifo()
        result = self._buf[:]
        self._buf.clear()
        return result

    def wait_key(self, timeout_ms=0):
        """
        Bloquea hasta recibir una tecla (o hasta timeout_ms si > 0).
        Devuelve el primer carácter/tecla recibido, o None si timeout.

        Útil para menús simples que no necesitan loop non-blocking.
        """
        import time
        t0 = time.ticks_ms()
        while True:
            keys = self.poll()
            if keys:
                return keys[0]
            if timeout_ms and time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
                return None
            time.sleep_ms(10)

    @property
    def caps_on(self):
        """True si caps lock está activo."""
        return self.caps

    @property
    def fn_held(self):
        """True si fn está siendo mantenido."""
        return self.fn
