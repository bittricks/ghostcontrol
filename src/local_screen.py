"""Software screen backend: grab the LOCAL machine's display instead of an
HDMI capture card.

This is the non-ghost counterpart to ``capture_utils.open_configured_capture``.
It returns a lightweight object with the two methods the rest of the code uses
on a capture handle -- ``read()`` -> ``(ok, frame)`` and ``release()`` -- where
``frame`` is an HxWx3 BGR ``uint8`` array, exactly what OpenCV hands back, so
OCR and template matching downstream are unchanged.

Each ``read()`` grabs a fresh frame, so the anti-lag discard loop in
``capture_frame.read_fresh_frame`` is harmless here (there is no device buffer
to flush). Capture covers the primary display at its real resolution, or a
``screen_region`` [left, top, width, height] from the config when set.

Testability: the actual pixels come from an injected ``grab`` callable, so a
test passes a fake that returns a synthetic frame and never touches a desktop.
The default grab uses Win32 GDI BitBlt and is created lazily on first use.
"""
import ctypes
import logging
import sys

import numpy as np

logger = logging.getLogger(__name__)

_WORD = ctypes.c_ushort
_DWORD = ctypes.c_ulong
_LONG = ctypes.c_long

_SM_CXSCREEN = 0
_SM_CYSCREEN = 1
_SRCCOPY = 0x00CC0020
_DIB_RGB_COLORS = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", _DWORD), ("biWidth", _LONG), ("biHeight", _LONG),
                ("biPlanes", _WORD), ("biBitCount", _WORD),
                ("biCompression", _DWORD), ("biSizeImage", _DWORD),
                ("biXPelsPerMeter", _LONG), ("biYPelsPerMeter", _LONG),
                ("biClrUsed", _DWORD), ("biClrImportant", _DWORD)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", _DWORD * 3)]


class _GdiGrabber:
    """Win32 GDI screen grab -> BGR ndarray. Windows-only; lazy GDI handles."""

    def __init__(self, region=None):
        if sys.platform != "win32":
            raise RuntimeError(
                "the local (software) screen backend needs Windows GDI; "
                "this platform is %r" % sys.platform)
        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        if region is None:
            w = self._user32.GetSystemMetrics(_SM_CXSCREEN)
            h = self._user32.GetSystemMetrics(_SM_CYSCREEN)
            region = (0, 0, w, h)
        self.left, self.top, self.width, self.height = region
        self._screen_dc = None
        self._mem_dc = None
        self._bitmap = None

    def _ensure(self):
        if self._screen_dc is not None:
            return
        self._screen_dc = self._user32.GetDC(0)
        self._mem_dc = self._gdi32.CreateCompatibleDC(self._screen_dc)
        self._bitmap = self._gdi32.CreateCompatibleBitmap(
            self._screen_dc, self.width, self.height)
        self._gdi32.SelectObject(self._mem_dc, self._bitmap)

    def grab(self):
        self._ensure()
        self._gdi32.BitBlt(self._mem_dc, 0, 0, self.width, self.height,
                           self._screen_dc, self.left, self.top, _SRCCOPY)
        header = _BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        header.biWidth = self.width
        header.biHeight = -self.height  # negative => top-down rows
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0  # BI_RGB
        info = _BITMAPINFO()
        info.bmiHeader = header
        buffer = ctypes.create_string_buffer(self.width * self.height * 4)
        scanned = self._gdi32.GetDIBits(
            self._mem_dc, self._bitmap, 0, self.height,
            buffer, ctypes.byref(info), _DIB_RGB_COLORS)
        if scanned == 0:
            raise OSError("GetDIBits returned no scan lines")
        bgra = np.frombuffer(buffer, dtype=np.uint8).reshape(
            (self.height, self.width, 4))
        return np.ascontiguousarray(bgra[:, :, :3])  # drop alpha -> BGR

    def release(self):
        if self._bitmap is not None:
            self._gdi32.DeleteObject(self._bitmap)
            self._bitmap = None
        if self._mem_dc is not None:
            self._gdi32.DeleteDC(self._mem_dc)
            self._mem_dc = None
        if self._screen_dc is not None:
            self._user32.ReleaseDC(0, self._screen_dc)
            self._screen_dc = None


class LocalScreenSource:
    """Capture handle over the OS display. Mimics the cv2 VideoCapture surface
    the code touches: ``read()``, ``release()``, ``isOpened()``, ``set()``."""

    def __init__(self, config=None, grab=None):
        region = None
        if config and config.get("screen_region"):
            region = tuple(config["screen_region"])
        self._grabber = None
        if grab is not None:
            self._grab = grab
        else:
            self._grabber = _GdiGrabber(region=region)
            self._grab = self._grabber.grab

    def read(self):
        try:
            frame = self._grab()
        except Exception as exc:  # match cv2: a failed read is (False, None)
            logger.warning("local screen grab failed: %s", exc)
            return False, None
        return True, frame

    def isOpened(self):  # noqa: N802 -- matches cv2.VideoCapture
        return True

    def set(self, *args, **kwargs):  # noqa: D401 -- cv2 no-op compatibility
        return True

    def release(self):
        if self._grabber is not None:
            self._grabber.release()
            self._grabber = None
