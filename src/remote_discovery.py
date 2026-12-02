"""LAN discovery for the remote backend.

An agent can answer discovery probes so the controller side does not need the
IP typed in by hand. The controller broadcasts a small UDP probe; every agent
on the subnet replies with an announcement (its TCP port, a friendly name, and
whether it speaks TLS). The token is NEVER part of discovery -- discovery only
tells you an agent exists and where; connecting still requires the token.

The wire codecs (``encode_probe`` / ``is_probe`` / ``encode_announcement`` /
``decode_announcement`` / ``reply_for``) are pure and unit-tested; the socket
helpers (``discover`` / ``serve_discovery``) build on them.
"""
import json
import logging
import socket
import time

logger = logging.getLogger(__name__)

SERVICE = "ghostcontrol-agent"
DEFAULT_DISCOVERY_PORT = 48330
PROBE = b"GHOSTCONTROL_DISCOVER?v1"


def encode_probe():
    return PROBE


def is_probe(data):
    return data == PROBE


def encode_announcement(info):
    """info: {port, name, tls}. Returns bytes carrying the service tag."""
    payload = {"service": SERVICE}
    payload.update(info)
    return json.dumps(payload).encode("utf-8")


def decode_announcement(data):
    """Return the announcement dict, or None if it is not one of ours."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(obj, dict) or obj.get("service") != SERVICE:
        return None
    return obj


def reply_for(probe_data, info):
    """Agent side: the bytes to answer a datagram with, or None to ignore it."""
    if not is_probe(probe_data):
        return None
    return encode_announcement(info)


def discover(timeout=1.0, port=DEFAULT_DISCOVERY_PORT, address="255.255.255.255"):
    """Broadcast a probe and collect agent announcements for ``timeout`` secs.

    Returns a list of dicts, each with the announcement fields plus ``host``
    (the responder's IP). Deduplicated by (host, port)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    found = {}
    try:
        sock.sendto(encode_probe(), (address, port))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                break
            ann = decode_announcement(data)
            if ann is not None:
                ann["host"] = addr[0]
                found[(addr[0], ann.get("port"))] = ann
    finally:
        sock.close()
    return list(found.values())


def serve_discovery(tcp_port, name=None, tls=False,
                    port=DEFAULT_DISCOVERY_PORT, bind="", stop=None):
    """Answer discovery probes until ``stop()`` returns true (or forever).

    ``stop`` is an optional callable (e.g. threading.Event().is_set) so the
    responder can be shut down cleanly in tests."""
    info = {"port": tcp_port, "name": name or socket.gethostname(), "tls": bool(tls)}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind, port))
    sock.settimeout(0.5)
    logger.info("discovery responder on udp/%s (announcing tcp/%s)", port, tcp_port)
    try:
        while stop is None or not stop():
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            reply = reply_for(data, info)
            if reply is not None:
                sock.sendto(reply, addr)
    finally:
        sock.close()
