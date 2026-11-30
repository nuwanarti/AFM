"""Phase plots must describe recorded data and preserve missing physical channels."""
import io
import json

import h5py
import pytest

from afm.engine import ExperimentManager
from afm.hardware_microscope import HardwareMicroscope
from afm.interaction import interaction_state
from afm.models import ScanConfig
from afm.storage import RunStore
from test_contact_methods import physical_gateway, run_virtual


@pytest.mark.parametrize('mode',['force_volume','single_curve','force_distance','constant_force','constant_height'])
def test_each_method_retains_observed_phase_examples_and_exports_labels(tmp_path,mode):
    """Every method contains a real contact/lift sequence, not a fabricated display cycle."""
    manager=run_virtual(tmp_path,mode=mode,approach_step_nm=0.25)
    expected={'approaching','touching','retracting','adhesive','fully_retracted'}
    assert expected <= manager.interaction_examples.keys()
    examples=manager.snapshot()['interaction_examples']
    assert examples['touching']['contact'] and examples['touching']['force_nn']>0
    assert examples['adhesive']['contact'] and examples['adhesive']['force_nn']<0
    assert not examples['fully_retracted']['contact']
    assert examples['fully_retracted']['z_nm']<=manager.safe_z+0.125
    assert len(manager.snapshot()['interaction_history'])<=600
    assert expected <= manager.store.get_run(manager.run_id)['summary']['interaction_examples'].keys()
    payload,_,_=manager.store.export(manager.run_id,'hdf5')
    with h5py.File(io.BytesIO(payload),'r') as h5:
        labels=h5['curves/0/measured/interaction_state'].asstr()[:]
        assert 'touching' in labels


def test_detached_attraction_is_not_mislabeled_as_adhesive_contact():
    """Attraction before snap-in is distinct from tensile attachment on retraction."""
    reading={'force_nn':-.05,'contact':False,'z_nm':-2}
    assert interaction_state(reading,'approach',-320,.1)=='approaching'
    reading['contact']=True
    assert interaction_state(reading,'retract',-320,.1)=='adhesive'
    reading.update(contact=False,z_nm=-320)
    assert interaction_state(reading,'retract',-320,.1)=='fully_retracted'


def test_constant_height_force_guard_preserves_partial_curve(tmp_path):
    """A rising surface can exceed the force limit even though Z stays fixed."""
    manager=ExperimentManager(RunStore(tmp_path))
    manager.start(ScanConfig(mode='constant_height',surface='grating',nx=8,ny=4,width_um=.5,height_um=.1,
                             origin_x_um=.45,origin_y_um=.1,setpoint_nn=1,max_force_nn=2,
                             noise_nm=0,drift_nm_s=0,speed=1000))
    manager.worker.join(30)
    assert not manager.worker.is_alive()
    assert manager.state=='fault' and 'Force limit' in manager.message
    stored=manager.store.get_run(manager.run_id)
    assert stored['status']=='fault'
    assert any(not p['valid'] for p in stored['points'])


def test_physical_lfm_retains_raw_volts_without_inventing_force_calibration(tmp_path,physical_gateway):
    """An uncalibrated lateral sensor exports volts and null force, without synthetic truth."""
    gateway,_=physical_gateway
    gateway.profile=gateway.profile.model_copy(update={'acquisition':gateway.profile.acquisition.model_copy(update={'lateral_nn_per_v':None})})
    manager=ExperimentManager(RunStore(tmp_path),hardware_factory=lambda c:HardwareMicroscope(gateway,c))
    manager.start(ScanConfig(backend='hardware',mode='constant_force',lateral_force=True,bidirectional=True,
                             width_um=.1,height_um=.1,nx=4,ny=4,speed=1,thermal_mode='passive',dwell_ms=2))
    manager.worker.join(30)
    assert manager.state=='completed',manager.message
    assert manager.completed==32
    assert all(isinstance(p['lateral_v'],float) and p['lateral_force_nn'] is None for p in manager.points)
    reverse=[p for p in manager.points if p['scan_pass']=='retrace']
    assert any(abs(p['friction_v'])>.01 for p in reverse if p['friction_v'] is not None)
    assert all(p['friction_nn'] is None for p in reverse)
    payload,_,_=manager.store.export(manager.run_id,'hdf5')
    with h5py.File(io.BytesIO(payload),'r') as h5:
        values=h5['curves/0/measured/lateral_force_nn'][:]
        assert all(v!=v for v in values)
        assert json.loads(h5.attrs['metadata_json'])['backend']=='hardware'


def test_failed_store_creation_releases_controller_reservation(tmp_path,physical_gateway,monkeypatch):
    """A database failure before the worker starts must leave manual control available."""
    gateway,_=physical_gateway
    store=RunStore(tmp_path)
    def fail_create(_):
        """Represent an unavailable disk before the first acquired point exists."""
        raise OSError('test disk unavailable')
    monkeypatch.setattr(store,'create',fail_create)
    manager=ExperimentManager(store,hardware_factory=lambda c:HardwareMicroscope(gateway,c))
    with pytest.raises(OSError,match='disk unavailable'):
        manager.start(ScanConfig(backend='hardware',speed=1,thermal_mode='passive'))
    assert not gateway.status()['scan_active']
    assert manager.instrument.backend=='simulation'
