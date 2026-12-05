"""Camera freshness and lease checks use local synthetic envelopes, never a desktop or camera."""
import base64
import time

import pytest
from fastapi.testclient import TestClient

from afm.camera import CameraPreview, atomic_json
from afm.api import create_app


def test_camera_disabled_by_default():
    """Ordinary simulator launches cannot acquire windows or read an arbitrary file path."""
    camera = CameraPreview()
    assert not camera.status()['configured']
    with pytest.raises(ValueError, match='not configured'):
        camera.start()


def test_only_fresh_valid_jpegs_are_served_and_viewer_lease_expires(tmp_path):
    """Reject absent, stale, future, malformed and error envelopes instead of replaying them as live."""
    camera = CameraPreview(tmp_path)
    for value in [{}, {'captured_at': time.time()-20}, {'captured_at': time.time()+20},
                  {'captured_at': time.time(), 'error': 'S-EYE minimized'},
                  {'captured_at': time.time(), 'jpeg_b64': 'bad base64'},
                  {'captured_at': time.time(), 'jpeg_b64': base64.b64encode(b'wrong image').decode()}]:
        atomic_json(tmp_path/'frame.json', value)
        with pytest.raises(ValueError):
            camera.frame()
    jpeg = b'\xff\xd8synthetic JPEG\xff\xd9'
    captured = time.time()
    atomic_json(tmp_path/'frame.json', {'captured_at': captured, 'jpeg_b64': base64.b64encode(jpeg).decode()})
    assert camera.frame() == (jpeg, captured)
    assert camera.status()['available']
    camera.stop()
    import json
    assert json.loads((tmp_path/'request.json').read_text())['expires_at'] == 0
    assert not list(tmp_path.glob('*.tmp'))


def test_cross_site_camera_embedding_is_rejected(tmp_path, monkeypatch):
    """A foreign page cannot embed the private camera endpoint to renew or display a feed."""
    monkeypatch.setenv('AFM_CAMERA_DIRECTORY', str(tmp_path/'preview'))
    with TestClient(create_app(tmp_path/'data')) as client:
        response = client.get('/api/camera/frame.jpg', headers={'Sec-Fetch-Site': 'cross-site'})
        assert response.status_code == 403
