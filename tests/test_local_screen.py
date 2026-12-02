# -*- coding: utf-8 -*-
"""Tests for the software screen backend (local_screen.LocalScreenSource) and
the backend selection in capture_utils / controller_utils.

The GDI grab is never run: a fake ``grab`` returns a synthetic frame, so the
cap-like read()/release() surface is verified without a desktop.
"""
import numpy as np
import pytest

import capture_utils
import controller_utils
import local_screen
from local_screen import LocalScreenSource


def test_read_returns_ok_and_bgr_frame():
    frame = np.zeros((10, 20, 3), dtype=np.uint8)
    src = LocalScreenSource(grab=lambda: frame)
    ok, got = src.read()
    assert ok is True
    assert got.shape == (10, 20, 3)
    assert got.dtype == np.uint8


def test_read_failure_mimics_cv2():
    def boom():
        raise OSError("no display")

    src = LocalScreenSource(grab=boom)
    ok, got = src.read()
    assert ok is False
    assert got is None


def test_isopened_and_set_are_cv2_compatible():
    src = LocalScreenSource(grab=lambda: np.zeros((2, 2, 3), np.uint8))
    assert src.isOpened() is True
    assert src.set(3, 1920) is True  # cv2.CAP_PROP_FRAME_WIDTH-style call


def test_release_without_real_grabber_is_safe():
    src = LocalScreenSource(grab=lambda: np.zeros((2, 2, 3), np.uint8))
    src.release()  # no GDI grabber was created; must not raise


def test_capture_utils_local_backend_returns_screen_source(monkeypatch):
    # Avoid touching real GDI: swap the grabber for a fake.
    class FakeGrabber:
        def __init__(self, region=None):
            self.region = region

        def grab(self):
            return np.zeros((4, 4, 3), np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(local_screen, "_GdiGrabber", FakeGrabber)
    cap = capture_utils.open_configured_capture({"capture_backend": "local"})
    assert isinstance(cap, LocalScreenSource)
    ok, frame = cap.read()
    assert ok and frame.shape == (4, 4, 3)


def test_capture_utils_default_backend_is_untouched(monkeypatch):
    # The default (dshow) path must still go through cv2.VideoCapture.
    calls = {}

    class FakeCap:
        def isOpened(self):
            return False

        def release(self):
            calls["released"] = True

    monkeypatch.setattr(capture_utils.cv2, "VideoCapture",
                        lambda *a, **k: FakeCap())
    result = capture_utils.open_configured_capture(
        {"capture_index": 0, "requested_width": 1920, "requested_height": 1080,
         "capture_backend": "dshow"})
    assert result is None  # FakeCap not opened -> None, as before


def test_resolve_controller_local_backend():
    from local_control import LocalController
    c = controller_utils.resolve_controller(backend="local", dry_run=True)
    assert isinstance(c, LocalController)


def test_resolve_controller_unknown_backend_raises():
    with pytest.raises(ValueError):
        controller_utils.resolve_controller(backend="telepathy")
