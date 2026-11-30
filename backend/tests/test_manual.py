"""Deterministic checks of manual motion, complete point capture and service isolation."""
import csv
import io
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from afm.manual import ManualController,ManualSettings,ManualMove,plot_samples
from afm.manual_store import ManualStore
from afm.manual_api import create_app
from afm.api import create_app as automated_app
from afm.instruments import InstrumentFault


@pytest.fixture
def manual(tmp_path):
    """Provide a deterministic manual controller without a background timing thread."""
    control=ManualController(ManualStore(tmp_path/'manual'))
    yield control
    control.close()


def finish_move(control,motor,axis,delta):
    """Issue an operator command and advance only that bounded trajectory to completion."""
    control.move(ManualMove(motor=motor,axis=axis,delta_nm=delta))
    for _ in range(10000):
        control.tick()
        if not control.motion:return
    raise AssertionError('Manual move did not finish.')


def acquire_point(control):
    """Reproduce a human three-stage approach, hold and withdrawal without a scan engine."""
    control.recording(True);control.begin_point()
    finish_move(control,'coarse','z',200)
    finish_move(control,'intermediate','z',100)
    finish_move(control,'fine','z',40)
    for _ in range(8):control.tick()
    finish_move(control,'fine','z',-400)
    return control.finish_point('Reference point')


def test_no_motion_or_sampling_from_snapshot(manual):
    """Read-only UI polls do not advance time, position or recording state."""
    first=manual.snapshot()
    for _ in range(10):assert manual.snapshot()==first
    assert first['running'] is False
    with pytest.raises(ValueError):manual.move(ManualMove(motor='fine',axis='z',delta_nm=5))


def test_three_stages_contribute_to_total_z_and_complete_manual_cycle(manual):
    """All three requested motors affect contact physics and a complete durable point."""
    final=acquire_point(manual)
    assert final['fault'] is None and len(final['points'])==1
    point=manual.store.point(manual.session,1)
    trace=point['trace']
    assert {'coarse','intermediate','fine'}<={r['motor'] for r in trace}
    for r in trace:assert r['total_z_nm']==pytest.approx(r['coarse_z_nm']+r['intermediate_z_nm']+r['z_nm'])
    assert any(r['contact'] and r['force_nn']<0 and r['phase']=='retract' for r in trace)
    assert any(a['contact'] and not b['contact'] for a,b in zip(trace,trace[1:]))
    assert abs(point['result']['height_nm'])<2
    assert point['result']['label']=='Reference point'
    exported=list(csv.DictReader(io.StringIO(manual.export(manual.session).decode('utf-8-sig'))))
    assert len(exported)==manual.seq
    assert {'coarse_z_nm','intermediate_z_nm','fine_z_nm','total_z_nm','force_nn','probe_temperature_c','point_idx','point_label','point_height_estimate_nm'}<=set(exported[0])
    assert any(r['point_label']=='Reference point' for r in exported)
    assert manual.store.sessions()[0]['settings']['simulation_config']['spring_constant_n_m']==.2


def test_xy_changes_only_with_clearance_and_outside_point_capture(manual):
    """Lateral movement cannot drag contact or mix two positions into one saved point."""
    manual.recording(True)
    finish_move(manual,'fine','x',50)
    finish_move(manual,'intermediate','y',100)
    assert manual.reading['x_um']==pytest.approx(.05)
    assert manual.reading['y_um']==pytest.approx(.1)
    manual.begin_point()
    with pytest.raises(ValueError):manual.move(ManualMove(motor='coarse',axis='x',delta_nm=100))
    manual.cancel_point()
    finish_move(manual,'coarse','z',200)
    with pytest.raises(InstrumentFault):manual.move(ManualMove(motor='fine',axis='x',delta_nm=50))


def test_stop_cancels_pending_move_and_holds_position(manual):
    """Stop cancels an unfinished move without resetting stages or stopping the recording."""
    manual.recording(True);manual.move(ManualMove(motor='coarse',axis='z',delta_nm=200))
    manual.tick();manual.tick();manual.stop_motion()
    position=manual.snapshot()['positions_nm']
    for _ in range(10):manual.tick()
    assert manual.snapshot()['positions_nm']==position
    assert manual.running and manual.motion is None


def test_force_fault_preserves_data_and_blocks_false_point_save(manual):
    """A force breach records its cause, applies virtual clearance and cannot become a valid point."""
    manual.recording(True);manual.begin_point()
    finish_move(manual,'fine','z',500)
    assert manual.fault and not manual.running
    assert any(abs(r['force_nn'])>manual.settings.max_force_nn for r in manual.history)
    assert not manual.reading['contact'] and manual.reading['total_z_nm']==pytest.approx(-850)
    with pytest.raises(ValueError):manual.finish_point('Invalid')
    with pytest.raises(ValueError):manual.recording(True)
    assert len(manual.store.trace(manual.session))==manual.seq


def test_incomplete_cycles_rejected_and_cancel_retains_raw_samples(manual):
    """Saving requires measured attachment, compression and release; cancel does not erase raw data."""
    manual.recording(True);manual.begin_point();manual.tick()
    with pytest.raises(ValueError):manual.finish_point('Empty')
    manual.cancel_point()
    assert manual.store.trace(manual.session)
    assert manual.snapshot()['points']==[]


def test_paused_reading_and_new_session_preserve_prior_recordings(manual):
    """Pause freezes simulation and a fresh session keeps previous manual points retrievable."""
    acquire_point(manual);old=manual.session
    manual.recording(False);time=manual.reading['time_s'];manual.tick()
    assert manual.reading['time_s']==time
    manual.new_session(ManualSettings(name='Second practice',thermal_mode='passive'))
    assert manual.session!=old and manual.store.point(old,1)['result']['label']=='Reference point'
    assert len(manual.store.sessions())==2


def test_motion_validation_and_rejected_commands_are_atomic(manual):
    """Invalid native conversions, excessive travel and concurrent commands cannot mutate positions."""
    manual.recording(True)
    for payload in [dict(motor='unknown',axis='z',delta_nm=1),dict(motor='fine',axis='z',delta_nm=float('nan'))]:
        with pytest.raises(ValidationError):ManualMove(**payload)
    before=manual.snapshot()['positions_nm']
    for delta in (0,501):
        with pytest.raises(ValueError):manual.move(ManualMove(motor='fine',axis='z',delta_nm=delta))
    assert manual.snapshot()['positions_nm']==before
    manual.move(ManualMove(motor='fine',axis='z',delta_nm=5))
    with pytest.raises(ValueError):manual.move(ManualMove(motor='fine',axis='z',delta_nm=-5))


def test_display_reduction_keeps_transitions_and_original_samples():
    """Chart reduction keeps both sides of contact events and channel extrema without touching raw data."""
    trace=[dict(seq=i,time_s=i*.01,total_z_nm=i,force_nn=7 if i==777 else 0,probe_temperature_c=23.,contact=500<=i<900,phase='approach' if i<800 else 'retract') for i in range(2000)]
    reduced=plot_samples(trace,200)
    seqs={r['seq'] for r in reduced}
    assert {0,499,500,777,799,800,899,900,1999}<=seqs
    assert len(reduced)<len(trace)
    reduced[0]['force_nn']=100
    assert trace[0]['force_nn']==0


def test_manual_http_and_existing_app_are_independent(tmp_path):
    """Manual routes stay isolated from existing run data, hardware and frontend entry points."""
    old=automated_app(tmp_path/'automated')
    before=old.state.manager.snapshot()
    with TestClient(create_app(tmp_path/'manual')) as client:
        assert client.get('/api/manual/health').json()['hardware_enabled'] is False
        assert client.get('/api/manual/state').json()['motors'].keys()=={'coarse','intermediate','fine'}
        assert client.post('/api/manual/move',json={'motor':'fine','axis':'z','delta_nm':1}).status_code==409
        assert client.post('/api/manual/recording/start',headers={'Origin':'https://foreign.example'}).status_code==403
        assert client.post('/api/manual/move',json={'motor':'fine','axis':'z','delta_nm':3000}).status_code==422
        assert client.post('/api/manual/recording/start').status_code==200
        assert client.post('/api/manual/point/begin').status_code==200
        assert client.post('/api/manual/point/save',json={}).status_code==409
        assert client.post('/api/manual/point/cancel').status_code==200
        current=client.get('/api/manual/state').json()['session_id']
        assert client.get(f'/api/manual/sessions/{current}/export.csv').status_code==200
        assert client.get('/api/manual/sessions/absent/points/1').status_code==404
        assert client.get('/api/live').status_code==404
    assert old.state.manager.snapshot()==before
    old.state.manager.shutdown()
