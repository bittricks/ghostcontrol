"""Remote backend: command the target over the network.

An *agent* runs on the target machine (``serve``) and drives it with the local
software backend (LocalController + LocalScreenSource). A *client* on the
controller side -- ``RemoteController`` and ``RemoteScreenSource`` -- implements
the same controller/capture surfaces the daemon already uses, but each call is
sent over a socket to the agent and the reply read back. So the daemon and the
vision layer do not change; only the backend behind the two seams does.

Security: the agent requires a pre-shared token (``hello`` handshake, checked in
constant time). The token comes from the environment, never from config.json
(which is tracked in git). The channel itself is plain TCP: bind the agent to
127.0.0.1 and reach it through an SSH tunnel or a VPN for anything beyond the
local host -- the token gates access, it does not encrypt the stream.

Like the local backend, this one is NOT ghost: the agent is a visible process
and cannot act before login or on the lock screen.

Testability: ``dispatch`` maps one command to a controller/screen call and is
pure given fakes; ``handle_connection`` and the client run against any transport
with ``send_all``/``recv_exact``, so the whole protocol is exercised in-memory
with no real socket (see test_remote_backend.py).
"""
import logging
import os
import socket
import ssl
import sys
import threading

import cv2
import numpy as np

from remote_protocol import recv_message, send_message, token_matches

logger = logging.getLogger(__name__)

DEFAULT_PORT = 48329
HANDSHAKE_TIMEOUT = 10.0  # seconds a client has to send its hello, then we drop it
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
TOKEN_ENV = "GHOSTCONTROL_REMOTE_TOKEN"


# --- transports ---------------------------------------------------------
class SocketTransport:
    """send_all / recv_exact over a connected socket."""

    def __init__(self, sock):
        self._sock = sock

    def send_all(self, data):
        self._sock.sendall(data)

    def recv_exact(self, n):
        chunks = []
        got = 0
        while got < n:
            block = self._sock.recv(n - got)
            if not block:
                raise EOFError("connection closed by peer")
            chunks.append(block)
            got += len(block)
        return b"".join(chunks)

    def settimeout(self, timeout):
        self._sock.settimeout(timeout)

    def close(self):
        try:
            self._sock.close()
        except OSError:
            pass


def remote_settings(config):
    """Resolve connection settings from config (+ token from the environment)."""
    config = config or {}
    host = config.get("remote_host", "127.0.0.1")
    return {
        "host": host,
        "port": config.get("remote_port", DEFAULT_PORT),
        "token": os.environ.get(TOKEN_ENV) or None,
        "tls": bool(config.get("remote_tls", False)),
        "cafile": config.get("remote_cafile"),
        "insecure": bool(config.get("remote_insecure", False)),
        "server_hostname": config.get("remote_server_hostname") or host,
    }


# --- TLS ----------------------------------------------------------------
def client_ssl_context(cafile=None, insecure=False):
    """Client-side TLS context.

    - insecure=True: no verification (self-signed, no CA). Convenient on a
      trusted LAN/tunnel, but open to a man-in-the-middle -- use a CA instead
      when the path is not already trusted.
    - cafile given: verify the agent's certificate against that CA.
    - neither: verify against the system trust store."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    elif cafile:
        ctx.load_verify_locations(cafile)
    return ctx


def server_ssl_context(certfile, keyfile):
    """Server-side TLS context loading the agent's certificate and key."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile, keyfile)
    return ctx


def _connect(settings):
    sock = socket.create_connection((settings["host"], settings["port"]))
    if settings.get("tls"):
        ctx = client_ssl_context(cafile=settings.get("cafile"),
                                 insecure=settings.get("insecure", False))
        sock = ctx.wrap_socket(sock, server_hostname=settings.get("server_hostname"))
    return SocketTransport(sock)


def connect_controller(settings):
    return RemoteController(_connect(settings), token=settings.get("token"))


def connect_screen(settings):
    return RemoteScreenSource(_connect(settings), token=settings.get("token"))


# --- client side --------------------------------------------------------
class _RemoteEndpoint:
    """Shared handshake + request/reply for the client classes."""

    def __init__(self, transport, token=None, handshake=True):
        self._t = transport
        if handshake:
            send_message(self._t, {"op": "hello", "token": token})
            reply, _ = recv_message(self._t)
            if not reply.get("ok"):
                raise RuntimeError("remote handshake failed: %s" % reply.get("error"))

    def _call(self, header):
        send_message(self._t, header)
        reply, blob = recv_message(self._t)
        if not reply.get("ok"):
            raise RuntimeError("remote error: %s" % reply.get("error"))
        return reply, blob

    def close(self):
        try:
            send_message(self._t, {"op": "bye"})
            recv_message(self._t)
        except (OSError, EOFError, ValueError):
            pass
        self._t.close()


class RemoteController(_RemoteEndpoint):
    """CH9329-compatible controller surface, forwarded to the agent."""

    def type_text(self, text, char_delay=0.03, allow_unverified=False):
        self._call({"op": "type_text", "text": text, "char_delay": char_delay,
                    "allow_unverified": allow_unverified})

    def key_press(self, keycode, modifier=0, hold_seconds=0.0):
        self._call({"op": "key_press", "keycode": keycode, "modifier": modifier,
                    "hold_seconds": hold_seconds})

    def press_named_key(self, name, modifier=0):
        self._call({"op": "press_named_key", "name": name, "modifier": modifier})

    def release_all_keys(self):
        self._call({"op": "release_all_keys"})

    def move_absolute(self, x, y, screen_w, screen_h, buttons=0, wheel=0):
        self._call({"op": "move_absolute", "x": x, "y": y, "screen_w": screen_w,
                    "screen_h": screen_h, "buttons": buttons, "wheel": wheel})

    def move_relative(self, dx, dy, buttons=0, wheel=0):
        self._call({"op": "move_relative", "dx": dx, "dy": dy,
                    "buttons": buttons, "wheel": wheel})

    def click_absolute(self, x, y, screen_w, screen_h, button=0x01):
        self._call({"op": "click_absolute", "x": x, "y": y, "screen_w": screen_w,
                    "screen_h": screen_h, "button": button})

    def chip_reset(self):
        self._call({"op": "chip_reset"})
        return None

    def lock_state(self):
        reply, _ = self._call({"op": "lock_state"})
        return reply.get("info")

    def get_info(self):
        reply, _ = self._call({"op": "get_info"})
        return reply.get("info")

    def reconnect(self):
        pass


class RemoteScreenSource(_RemoteEndpoint):
    """Capture handle that fetches frames from the agent (cv2-like surface)."""

    def read(self):
        try:
            reply, blob = self._call({"op": "capture"})
        except (OSError, EOFError, ValueError, RuntimeError) as exc:
            logger.warning("remote capture failed: %s", exc)
            return False, None
        arr = np.frombuffer(blob, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            return False, None
        return True, frame

    def isOpened(self):  # noqa: N802 -- matches cv2.VideoCapture
        return True

    def set(self, *args, **kwargs):
        return True

    def release(self):
        self.close()


# --- agent side ---------------------------------------------------------
def dispatch(command, controller, screen):
    """Execute one command against a controller/screen. Returns (reply, blob)."""
    op = command.get("op")
    if op == "type_text":
        controller.type_text(command["text"],
                             char_delay=command.get("char_delay", 0.03),
                             allow_unverified=command.get("allow_unverified", False))
        return {"ok": True}, b""
    if op == "key_press":
        controller.key_press(command["keycode"],
                            modifier=command.get("modifier", 0),
                            hold_seconds=command.get("hold_seconds", 0.0))
        return {"ok": True}, b""
    if op == "press_named_key":
        controller.press_named_key(command["name"], modifier=command.get("modifier", 0))
        return {"ok": True}, b""
    if op == "release_all_keys":
        controller.release_all_keys()
        return {"ok": True}, b""
    if op == "move_absolute":
        controller.move_absolute(command["x"], command["y"], command["screen_w"],
                               command["screen_h"], buttons=command.get("buttons", 0),
                               wheel=command.get("wheel", 0))
        return {"ok": True}, b""
    if op == "move_relative":
        controller.move_relative(command["dx"], command["dy"],
                               buttons=command.get("buttons", 0),
                               wheel=command.get("wheel", 0))
        return {"ok": True}, b""
    if op == "click_absolute":
        controller.click_absolute(command["x"], command["y"], command["screen_w"],
                                command["screen_h"], button=command.get("button", 0x01))
        return {"ok": True}, b""
    if op == "chip_reset":
        controller.chip_reset()
        return {"ok": True}, b""
    if op == "lock_state":
        return {"ok": True, "info": controller.lock_state()}, b""
    if op == "get_info":
        return {"ok": True, "info": controller.get_info()}, b""
    if op == "capture":
        ok, frame = screen.read()
        if not ok:
            return {"ok": False, "error": "capture_failed"}, b""
        encoded, buf = cv2.imencode(".png", frame)
        if not encoded:
            return {"ok": False, "error": "encode_failed"}, b""
        h, w = frame.shape[:2]
        return {"ok": True, "h": h, "w": w}, buf.tobytes()
    return {"ok": False, "error": "unknown_op:%s" % op}, b""


def handle_connection(transport, token, controller, screen,
                      handshake_timeout=HANDSHAKE_TIMEOUT):
    """Authenticate one client then serve its commands until bye/EOF.

    The hello is read under a timeout so a client that connects and never
    speaks cannot pin a worker thread forever (slowloris). Once authenticated,
    the timeout is cleared so a legitimate, long-lived session is not dropped."""
    try:
        transport.settimeout(handshake_timeout)
    except (AttributeError, OSError):
        pass
    try:
        header, _ = recv_message(transport)
    except (EOFError, ValueError, OSError):  # OSError covers socket.timeout
        return
    if header.get("op") != "hello" or not token_matches(token, header.get("token")):
        send_message(transport, {"ok": False, "error": "auth"})
        logger.warning("remote client rejected (bad or missing token)")
        return
    try:
        transport.settimeout(None)
    except (AttributeError, OSError):
        pass
    send_message(transport, {"ok": True})
    while True:
        try:
            command, _ = recv_message(transport)
        except (EOFError, ValueError, OSError):
            return
        if command.get("op") == "bye":
            send_message(transport, {"ok": True})
            return
        try:
            reply, blob = dispatch(command, controller, screen)
        except Exception as exc:  # one bad command must not kill the agent
            logger.exception("remote command failed")
            reply, blob = {"ok": False, "error": repr(exc)}, b""
        send_message(transport, reply, blob)


def serve(host="127.0.0.1", port=DEFAULT_PORT, token=None,
          controller=None, screen=None, certfile=None, keyfile=None,
          discovery=False, discovery_port=None, name=None):
    """Run the agent: accept clients and drive this machine for each.

    One controller and one screen are shared across connections (the daemon
    opens two: one for input, one for capture). Each connection is handled on
    its own thread. With ``certfile``/``keyfile`` the TCP stream is wrapped in
    TLS. With ``discovery`` a UDP responder announces this agent on the LAN."""
    # Refuse to expose a tokenless agent beyond this host: the token is what
    # authenticates a client, and TLS alone does not. Loopback-only without a
    # token stays allowed (and warned) for a local tunnel.
    if host not in _LOOPBACK_HOSTS and not token:
        raise ValueError(
            "refusing to bind %r without a token: set %s first (a token gates "
            "access; TLS encrypts but does not authenticate the client)"
            % (host, TOKEN_ENV))
    if controller is None:
        from local_control import LocalController
        controller = LocalController()
    if screen is None:
        from local_screen import LocalScreenSource
        screen = LocalScreenSource()
    if not token:
        logger.warning("remote agent started WITHOUT a token (%s unset); "
                       "anyone who can reach %s:%s can drive this machine",
                       TOKEN_ENV, host, port)
    tls_ctx = server_ssl_context(certfile, keyfile) if certfile and keyfile else None
    if tls_ctx is None and (certfile or keyfile):
        raise ValueError("TLS needs both certfile and keyfile")
    if discovery:
        from remote_discovery import serve_discovery, DEFAULT_DISCOVERY_PORT
        threading.Thread(
            target=serve_discovery,
            kwargs={"tcp_port": port, "name": name, "tls": tls_ctx is not None,
                    "port": discovery_port or DEFAULT_DISCOVERY_PORT},
            daemon=True).start()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(5)
    logger.info("remote agent listening on %s:%s (tls=%s)", host, port, tls_ctx is not None)
    try:
        while True:
            conn, addr = srv.accept()
            logger.info("remote client connected: %s", addr)
            threading.Thread(
                target=_serve_one, args=(conn, token, controller, screen, tls_ctx),
                daemon=True).start()
    finally:
        srv.close()


def _serve_one(conn, token, controller, screen, tls_ctx=None):
    try:
        if tls_ctx is not None:
            conn = tls_ctx.wrap_socket(conn, server_side=True)
    except ssl.SSLError as exc:
        logger.warning("TLS handshake failed: %s", exc)
        conn.close()
        return
    transport = SocketTransport(conn)
    try:
        handle_connection(transport, token, controller, screen)
    finally:
        transport.close()


# --- Windows autostart (HKCU Run key; no admin needed) ------------------
AUTOSTART_NAME = "GhostControlAgent"
_RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _pythonw():
    """Prefer pythonw.exe (no console window) next to the current interpreter."""
    exe = sys.executable or "python"
    cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return cand if os.path.exists(cand) else exe


def autostart_command(python, script, host, port, extra=None):
    """The command string stored in the Run key. Pure, so it is unit-tested."""
    parts = ['"%s"' % python, '"%s"' % script, "--host", str(host),
             "--port", str(port)]
    if extra:
        parts.extend(extra)
    return " ".join(parts)


class _WinRunKey:
    """Thin HKCU\\...\\Run accessor (Windows-only)."""

    def set(self, name, value):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH, 0,
                                winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass


def install_autostart(host="127.0.0.1", port=DEFAULT_PORT, extra=None, registry=None):
    """Register the agent to start on login (per-user). Returns the command."""
    script = os.path.abspath(__file__)
    command = autostart_command(_pythonw(), script, host, port, extra=extra)
    (registry or _WinRunKey()).set(AUTOSTART_NAME, command)
    logger.info("autostart installed: %s", command)
    return command


def uninstall_autostart(registry=None):
    (registry or _WinRunKey()).delete(AUTOSTART_NAME)
    logger.info("autostart removed")


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(
        description="GhostControl remote agent: run on the target machine so a "
                    "remote daemon can drive it over the network.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="interface to bind (default 127.0.0.1; use an SSH "
                             "tunnel/VPN or TLS to reach it from another host).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--cert", default=None,
                        help="TLS certificate file (enables TLS with --key).")
    parser.add_argument("--key", default=None, help="TLS private-key file.")
    parser.add_argument("--discovery", action="store_true",
                        help="answer LAN discovery probes so the controller can "
                             "find this agent without a typed-in IP.")
    parser.add_argument("--name", default=None,
                        help="friendly name announced in discovery (default: hostname).")
    parser.add_argument("--install-autostart", action="store_true",
                        help="register the agent to start on login (per-user) and exit.")
    parser.add_argument("--uninstall-autostart", action="store_true",
                        help="remove the autostart entry and exit.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    if args.uninstall_autostart:
        uninstall_autostart()
        return
    if args.install_autostart:
        extra = []
        if args.discovery:
            extra.append("--discovery")
        if args.cert and args.key:
            extra += ["--cert", args.cert, "--key", args.key]
        install_autostart(host=args.host, port=args.port, extra=extra or None)
        return

    serve(host=args.host, port=args.port, token=os.environ.get(TOKEN_ENV) or None,
          certfile=args.cert, keyfile=args.key, discovery=args.discovery,
          name=args.name)


if __name__ == "__main__":
    main()
