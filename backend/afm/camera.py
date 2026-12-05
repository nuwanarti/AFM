"""Private camera-preview bridge. Capture occurs in a separate explicitly configured helper."""
import base64
import json
import os
from pathlib import Path
import time
import uuid


def atomic_json(path, value):
    """Publish one complete bridge message by replacing a temporary file in the same private directory."""
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(value), encoding='utf-8')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class CameraPreview:
    """Serve only fresh frames produced by an explicitly configured local capture helper."""

    def __init__(self, directory=None):
        """Store the private bridge directory; a default simulator launch has no capture source."""
        self.directory = Path(directory).resolve() if directory else None

    def _frame(self):
        """Read an atomic frame envelope; absence, partial data and malformed JSON remain unavailable."""
        if self.directory is None:
            return {}
        try:
            return json.loads((self.directory / 'frame.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def status(self):
        """Report freshness without renewing capture or returning image data."""
        frame = self._frame()
        captured = frame.get('captured_at')
        valid_time = isinstance(captured, (int, float)) and 0 <= time.time() - captured <= 3
        return {'configured': self.directory is not None, 'source': frame.get('source', 'H1600 Cam'),
                'available': bool(valid_time and frame.get('jpeg_b64') and not frame.get('error')),
                'captured_at': captured, 'error': frame.get('error'), 'width': frame.get('width'), 'height': frame.get('height')}

    def start(self):
        """Request a 15-second renewable preview lease; no motion or optical settings are changed."""
        if self.directory is None:
            raise ValueError('The lab camera preview is not configured.')
        self.directory.mkdir(parents=True, exist_ok=True)
        atomic_json(self.directory / 'request.json', {'expires_at': time.time() + 15})
        return self.status()

    def stop(self):
        """Expire the preview lease so the helper releases the USB camera."""
        if self.directory is not None and self.directory.is_dir():
            atomic_json(self.directory / 'request.json', {'expires_at': 0})
        return self.status()

    def frame(self):
        """Renew an active viewer and return one recent JPEG plus its original capture time."""
        self.start()
        frame = self._frame()
        captured = frame.get('captured_at', 0)
        if not isinstance(captured, (int, float)) or not 0 <= time.time() - captured <= 3 or frame.get('error'):
            raise ValueError(frame.get('error') or 'Waiting for a fresh lab camera frame.')
        try:
            image = base64.b64decode(frame['jpeg_b64'], validate=True)
        except (KeyError, ValueError) as error:
            raise ValueError('The camera preview frame is invalid.') from error
        if not image.startswith(b'\xff\xd8') or not image.endswith(b'\xff\xd9'):
            raise ValueError('The camera preview is not a valid JPEG.')
        return image, captured


def configured_camera():
    """Resolve only the server's private configuration; browser requests cannot choose files or windows."""
    return CameraPreview(os.environ.get('AFM_CAMERA_DIRECTORY'))
