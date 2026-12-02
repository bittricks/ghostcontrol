# -*- coding: utf-8 -*-
"""Tests for LAN discovery (remote_discovery).

The codecs are pure and tested directly; one loopback test runs a responder
thread and discovers it over 127.0.0.1 (no broadcast permissions needed).
"""
import socket
import threading
import time

import pytest

import remote_discovery as rd


def test_probe_round_trip():
    assert rd.is_probe(rd.encode_probe())
    assert not rd.is_probe(b"something else")


def test_announcement_round_trip():
    data = rd.encode_announcement({"port": 48329, "name": "pc-01", "tls": True})
    ann = rd.decode_announcement(data)
    assert ann["service"] == rd.SERVICE
    assert ann["port"] == 48329 and ann["name"] == "pc-01" and ann["tls"] is True


def test_decode_rejects_foreign_payloads():
    assert rd.decode_announcement(b"not json") is None
    assert rd.decode_announcement(b'{"service":"something-else"}') is None
    assert rd.decode_announcement(b'[]') is None


def test_reply_for_only_answers_valid_probes():
    info = {"port": 1, "name": "x", "tls": False}
    assert rd.reply_for(rd.encode_probe(), info) is not None
    assert rd.reply_for(b"garbage", info) is None


def _free_udp_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_discover_finds_a_loopback_responder():
    port = _free_udp_port()
    stop = threading.Event()
    th = threading.Thread(
        target=rd.serve_discovery,
        kwargs={"tcp_port": 50000, "name": "unit-test-agent", "tls": True,
                "port": port, "bind": "127.0.0.1", "stop": stop.is_set},
        daemon=True)
    th.start()
    try:
        time.sleep(0.3)  # let the responder bind before we probe
        found = rd.discover(timeout=1.0, port=port, address="127.0.0.1")
    finally:
        stop.set()
        th.join(timeout=2.0)
    names = [a.get("name") for a in found]
    assert "unit-test-agent" in names
    me = next(a for a in found if a.get("name") == "unit-test-agent")
    assert me["port"] == 50000 and me["tls"] is True and me["host"] == "127.0.0.1"
