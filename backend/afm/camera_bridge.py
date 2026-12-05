"""Lease-controlled H1600 USB preview, with optional S-EYE-window capture in an interactive session."""
import argparse
import base64
import ctypes
from ctypes import wintypes
import io
import json
from pathlib import Path
import time

from afm.camera import atomic_json


def seye_window():
    """Find one visible, restored S-EYE.exe window; never fall back to capturing the desktop."""
    user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        """Accept only the named application's own top-level window and verify its executable identity."""
        if not user.IsWindowVisible(hwnd):
            return True
        title = ctypes.create_unicode_buffer(512)
        user.GetWindowTextW(hwnd, title, 512)
        if title.value.strip().upper() != 'S-EYE':
            return True
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process = kernel.OpenProcess(0x1000, False, pid.value)
        if process:
            try:
                name, length = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
                if kernel.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(length)) and Path(name.value).name.casefold() == 's-eye.exe':
                    found.append(hwnd)
            finally:
                kernel.CloseHandle(process)
        return True

    user.EnumWindows(visit, 0)
    if len(found) != 1:
        raise RuntimeError('Open one S-EYE camera window in the lab desktop session.')
    if user.IsIconic(found[0]):
        raise RuntimeError('Restore the minimized S-EYE window to resume the camera preview.')
    return found[0]


def capture_frame():
    """Capture S-EYE only, resize for the private GUI and encode a timestamped JPEG envelope."""
    from PIL import ImageGrab
    image = ImageGrab.grab(window=seye_window()).convert('RGB')
    image.thumbnail((1280, 960))
    encoded = io.BytesIO()
    image.save(encoded, format='JPEG', quality=78)
    return {'captured_at': time.time(), 'width': image.width, 'height': image.height, 'source': 'S-EYE window',
            'jpeg_b64': base64.b64encode(encoded.getvalue()).decode('ascii'), 'error': None}


def open_usb_camera(name):
    """Match one DirectShow video device by its exact friendly name rather than assuming USB index order."""
    import cv2
    from pygrabber.dshow_graph import FilterGraph
    devices = FilterGraph().get_input_devices()
    matches = [index for index, value in enumerate(devices) if value == name]
    if len(matches) != 1:
        raise RuntimeError(f'Expected one video device named {name}; found {len(matches)}.')
    camera = cv2.VideoCapture(matches[0], cv2.CAP_DSHOW)
    if not camera.isOpened():
        camera.release()
        raise RuntimeError(f'{name} is unavailable. Close S-EYE or another camera viewer, then retry.')
    return camera


def usb_frame(camera, name):
    """Read the existing camera mode, resize only the preview and encode a fresh JPEG without changing exposure."""
    import cv2
    ok, image = camera.read()
    if not ok or image is None:
        raise RuntimeError('No camera frame received; check the camera connection and other camera applications.')
    height, width = image.shape[:2]
    if width > 1280 or height > 960:
        ratio = min(1280 / width, 960 / height)
        image = cv2.resize(image, (round(width * ratio), round(height * ratio)))
    encoded, jpeg = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 78])
    if not encoded:
        raise RuntimeError('Camera JPEG encoding failed.')
    return {'captured_at': time.time(), 'width': image.shape[1], 'height': image.shape[0],
            'jpeg_b64': base64.b64encode(jpeg.tobytes()).decode('ascii'), 'error': None,
            'source': f'{name} Â· DirectShow'}


def main():
    """Capture at up to five frames per second only while a GUI viewer renews its short lease."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True, type=Path)
    parser.add_argument('--source', choices=['usb', 'seye'], default='usb')
    parser.add_argument('--camera-name', default='H1600 Cam')
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    camera, retry_at = None, 0
    try:
        while True:
          try:
              request = json.loads((args.directory / 'request.json').read_text(encoding='utf-8'))
              active = request.get('expires_at', 0) > time.time()
          except (OSError, ValueError):
              active = False
          if not active and camera is not None:
              camera.release()
              camera = None
          if active and time.monotonic() >= retry_at:
              try:
                  if args.source == 'usb':
                      if camera is None:
                          camera = open_usb_camera(args.camera_name)
                      frame = usb_frame(camera, args.camera_name)
                  else:
                      frame = capture_frame()
              except Exception as error:
                  if camera is not None:
                      camera.release()
                      camera = None
                  retry_at = time.monotonic() + 2
                  frame = {'captured_at': time.time(), 'error': str(error), 'source': args.camera_name}
              try:
                  atomic_json(args.directory / 'frame.json', frame)
              except OSError:
                  pass  # A reader may briefly hold the file; the next capture replaces it.
          time.sleep(.2 if active else .5)
    finally:
        if camera is not None:
            camera.release()


if __name__ == '__main__':
    main()
