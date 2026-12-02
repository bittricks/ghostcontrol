# -*- coding: utf-8 -*-
"""Tests for the software input backend (local_control.LocalController).

The desktop is never touched: a recorder captures the high-level events each
method emits, so the HID-usage -> virtual-key mapping, the Unicode typing path
and the mouse math are all verified headlessly. A couple of tests go one layer
deeper and check the ctypes INPUT struct, still without calling SendInput.
"""
import ctypes

import pytest

import hid_keycodes
import local_control
from local_control import LocalController


def make(**kw):
    """A controller whose events land in a list, with sleep disabled."""
    rec = []
    kw.setdefault("sleep", lambda *_a, **_k: None)
    c = LocalController(emit=lambda evs: rec.extend(evs), **kw)
    return c, rec


def test_type_text_injects_unicode_codepoints():
    c, rec = make()
    c.type_text("Hi", char_delay=0)
    assert rec == [
        ("char", ord("H"), True), ("char", ord("H"), False),
        ("char", ord("i"), True), ("char", ord("i"), False),
    ]


def test_type_text_accented_char_is_one_codepoint():
    # Unicode injection types any glyph directly -- no dead-key dance.
    c, rec = make()
    c.type_text("ç", char_delay=0)
    assert rec == [("char", ord("ç"), True), ("char", ord("ç"), False)]


def test_type_text_newline_and_tab_become_named_keys():
    c, rec = make()
    c.type_text("a\n\t", char_delay=0)
    assert ("char", ord("a"), True) in rec
    assert ("key", 0x0D, True, False) in rec   # Enter
    assert ("key", 0x09, True, False) in rec   # Tab


def test_astral_char_becomes_surrogate_pair():
    c, rec = make()
    c.type_text("\U0001F600", char_delay=0)  # 😀
    downs = [e for e in rec if e[0] == "char" and e[2] is True]
    assert len(downs) == 2
    assert all(0xD800 <= e[1] <= 0xDFFF for e in downs)


def test_press_named_key_maps_to_virtual_key():
    c, rec = make()
    c.press_named_key("f5")
    assert rec == [("key", 0x74, True, False), ("key", 0x74, False, False)]


def test_press_named_key_right_is_extended():
    c, rec = make()
    c.press_named_key("right")
    assert rec == [("key", 0x27, True, True), ("key", 0x27, False, True)]


def test_key_press_wraps_key_in_modifier_down_up():
    c, rec = make()
    usage = hid_keycodes.named_key_to_usage("enter")
    c.key_press(usage, modifier=hid_keycodes.MODIFIER_LEFT_CTRL)
    assert rec == [
        ("key", 0xA2, True, False),    # Ctrl down
        ("key", 0x0D, True, False),    # Enter down
        ("key", 0x0D, False, False),   # Enter up
        ("key", 0xA2, False, False),   # Ctrl up
    ]


def test_key_press_unknown_usage_raises():
    c, _ = make()
    with pytest.raises(ValueError):
        c.key_press(0xFF)


def test_press_named_key_unknown_raises():
    c, _ = make()
    with pytest.raises(ValueError):
        c.press_named_key("nope")


def test_usage_to_vk_covers_every_named_key():
    for name, usage in hid_keycodes.NAMED_KEYS.items():
        assert usage in local_control.HID_USAGE_TO_VK, \
            "no VK mapping for named key %r (usage 0x%02X)" % (name, usage)


def test_usage_to_vk_covers_letters_and_digits():
    for ch in "abzAZ":
        usage = hid_keycodes.named_key_to_usage(ch)  # None for letters
    # letters: usage 0x04 is 'a'
    assert local_control.HID_USAGE_TO_VK[0x04] == 0x41  # 'A'
    assert local_control.HID_USAGE_TO_VK[0x1D] == 0x5A  # 'Z'
    assert local_control.HID_USAGE_TO_VK[0x1E] == 0x31  # '1'
    assert local_control.HID_USAGE_TO_VK[0x27] == 0x30  # '0'


def test_click_absolute_moves_then_presses_and_releases():
    c, rec = make()
    c.click_absolute(0, 0, 1920, 1080)
    assert rec == [
        ("move_abs", 0, 0),
        ("button", "left", True),
        ("button", "left", False),
    ]


def test_absolute_center_normalizes_to_mid_range():
    assert local_control._normalize(960, 1920) == pytest.approx(32768, abs=40)
    assert local_control._normalize(0, 1920) == 0
    assert local_control._normalize(1919, 1920) == 65535


def test_click_absolute_right_button():
    c, rec = make()
    c.click_absolute(10, 10, 1920, 1080, button=local_control.BUTTON_RIGHT)
    assert ("button", "right", True) in rec


def test_move_relative_passes_deltas():
    c, rec = make()
    c.move_relative(-5, 7)
    assert rec == [("move_rel", -5, 7)]


def test_release_all_keys_releases_every_modifier():
    c, rec = make()
    c.release_all_keys()
    ups = [e for e in rec if e[0] == "key" and e[2] is False]
    assert len(ups) == 8  # 4 left + 4 right modifiers
    assert all(e[3] is False for e in ups)


def test_dry_run_records_without_emitting():
    emitted = []

    def boom(_):
        emitted.append("called")

    c = LocalController(emit=boom, sleep=lambda *_a, **_k: None, dry_run=True)
    c.press_named_key("enter")
    assert emitted == []           # emitter never invoked in dry-run
    assert c.events               # but the intent was recorded


def test_lock_state_and_chip_reset_are_safe_stubs():
    c, _ = make()
    assert c.chip_reset() is None
    info = c.lock_state()
    assert info["backend"] == "local"
    assert c.get_info()["usb_connected"] is True


# --- one layer deeper: the ctypes INPUT struct, still no SendInput ---------
def test_struct_for_key_event():
    inp = local_control._struct_for_event(("key", 0x41, True, False))
    assert inp.type == local_control._INPUT_KEYBOARD
    assert inp.u.ki.wVk == 0x41
    assert inp.u.ki.dwFlags & local_control._KEYEVENTF_KEYUP == 0


def test_struct_for_char_event_sets_unicode_flag():
    inp = local_control._struct_for_event(("char", ord("ç"), True))
    assert inp.u.ki.wVk == 0
    assert inp.u.ki.wScan == ord("ç")
    assert inp.u.ki.dwFlags & local_control._KEYEVENTF_UNICODE


def test_struct_for_mouse_absolute_sets_absolute_flag():
    inp = local_control._struct_for_event(("move_abs", 100, 200))
    assert inp.type == local_control._INPUT_MOUSE
    assert inp.u.mi.dwFlags & local_control._MOUSEEVENTF_ABSOLUTE
    assert inp.u.mi.dx == 100 and inp.u.mi.dy == 200


def test_struct_for_unknown_event_raises():
    with pytest.raises(ValueError):
        local_control._struct_for_event(("teleport", 1, 2))
