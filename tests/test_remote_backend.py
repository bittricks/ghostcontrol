# -*- coding: utf-8 -*-
"""Tests for the remote backend (client + agent) and its wire protocol.

No sockets and no threads: a buffer-backed transport carries framed messages,
so the handshake, every command's mapping and the capture round-trip are all
exercised deterministically in memory.
"""
import numpy as np
import pytest

import capture_utils
import controller_utils
import remote_backend
import remote_protocol
from remote_backend import (RemoteController, RemoteScreenSource, dispatch,
                            handle_connection)
from remote_protocol import recv_message, send_message, token_matches


class FakeTransport:
    """send_all appends to outbound; recv_exact drains inbound (EOF when dry)."""

    def __init__(self, inbound=b""):
        self.inbound = bytearray(inbound)
        self.outbound = bytearray()
        self.closed = False

    def send_all(self, data):
        self.outbound += data

    def recv_exact(self, n):
        if len(self.inbound) < n:
            raise EOFError("buffer exhausted")
        chunk = bytes(self.inbound[:n])
        del self.inbound[:n]
        return chunk

    def close(self):
        self.closed = True


def encode(*messages):
    """Serialize (header, blob) pairs into one wire buffer."""
    t = FakeTransport()
    for msg in messages:
        if isinstance(msg, tuple):
            send_message(t, msg[0], msg[1])
        else:
            send_message(t, msg)
    return bytes(t.outbound)


def decode_all(buffer):
    """Read every framed message out of a buffer."""
    t = FakeTransport(buffer)
    out = []
    while t.inbound:
        out.append(recv_message(t))
    return out


class FakeController:
    def __init__(self):
        self.calls = []

    def type_text(self, text, char_delay=0.03, allow_unverified=False):
        self.calls.append(("type_text", text, char_delay, allow_unverified))

    def key_press(self, keycode, modifier=0, hold_seconds=0.0):
        self.calls.append(("key_press", keycode, modifier, hold_seconds))

    def press_named_key(self, name, modifier=0):
        self.calls.append(("press_named_key", name, modifier))

    def release_all_keys(self):
        self.calls.append(("release_all_keys",))

    def move_absolute(self, x, y, screen_w, screen_h, buttons=0, wheel=0):
        self.calls.append(("move_absolute", x, y, screen_w, screen_h))

    def move_relative(self, dx, dy, buttons=0, wheel=0):
        self.calls.append(("move_relative", dx, dy))

    def click_absolute(self, x, y, screen_w, screen_h, button=0x01):
        self.calls.append(("click_absolute", x, y, screen_w, screen_h, button))

    def chip_reset(self):
        self.calls.append(("chip_reset",))

    def lock_state(self):
        return {"backend": "fake"}

    def get_info(self):
        return {"backend": "fake", "usb_connected": True}


class FakeScreen:
    def __init__(self, frame=None, ok=True):
        self.frame = frame if frame is not None else np.zeros((3, 4, 3), np.uint8)
        self.ok = ok

    def read(self):
        return self.ok, (self.frame if self.ok else None)


# --- protocol -----------------------------------------------------------
def test_framing_round_trip_with_blob():
    buf = encode(({"op": "x", "n": 5}, b"\x00\x01\x02"))
    (header, blob), = decode_all(buf)
    assert header == {"op": "x", "n": 5}
    assert blob == b"\x00\x01\x02"


def test_recv_rejects_absurd_header_length():
    import struct
    t = FakeTransport(struct.pack(">I", remote_protocol.MAX_HEADER_BYTES + 1))
    with pytest.raises(ValueError):
        recv_message(t)


def test_token_matches():
    assert token_matches("s3cret", "s3cret")
    assert not token_matches("s3cret", "wrong")
    assert not token_matches("s3cret", None)
    assert token_matches("", "anything")   # no token configured => open


# --- dispatch (agent core) ---------------------------------------------
def test_dispatch_type_text():
    ctrl = FakeController()
    reply, blob = dispatch({"op": "type_text", "text": "hi", "char_delay": 0}, ctrl, None)
    assert reply == {"ok": True} and blob == b""
    assert ctrl.calls == [("type_text", "hi", 0, False)]


def test_dispatch_press_named_key_and_mouse():
    ctrl = FakeController()
    dispatch({"op": "press_named_key", "name": "enter"}, ctrl, None)
    dispatch({"op": "click_absolute", "x": 1, "y": 2, "screen_w": 1920,
              "screen_h": 1080, "button": 2}, ctrl, None)
    assert ("press_named_key", "enter", 0) in ctrl.calls
    assert ("click_absolute", 1, 2, 1920, 1080, 2) in ctrl.calls


def test_dispatch_capture_encodes_png_that_decodes_back():
    import cv2
    screen = FakeScreen(frame=np.zeros((3, 4, 3), np.uint8))
    reply, blob = dispatch({"op": "capture"}, None, screen)
    assert reply["ok"] and reply["h"] == 3 and reply["w"] == 4
    frame = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_COLOR)
    assert frame.shape == (3, 4, 3)


def test_dispatch_capture_failure():
    reply, blob = dispatch({"op": "capture"}, None, FakeScreen(ok=False))
    assert reply == {"ok": False, "error": "capture_failed"} and blob == b""


def test_dispatch_unknown_op():
    reply, _ = dispatch({"op": "nope"}, FakeController(), None)
    assert reply["ok"] is False and "unknown_op" in reply["error"]


# --- handle_connection (agent loop) ------------------------------------
def test_handle_connection_rejects_bad_token():
    ctrl = FakeController()
    inbound = encode({"op": "hello", "token": "wrong"},
                     {"op": "type_text", "text": "x"})
    t = FakeTransport(inbound)
    handle_connection(t, token="right", controller=ctrl, screen=None)
    replies = decode_all(t.outbound)
    assert replies[0][0] == {"ok": False, "error": "auth"}
    assert ctrl.calls == []            # command after a bad hello never runs


def test_handle_connection_accepts_and_serves():
    ctrl = FakeController()
    inbound = encode({"op": "hello", "token": "right"},
                     {"op": "type_text", "text": "hi", "char_delay": 0},
                     {"op": "bye"})
    t = FakeTransport(inbound)
    handle_connection(t, token="right", controller=ctrl, screen=None)
    replies = [h for h, _ in decode_all(t.outbound)]
    assert replies == [{"ok": True}, {"ok": True}, {"ok": True}]
    assert ctrl.calls == [("type_text", "hi", 0, False)]


def test_handle_connection_bad_command_keeps_agent_alive():
    # key_press without 'keycode' raises inside dispatch -> error reply, no crash.
    ctrl = FakeController()
    inbound = encode({"op": "hello", "token": "right"},
                     {"op": "key_press"},
                     {"op": "bye"})
    t = FakeTransport(inbound)
    handle_connection(t, token="right", controller=ctrl, screen=None)
    replies = [h for h, _ in decode_all(t.outbound)]
    assert replies[0] == {"ok": True}        # handshake
    assert replies[1]["ok"] is False          # bad command reported, not fatal
    assert replies[2] == {"ok": True}         # bye still served


# --- client side -------------------------------------------------------
def test_remote_controller_handshake_and_command():
    # Agent replies: handshake ok, then ok for type_text.
    inbound = encode({"ok": True}, {"ok": True})
    t = FakeTransport(inbound)
    c = RemoteController(t, token="tok")
    c.type_text("hi", char_delay=0)
    sent = [h for h, _ in decode_all(t.outbound)]
    assert sent[0] == {"op": "hello", "token": "tok"}
    assert sent[1]["op"] == "type_text" and sent[1]["text"] == "hi"


def test_remote_controller_auth_failure_raises():
    t = FakeTransport(encode({"ok": False, "error": "auth"}))
    with pytest.raises(RuntimeError):
        RemoteController(t, token="bad")


def test_remote_controller_get_info_returns_payload():
    inbound = encode({"ok": True}, {"ok": True, "info": {"backend": "fake"}})
    c = RemoteController(FakeTransport(inbound), token="t")
    assert c.get_info() == {"backend": "fake"}


def test_remote_screen_source_reads_frame():
    import cv2
    frame = np.zeros((5, 6, 3), np.uint8)
    _, buf = cv2.imencode(".png", frame)
    inbound = encode({"ok": True},
                     ({"ok": True, "h": 5, "w": 6}, buf.tobytes()))
    src = RemoteScreenSource(FakeTransport(inbound), token="t")
    ok, got = src.read()
    assert ok and got.shape == (5, 6, 3)


def test_remote_screen_source_handles_error_reply():
    inbound = encode({"ok": True}, {"ok": False, "error": "capture_failed"})
    src = RemoteScreenSource(FakeTransport(inbound), token="t")
    ok, got = src.read()
    assert ok is False and got is None


# --- wiring -------------------------------------------------------------
def test_resolve_controller_remote_requires_settings():
    with pytest.raises(ValueError):
        controller_utils.resolve_controller(backend="remote", remote=None)


def test_remote_settings_reads_env(monkeypatch):
    monkeypatch.setenv(remote_backend.TOKEN_ENV, "abc")
    s = remote_backend.remote_settings({"remote_host": "10.0.0.5", "remote_port": 5555})
    assert s["host"] == "10.0.0.5" and s["port"] == 5555 and s["token"] == "abc"


def test_capture_utils_remote_backend_connects(monkeypatch):
    sentinel = object()
    captured = {}

    def fake_connect_screen(settings):
        captured["settings"] = settings
        return sentinel

    monkeypatch.setattr(remote_backend, "connect_screen", fake_connect_screen)
    monkeypatch.delenv(remote_backend.TOKEN_ENV, raising=False)
    result = capture_utils.open_configured_capture(
        {"capture_backend": "remote", "remote_host": "h", "remote_port": 9})
    assert result is sentinel
    assert captured["settings"]["host"] == "h" and captured["settings"]["port"] == 9


# --- TLS -----------------------------------------------------------------
import ssl


def test_remote_settings_surfaces_tls_options(monkeypatch):
    monkeypatch.delenv(remote_backend.TOKEN_ENV, raising=False)
    s = remote_backend.remote_settings(
        {"remote_host": "box", "remote_tls": True, "remote_insecure": True})
    assert s["tls"] is True and s["insecure"] is True
    assert s["server_hostname"] == "box"   # defaults to host


def test_client_ssl_context_insecure_skips_verification():
    ctx = remote_backend.client_ssl_context(insecure=True)
    assert ctx.check_hostname is False
    assert ctx.verify_mode == ssl.CERT_NONE


def test_client_ssl_context_secure_by_default_verifies():
    ctx = remote_backend.client_ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED


def test_serve_rejects_cert_without_key():
    with pytest.raises(ValueError):
        remote_backend.serve(certfile="only.pem", keyfile=None,
                             controller=FakeController(), screen=FakeScreen())


# --- hardening: refuse open bind without a token, bound handshake ---------
def test_serve_refuses_open_bind_without_token():
    with pytest.raises(ValueError):
        remote_backend.serve(host="0.0.0.0", token=None,
                             controller=FakeController(), screen=FakeScreen())


def test_serve_refuses_empty_host_without_token():
    # "" binds all interfaces too -> must also be refused without a token.
    with pytest.raises(ValueError):
        remote_backend.serve(host="", token=None,
                             controller=FakeController(), screen=FakeScreen())


class _TimeoutTransport:
    """recv_exact always times out, like a client that connects and goes mute."""

    def __init__(self):
        self.timeouts = []
        self.sent = []

    def settimeout(self, t):
        self.timeouts.append(t)

    def send_all(self, data):
        self.sent.append(data)

    def recv_exact(self, n):
        raise __import__("socket").timeout("timed out")

    def close(self):
        pass


def test_handshake_timeout_drops_silent_client():
    ctrl = FakeController()
    t = _TimeoutTransport()
    handle_connection(t, token="x", controller=ctrl, screen=None,
                      handshake_timeout=0.01)
    assert ctrl.calls == []                 # nothing processed
    assert t.timeouts and t.timeouts[0] == 0.01   # a handshake timeout was set
    assert t.sent == []                     # not even an auth reply (never spoke)


def test_handshake_timeout_cleared_after_auth():
    # After a good hello, the timeout is set back to None (long-lived session).
    inbound = encode({"op": "hello", "token": "right"}, {"op": "bye"})
    t = FakeTransport(inbound)
    seen = []
    t.settimeout = lambda v: seen.append(v)  # capture settimeout calls
    handle_connection(t, token="right", controller=FakeController(), screen=None)
    assert remote_backend.HANDSHAKE_TIMEOUT in seen and None in seen


# --- autostart (registry injected; the real Run key is never touched) ----
class FakeRegistry:
    def __init__(self):
        self.values = {}

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)


def test_autostart_command_is_quoted_and_carries_args():
    cmd = remote_backend.autostart_command(
        r"C:\Py\pythonw.exe", r"C:\gc\remote_backend.py", "127.0.0.1", 48329,
        extra=["--discovery"])
    assert cmd.startswith('"C:\\Py\\pythonw.exe" "C:\\gc\\remote_backend.py"')
    assert "--host 127.0.0.1" in cmd and "--port 48329" in cmd
    assert cmd.endswith("--discovery")


def test_install_and_uninstall_autostart_use_the_registry():
    reg = FakeRegistry()
    cmd = remote_backend.install_autostart(host="10.0.0.9", port=7000, registry=reg)
    assert remote_backend.AUTOSTART_NAME in reg.values
    assert reg.values[remote_backend.AUTOSTART_NAME] == cmd
    assert "--host 10.0.0.9" in cmd and "--port 7000" in cmd
    remote_backend.uninstall_autostart(registry=reg)
    assert remote_backend.AUTOSTART_NAME not in reg.values
