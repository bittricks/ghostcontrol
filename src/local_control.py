"""Software input backend: drive the LOCAL machine's keyboard and mouse
through the operating system, with no CH9329 and no capture card.

This is the non-ghost counterpart to ``ch9329.CH9329Controller``. It exposes
the SAME semantic surface the daemon and tools rely on -- ``type_text``,
``press_named_key``, ``key_press``, ``move_absolute``, ``move_relative``,
``click_absolute``, ``release_all_keys`` -- so it drops in wherever a
controller is expected. The chip-only methods (``chip_reset``, ``lock_state``,
``get_info``) are stubbed: there is no HID chip to reset and no hardware lock
LED to read; in software mode the session is already unlocked by whoever runs
the program. Those are reached only by the optional ``hid_reset`` / ``hid_info``
diagnostic actions, never by the typing/verification path.

Trade-off versus the ghost backend: this one IS detectable (a process injects
input, antivirus/anticheat may block it) and cannot act before login or on the
lock screen -- the OS must already be up to receive the input. In exchange it
needs no hardware, which is the whole point of offering it.

Design for testability: every method appends high-level *events* and hands them
to ``self._emit``. The default emitter translates them into Win32 ``SendInput``
calls; tests inject a recorder instead, so the mapping is verified without a
real desktop. ``dry_run=True`` records into ``self.events`` and emits nothing.

Keyboard model: the CH9329 speaks USB HID usage ids; Windows ``SendInput``
speaks virtual-key codes. ``type_text`` sidesteps the whole problem by injecting
Unicode directly (any glyph, independent of the target layout), while
``key_press`` / ``press_named_key`` translate HID usage -> VK through the tables
below, covering exactly the keys the codebase uses.
"""
import ctypes
import logging
import sys
import time

import hid_keycodes

logger = logging.getLogger(__name__)

# Mouse buttons -- same integer values as ch9329, so callers are interchangeable.
BUTTON_LEFT = 0x01
BUTTON_RIGHT = 0x02
BUTTON_MIDDLE = 0x04

# --- HID usage -> Windows virtual-key -----------------------------------
# Named keys: hid_keycodes.NAMED_KEYS maps name -> HID usage; here name -> VK.
_NAMED_VK = {
    "enter": 0x0D, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
    "tab": 0x09, "space": 0x20, "capslock": 0x14,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "printscreen": 0x2C, "scrolllock": 0x91, "pause": 0x13, "insert": 0x2D,
    "home": 0x24, "pageup": 0x21, "delete": 0x2E, "end": 0x23, "pagedown": 0x22,
    "right": 0x27, "left": 0x25, "down": 0x28, "up": 0x26,
}
# Keys the OS treats as "extended" (needs KEYEVENTF_EXTENDEDKEY for correct
# behavior): navigation cluster, arrows and print-screen.
_EXTENDED_NAMES = frozenset({
    "insert", "home", "pageup", "delete", "end", "pagedown",
    "right", "left", "down", "up", "printscreen",
})


def _build_usage_to_vk():
    usage_to_vk = {}
    extended_usages = set()
    # Named keys, bridged name -> usage (hid_keycodes) and name -> VK (here).
    for name, usage in hid_keycodes.NAMED_KEYS.items():
        vk = _NAMED_VK.get(name)
        if vk is None:
            continue
        usage_to_vk[usage] = vk
        if name in _EXTENDED_NAMES:
            extended_usages.add(usage)
    # Letters a-z: HID 0x04..0x1D -> VK 'A'..'Z' (0x41..0x5A).
    for i in range(26):
        usage_to_vk[0x04 + i] = 0x41 + i
    # Digits 1-9 then 0: HID 0x1E..0x27 -> VK '1'..'9','0'.
    for i in range(9):
        usage_to_vk[0x1E + i] = 0x31 + i
    usage_to_vk[0x27] = 0x30
    return usage_to_vk, frozenset(extended_usages)


HID_USAGE_TO_VK, _EXTENDED_USAGES = _build_usage_to_vk()

# Modifier byte bit -> virtual-key (left/right ctrl, shift, alt, gui/win).
_MODIFIER_VK = [
    (hid_keycodes.MODIFIER_LEFT_CTRL, 0xA2),
    (hid_keycodes.MODIFIER_LEFT_SHIFT, 0xA0),
    (hid_keycodes.MODIFIER_LEFT_ALT, 0xA4),
    (hid_keycodes.MODIFIER_LEFT_GUI, 0x5B),
    (hid_keycodes.MODIFIER_RIGHT_CTRL, 0xA3),
    (hid_keycodes.MODIFIER_RIGHT_SHIFT, 0xA1),
    (hid_keycodes.MODIFIER_RIGHT_ALT, 0xA5),
    (hid_keycodes.MODIFIER_RIGHT_GUI, 0x5C),
]
_BUTTON_NAMES = {BUTTON_LEFT: "left", BUTTON_RIGHT: "right", BUTTON_MIDDLE: "middle"}


def _modifier_vks(modifier):
    return [vk for bit, vk in _MODIFIER_VK if modifier & bit]


# --- Win32 SendInput structures (defined on any OS; only called on Windows) ---
_WORD = ctypes.c_ushort
_DWORD = ctypes.c_ulong
_LONG = ctypes.c_long
_ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_BUTTON_FLAGS = {
    "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
    "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
    "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
}


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", _LONG), ("dy", _LONG), ("mouseData", _DWORD),
                ("dwFlags", _DWORD), ("time", _DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", _WORD), ("wScan", _WORD), ("dwFlags", _DWORD),
                ("time", _DWORD), ("dwExtraInfo", _ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", _DWORD), ("u", _INPUTUNION)]


def _struct_for_event(event):
    """Translate one high-level event tuple into a Win32 _INPUT struct."""
    kind = event[0]
    if kind == "key":
        _, vk, down, extended = event
        flags = 0 if down else _KEYEVENTF_KEYUP
        if extended:
            flags |= _KEYEVENTF_EXTENDEDKEY
        ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
        return _INPUT(type=_INPUT_KEYBOARD, u=_INPUTUNION(ki=ki))
    if kind == "char":
        _, codepoint, down = event
        flags = _KEYEVENTF_UNICODE | (0 if down else _KEYEVENTF_KEYUP)
        ki = _KEYBDINPUT(wVk=0, wScan=codepoint, dwFlags=flags, time=0, dwExtraInfo=0)
        return _INPUT(type=_INPUT_KEYBOARD, u=_INPUTUNION(ki=ki))
    if kind == "move_abs":
        _, nx, ny = event
        flags = _MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK
        mi = _MOUSEINPUT(dx=nx, dy=ny, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
        return _INPUT(type=_INPUT_MOUSE, u=_INPUTUNION(mi=mi))
    if kind == "move_rel":
        _, dx, dy = event
        mi = _MOUSEINPUT(dx=dx, dy=dy, mouseData=0, dwFlags=_MOUSEEVENTF_MOVE,
                         time=0, dwExtraInfo=0)
        return _INPUT(type=_INPUT_MOUSE, u=_INPUTUNION(mi=mi))
    if kind == "button":
        _, name, down = event
        down_flag, up_flag = _BUTTON_FLAGS[name]
        mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0,
                         dwFlags=(down_flag if down else up_flag),
                         time=0, dwExtraInfo=0)
        return _INPUT(type=_INPUT_MOUSE, u=_INPUTUNION(mi=mi))
    if kind == "wheel":
        _, delta = event
        mi = _MOUSEINPUT(dx=0, dy=0, mouseData=delta, dwFlags=_MOUSEEVENTF_WHEEL,
                         time=0, dwExtraInfo=0)
        return _INPUT(type=_INPUT_MOUSE, u=_INPUTUNION(mi=mi))
    raise ValueError("unknown input event: %r" % (event,))


def _send_input(events):
    """Default emitter: push events to the OS via user32.SendInput (Windows)."""
    if sys.platform != "win32":
        raise RuntimeError(
            "the local (software) backend needs Windows SendInput; "
            "this platform is %r" % sys.platform)
    structs = [_struct_for_event(e) for e in events]
    if not structs:
        return
    array = (_INPUT * len(structs))(*structs)
    sent = ctypes.windll.user32.SendInput(len(structs), array, ctypes.sizeof(_INPUT))
    if sent != len(structs):
        raise OSError("SendInput injected %d of %d events" % (sent, len(structs)))


def _normalize(value, dimension):
    """Pixel -> 0..65535 absolute coordinate for MOUSEEVENTF_ABSOLUTE."""
    if dimension <= 1:
        return 0
    n = int(round(value * 65535.0 / (dimension - 1)))
    return max(0, min(65535, n))


class LocalController:
    """Keyboard/mouse over the OS. Drop-in for CH9329Controller's semantics."""

    def __init__(self, emit=None, sleep=None, dry_run=False):
        self.dry_run = dry_run
        self.events = []  # populated in dry_run (and always, as a record)
        self._sleep = sleep if sleep is not None else time.sleep
        if dry_run:
            self._emit = self._record
        else:
            self._emit = emit if emit is not None else _send_input

    def _record(self, events):
        self.events.extend(events)

    def _dispatch(self, events):
        self.events.extend(events)
        if not self.dry_run:
            self._emit(events)

    # --- keyboard -------------------------------------------------------
    def type_text(self, text, char_delay=0.03, allow_unverified=False):
        """Type arbitrary text via Unicode injection (layout-independent).

        ``allow_unverified`` is accepted for signature compatibility with the
        hardware backend; Unicode injection emits any glyph directly, so the
        ABNT2 verification gate does not apply here."""
        for ch in text:
            if ch == "\n":
                self.press_named_key("enter")
            elif ch == "\t":
                self.press_named_key("tab")
            else:
                for codepoint in _codepoints(ch):
                    self._dispatch([("char", codepoint, True),
                                    ("char", codepoint, False)])
            if char_delay:
                self._sleep(char_delay)

    def key_press(self, keycode, modifier=0, hold_seconds=0.0):
        """Press one HID-usage key, optionally with modifiers held around it."""
        vk = HID_USAGE_TO_VK.get(keycode)
        if vk is None:
            raise ValueError("no Windows virtual-key for HID usage 0x%02X" % keycode)
        extended = keycode in _EXTENDED_USAGES
        mods = _modifier_vks(modifier)
        self._dispatch([("key", m, True, False) for m in mods])
        self._dispatch([("key", vk, True, extended)])
        if hold_seconds:
            self._sleep(hold_seconds)
        self._dispatch([("key", vk, False, extended)])
        self._dispatch([("key", m, False, False) for m in reversed(mods)])

    def press_named_key(self, name, modifier=0):
        usage = hid_keycodes.named_key_to_usage(name)
        if usage is None:
            raise ValueError("unknown named key: %r" % name)
        self.key_press(usage, modifier=modifier)

    def release_all_keys(self):
        """Release every modifier, defensively, in case one is stuck down."""
        self._dispatch([("key", vk, False, False) for _, vk in _MODIFIER_VK])

    # --- mouse ----------------------------------------------------------
    def move_absolute(self, x, y, screen_w, screen_h, buttons=0, wheel=0):
        self._dispatch([("move_abs", _normalize(x, screen_w), _normalize(y, screen_h))])
        if wheel:
            self._dispatch([("wheel", int(wheel) * 120)])

    def move_relative(self, dx, dy, buttons=0, wheel=0):
        self._dispatch([("move_rel", int(dx), int(dy))])
        if wheel:
            self._dispatch([("wheel", int(wheel) * 120)])

    def click_absolute(self, x, y, screen_w, screen_h, button=BUTTON_LEFT):
        name = _BUTTON_NAMES.get(button, "left")
        self._dispatch([("move_abs", _normalize(x, screen_w), _normalize(y, screen_h))])
        self._dispatch([("button", name, True), ("button", name, False)])

    # --- lifecycle / chip-only stubs ------------------------------------
    def close(self):
        pass

    def reconnect(self):
        pass

    def chip_reset(self):
        """No HID chip in software mode; nothing to reset."""
        return None

    def lock_state(self):
        """No hardware lock LEDs in software mode; the session is already
        unlocked by whoever runs the program."""
        return {"backend": "local", "note": "no HID lock state in software mode"}

    def get_info(self):
        return {"backend": "local", "version": "software", "usb_connected": True}


def _codepoints(ch):
    """Unicode code units for SendInput: astral chars become a surrogate pair."""
    cp = ord(ch)
    if cp > 0xFFFF:
        cp -= 0x10000
        return [0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF)]
    return [cp]
