import time

import pytest
from fastapi.testclient import TestClient

from afm.api import create_app


@pytest.fixture
def client(tmp_path):
    """Yield a FastAPI test client with an isolated temporary SQLite store. Enter/exit the
    app lifespan so worker cleanup runs after each test.
    """
    with TestClient(create_app(tmp_path)) as connection:
        yield connection


def test_api_exposes_only_simulation_and_validates_configuration(client):
    """Verify the default simulation-only API rejects unsupported scan modes, unsafe
    settings, invalid control states, missing runs and foreign-origin writes.
    """
    assert client.get('/api/health').json()['hardware_enabled'] is False
    assert client.post('/api/runs', json={'mode': 'hardware'}).status_code == 422
    assert client.post('/api/runs', json={'setpoint_nn': 12, 'max_force_nn': 12}).status_code == 422
    assert client.post('/api/control/pause').status_code == 409
    assert client.get('/api/runs/absent').status_code == 404
    assert client.post('/api/control/reset', headers={'Origin': 'https://untrusted.example'}).status_code == 403


def test_http_acquisition_export_and_label_workflow(client):
    """Exercise one complete HTTP single-curve acquisition, durable retrieval, annotation
    and both export formats. Also verify unknown export formats are rejected.
    """
    response = client.post('/api/runs', json={'mode':'single_curve', 'speed':1000})
    assert response.status_code == 201
    run_id = response.json()['id']
    deadline = time.monotonic() + 10
    while client.get('/api/live').json()['state'] not in {'completed', 'fault'}:
        assert time.monotonic() < deadline
        time.sleep(.01)
    run = client.get(f'/api/runs/{run_id}').json()
    assert run['status'] == 'completed'
    assert client.patch(f'/api/runs/{run_id}/curves/0', json={'label':'accepted','note':'Reference'}).status_code == 200
    assert client.get(f'/api/runs/{run_id}/curves/0').json()['note'] == 'Reference'
    assert client.get(f'/api/runs/{run_id}/export?format=hdf5').content.startswith(b'\x89HDF')
    assert client.get(f'/api/runs/{run_id}/export?format=csv').content.startswith(b'PK')
    assert client.get(f'/api/runs/{run_id}/export?format=unknown').status_code == 422
    assert len(client.get('/api/runs').json()) == 1


def test_live_socket_and_preview_are_labelled_simulation(client):
    """Verify WebSocket snapshots identify the simulated backend and analytical previews
    are explicitly labeled simulation truth.
    """
    with client.websocket_connect('/api/live/ws') as socket:
        assert socket.receive_json()['backend'] == 'simulation'
    preview = client.get('/api/preview?surface=grating').json()
    assert preview['source'] == 'simulation_truth_preview'
    assert len(preview['points']) == 32 * 32
