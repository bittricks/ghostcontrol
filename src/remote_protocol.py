"""Wire protocol for the remote backend: length-prefixed messages and a
pre-shared-token handshake. No sockets here -- this module is pure framing so
it can be unit-tested against an in-memory transport.

A *transport* is any object with ``send_all(bytes)`` and ``recv_exact(n) ->
bytes`` (raising ``EOFError`` when the peer closes). ``remote_backend`` provides
a socket-backed one; tests provide a buffer-backed one.

Message layout on the wire:

    [4 bytes big-endian header length] [JSON header, UTF-8]
    [4 bytes big-endian blob length]   [blob bytes]

The JSON header carries the command or reply; the optional blob carries binary
payload (a PNG screen frame), kept out of JSON so frames are not base64-bloated.
"""
import hmac
import json
import logging
import struct

logger = logging.getLogger(__name__)

# Sanity caps so a hostile or corrupt peer cannot trigger a huge allocation.
MAX_HEADER_BYTES = 1 << 20        # 1 MiB of JSON header is already absurd
MAX_BLOB_BYTES = 64 << 20         # 64 MiB: a 4K PNG frame fits with room to spare


def send_message(transport, header, blob=b""):
    """Frame and send one message. ``header`` is a JSON-serializable dict."""
    payload = json.dumps(header).encode("utf-8")
    transport.send_all(struct.pack(">I", len(payload)))
    transport.send_all(payload)
    transport.send_all(struct.pack(">I", len(blob)))
    if blob:
        transport.send_all(blob)


def recv_message(transport):
    """Read one message. Returns ``(header_dict, blob_bytes)``.

    Raises ``EOFError`` if the peer closed, ``ValueError`` on a malformed or
    oversized frame."""
    hlen = struct.unpack(">I", transport.recv_exact(4))[0]
    if hlen == 0 or hlen > MAX_HEADER_BYTES:
        raise ValueError("bad header length: %d" % hlen)
    header = json.loads(transport.recv_exact(hlen).decode("utf-8"))
    blen = struct.unpack(">I", transport.recv_exact(4))[0]
    if blen > MAX_BLOB_BYTES:
        raise ValueError("bad blob length: %d" % blen)
    blob = transport.recv_exact(blen) if blen else b""
    return header, blob


def token_matches(expected, got):
    """Constant-time token check.

    An empty/None ``expected`` means no token was configured: the agent then
    accepts any client (convenience for a loopback bind), which is why binding
    to a non-local interface without a token is discouraged in the docs. When a
    token is set, the comparison is constant-time to avoid leaking it by timing.
    """
    if not expected:
        return True
    return hmac.compare_digest(str(expected), str(got or ""))
