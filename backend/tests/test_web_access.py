"""Check explicit private-proxy access without relaxing the default local boundary."""
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect
from afm.api import create_app
from afm.web_access import external_origin


def test_private_https_http_and_websocket_access(tmp_path):
    """Allow the configured origin while rejecting other hosts/origins and preserving defaults."""
    address = 'https://lab.test-tailnet.ts.net'
    with TestClient(create_app(tmp_path, external_origin=address), base_url=address) as client:
        assert client.get('/api/health').json()['hardware_enabled'] is False
        assert client.post('/api/control/reset', headers={'Origin':address}).status_code == 200
        assert client.post('/api/control/reset', headers={'Origin':'https://other.example'}).status_code == 403
        assert client.get('/api/health', headers={'Host':'other.example'}).status_code == 400
        with client.websocket_connect('/api/live/ws', headers={'Origin':address}) as socket:
            assert socket.receive_json()['backend'] == 'simulation'
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect('/api/live/ws', headers={'Origin':'https://other.example'}):
                pass
    with TestClient(create_app(tmp_path / 'local')) as client:
        assert client.get('/api/health', headers={'Host':'lab.test-tailnet.ts.net'}).status_code == 400


@pytest.mark.parametrize('value', ['http://lab.example', 'https://*.example', 'https://user@lab.example',
    'https://lab.example/path', 'https://lab.example/?token=x', 'https://lab.example/#fragment',
    ' https://lab.example', 'https://lab.example:99999'])
def test_invalid_external_origins(value):
    """Reject origins that would broaden trust or hide credentials, paths or malformed ports."""
    with pytest.raises(ValueError):
        external_origin(value)


def test_https_origin_is_canonical():
    """Normalize the default HTTPS port and trailing slash to the browser's Origin header."""
    assert external_origin('https://LAB.example:443/') == ('https://lab.example','lab.example')
    assert external_origin(None) == (None,None)
