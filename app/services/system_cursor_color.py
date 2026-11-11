"""Read the Windows arrow's foreground; never installs or changes a system cursor."""
from __future__ import annotations

from collections import defaultdict, deque
import ctypes
from ctypes import wintypes
from functools import lru_cache
import logging
import sys


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD),
                ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HANDLE), ("hbmColor", wintypes.HANDLE)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
                ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD),
                ("bmBitsPixel", wintypes.WORD), ("bmBits", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 1)]


def foreground_from_pixels(width: int, height: int, pixels) -> str:
    """Favor the opaque interior over outlines, antialiasing and shadows."""
    if width <= 0 or height <= 0 or len(pixels) != width * height:
        raise ValueError("Invalid cursor pixel dimensions.")
    distance, pending = {}, deque()
    for index, color in enumerate(pixels):
        if color is None:
            continue
        x, y = index % width, index // width
        if (x == 0 or y == 0 or x == width - 1 or y == height - 1
                or any(pixels[n] is None for n in (index - 1, index + 1, index - width, index + width))):
            distance[index] = 1
            pending.append(index)
    while pending:
        index = pending.popleft()
        x, y = index % width, index // width
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            xx, yy = x + dx, y + dy
            neighbor = yy * width + xx
            if 0 <= xx < width and 0 <= yy < height and pixels[neighbor] is not None and neighbor not in distance:
                distance[neighbor] = distance[index] + 1
                pending.append(neighbor)
    clusters = defaultdict(lambda: [0, 0, 0, 0])
    for index, depth in distance.items():
        rgb = pixels[index]
        cluster = clusters[tuple(channel // 16 for channel in rgb)]
        weight = depth * depth
        cluster[0] += weight
        for channel in range(3):
            cluster[channel + 1] += rgb[channel] * weight
    if not clusters:
        raise ValueError("The system cursor has no visible pixels.")
    best = max(clusters.values(), key=lambda cluster: cluster[0])
    return "#" + "".join(f"{round(channel / best[0]):02x}" for channel in best[1:])


def _read_windows_pixels():
    user = ctypes.WinDLL("user32", use_last_error=True)
    gdi = ctypes.WinDLL("gdi32", use_last_error=True)
    user.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user.LoadCursorW.restype = wintypes.HANDLE
    user.GetIconInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ICONINFO)]
    user.GetIconInfo.restype = wintypes.BOOL
    user.GetDC.argtypes = [wintypes.HWND]
    user.GetDC.restype = wintypes.HDC
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user.ReleaseDC.restype = ctypes.c_int
    gdi.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
    gdi.GetObjectW.restype = ctypes.c_int
    gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HANDLE, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT]
    gdi.GetDIBits.restype = ctypes.c_int
    gdi.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi.DeleteObject.restype = wintypes.BOOL
    cursor = user.LoadCursorW(None, ctypes.c_void_p(32512))  # Shared IDC_ARROW; do not destroy it.
    info, dc = ICONINFO(), None
    try:
        if not cursor or not user.GetIconInfo(cursor, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        dc = user.GetDC(None)
        if not dc:
            raise ctypes.WinError(ctypes.get_last_error())

        def read_bitmap(handle):
            bitmap = BITMAP()
            if not gdi.GetObjectW(handle, ctypes.sizeof(bitmap), ctypes.byref(bitmap)):
                raise ctypes.WinError(ctypes.get_last_error())
            width, height = bitmap.bmWidth, abs(bitmap.bmHeight)
            if not (0 < width <= 2048 and 0 < height <= 2048):
                raise ValueError("Invalid system cursor bitmap size.")
            header = BITMAPINFO()
            header.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            header.bmiHeader.biWidth, header.bmiHeader.biHeight = width, -height
            header.bmiHeader.biPlanes, header.bmiHeader.biBitCount = 1, 32
            buffer = (ctypes.c_ubyte * (width * height * 4))()
            if gdi.GetDIBits(dc, handle, 0, height, buffer, ctypes.byref(header), 0) != height:
                raise ctypes.WinError(ctypes.get_last_error())
            return width, height, bytes(buffer)

        mask_width, mask_height, mask = read_bitmap(info.hbmMask)
        if info.hbmColor:
            width, height, color = read_bitmap(info.hbmColor)
            if mask_width != width or mask_height != height:
                raise ValueError("System cursor color and mask dimensions differ.")
            has_alpha = any(color[index] for index in range(3, len(color), 4))
            pixels = []
            for index in range(width * height):
                offset = index * 4
                blue, green, red, alpha = color[offset:offset + 4]
                if has_alpha:
                    pixels.append((red, green, blue) if alpha >= 128 else None)
                elif mask[offset] < 128:
                    pixels.append((red, green, blue))
                else:
                    # XOR colors have no fixed foreground: approximate on white.
                    pixels.append((255 - red, 255 - green, 255 - blue) if red or green or blue else None)
        else:
            width, height = mask_width, mask_height // 2
            pixels = []
            for index in range(width * height):
                and_bit = mask[index * 4] >= 128
                xor_bit = mask[(index + width * height) * 4] >= 128
                if and_bit and not xor_bit:
                    pixels.append(None)
                else:
                    # Inverted pixels are approximated as black on a white PDF.
                    pixels.append((255, 255, 255) if not and_bit and xor_bit else (0, 0, 0))
        return width, height, pixels
    finally:
        for handle in (info.hbmColor, info.hbmMask):
            if handle:
                gdi.DeleteObject(handle)
        if dc:
            user.ReleaseDC(None, dc)


@lru_cache(maxsize=1)
def system_cursor_foreground() -> str:
    if sys.platform != "win32":
        return "#444444"
    try:
        return foreground_from_pixels(*_read_windows_pixels())
    except Exception as exc:
        logging.getLogger(__name__).warning("Could not read system cursor color; retaining the previous gray: %s", exc)
        return "#444444"
