"""Check explicit private-proxy access without relaxing the default local boundary."""
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect
from afm.api import create_app
from afm.manual_api import create_app as manual_app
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


def test_private_manual_origin_requires_configured_https_port(tmp_path):
    """Admit the manual proxy's exact HTTPS port without trusting other origins or the automated API."""
    address='https://lab.test-tailnet.ts.net:8443'
    with TestClient(manual_app(tmp_path/'manual',external_origin=address),base_url=address) as client:
        assert client.get('/api/manual/health').json()['hardware_enabled'] is False
        assert client.post('/api/manual/recording/start',headers={'Origin':address}).status_code==200
        for origin in ['https://lab.test-tailnet.ts.net','https://other.example:8443']:
            assert client.post('/api/manual/recording/pause',headers={'Origin':origin}).status_code==403
        assert client.get('/api/manual/state',headers={'Host':'other.example:8443'}).status_code==400
        assert client.get('/api/live').status_code==404
        assert client.post('/api/manual/recording/pause',headers={'Origin':address}).status_code==200
    with TestClient(manual_app(tmp_path/'local')) as client:
        assert client.get('/api/manual/health',headers={'Host':'lab.test-tailnet.ts.net:8443'}).status_code==400
