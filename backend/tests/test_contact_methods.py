"""Behavior tests for the webpage's four contact methods, without physical hardware."""
import io
import json
import threading

import h5py
import pytest
from fastapi.testclient import TestClient

from afm.api import create_app
from afm.engine import ExperimentManager
from afm.hardware_config import HardwareProfile
from afm.hardware_microscope import HardwareMicroscope
from afm.instruments import InstrumentFault
from afm.models import ScanConfig
from afm.physics import contact_response
from afm.storage import RunStore
from afm.thorlabs import ThorlabsCommunication
from test_thorlabs import FakeThorlabs


def run_virtual(tmp_path, **settings):
    """Run a deterministic short scan and fail with its worker message if it faults."""
    manager = ExperimentManager(RunStore(tmp_path))
    config = {'nx':4,'ny':4,'surface':'plane','width_um':0.2,'height_um':0.2,
              'noise_nm':0,'drift_nm_s':0,'speed':1000,**settings}
    manager.start(ScanConfig(**config))
    manager.worker.join(30)
    assert not manager.worker.is_alive()
    assert manager.state == 'completed', manager.message
    return manager


def test_constant_height_locks_one_measurement_plane_and_reports_force_variation(tmp_path):
    """Normal force varies over topography while every pixel retains one commanded Z."""
    manager=run_virtual(tmp_path,mode='constant_height',width_um=1,height_um=0.2)
    assert len({p['measurement_z_nm'] for p in manager.points}) == 1
    forces=[p['force_nn'] for p in manager.points]
    assert max(forces)-min(forces)>0.5
    assert all(p['height_nm'] is not None for p in manager.points)


def test_constant_height_does_not_fabricate_topography_after_loss_of_contact(tmp_path):
    """A descending surface can leave a fixed-Z tip detached; preserve its raw signal."""
    manager=run_virtual(tmp_path,mode='constant_height',surface='grating',origin_x_um=0.1,
                        origin_y_um=0.1,width_um=0.5,height_um=0.1,nx=8)
    lost=[p for p in manager.points if not p['contact']]
    assert lost
    assert all(p['height_nm'] is None and p['status']=='contact_lost' and p['valid'] for p in lost)


def test_constant_force_regulates_and_tracks_calibrated_z(tmp_path):
    """The force method varies Z and keeps force near its target on a tilted plane."""
    manager=run_virtual(tmp_path,mode='constant_force',width_um=1,height_um=0.2)
    assert max(abs(p['force_error_nn']) for p in manager.points)<0.13
    assert max(p['z_nm'] for p in manager.points)-min(p['z_nm'] for p in manager.points)>3
    assert max(abs(p['height_nm']-p['truth_height_nm']) for p in manager.points)<1


@pytest.mark.parametrize('mode',['constant_force','constant_height'])
def test_lfm_records_direction_material_contrast_and_unique_retrace_curves(tmp_path,mode):
    """Friction reverses with scan direction and material contrast survives pairing."""
    manager=run_virtual(tmp_path,mode=mode,lateral_force=True,bidirectional=True,
                        origin_x_um=0.8,width_um=0.4,lateral_crosstalk=0)
    assert manager.completed==32
    assert len({p['idx'] for p in manager.points})==32
    forward=[p for p in manager.points if p['scan_pass']=='forward']
    reverse=[p for p in manager.points if p['scan_pass']=='retrace']
    assert all(p['lateral_force_nn']<0 for p in forward if 0<p['col']<3)
    assert all(p['lateral_force_nn']>0 for p in reverse if 0<p['col']<3)
    assert all(p['friction_nn']>0 for p in reverse if p['friction_valid'])
    assert all(p['friction_nn'] is None for p in reverse if not p['friction_valid'])
    low=[p['friction_nn'] for p in reverse if p['x_um']<1 and p['friction_valid']]
    high=[p['friction_nn'] for p in reverse if p['x_um']>=1 and p['friction_valid']]
    assert min(high)>max(low)*1.7
    run=manager.store.get_run(manager.run_id)
    assert len(run['points'])==32


def test_force_distance_has_attraction_snap_in_pull_off_and_position_axes(tmp_path):
    """An open position ramp captures hysteretic contact transitions and exports new axes."""
    manager=run_virtual(tmp_path,mode='force_distance',approach_step_nm=0.25)
    point=manager.points[0]
    assert point['curve_complete']
    assert point['pull_off_displacement_nm']<point['snap_in_displacement_nm']<0
    assert point['pull_off_force_nn']<0
    recorded=[r for r in manager.trace if 'z_displacement_nm' in r]
    assert min(r['force_nn'] for r in recorded if r['phase']=='approach' and not r['contact'])<0
    assert all('separation_estimate_nm' in r for r in recorded)
    payload,_,_=manager.store.export(manager.run_id,'hdf5')
    with h5py.File(io.BytesIO(payload),'r') as h5:
        assert 'z_displacement_nm' in h5['curves/0/measured']
        assert 'separation_estimate_nm' in h5['curves/0/measured']


def physical_profile():
    """Return a fake-test calibration; none of these values describe the user's hardware."""
    return HardwareProfile.model_validate({
        'controllers':[{'id':'fine','driver':'KinesisPiezoController','serial':'71000001','channels':[1,2,3]},
                       {'id':'pd','driver':'KinesisQuadDetector','serial':'89000001'}],
        'axes':[{'id':name,'controller':'fine','channel':channel,'unit':'V','minimum':0,'maximum':20,
                 'max_increment':0.02,'writable':True} for channel,name in enumerate(('x','y','z'),1)],
        'acquisition':{'enabled':True,'manual_clearance_verified':True,'software_force_control_verified':True,
                       'x':{'axis':'x','nm_per_unit':1000,'zero_native':10},
                       'y':{'axis':'y','nm_per_unit':1000,'zero_native':10},
                       'z':{'axis':'z','nm_per_unit':1000,'zero_native':10},
                       'detector':'pd','normal_zero_v':0,'normal_nm_per_v':50,'spring_constant_n_m':0.2,
                       'lateral_nn_per_v':10,'retract_nm':-320,'settle_s':0}})


class PhysicsThorlabs(FakeThorlabs):
    """Fake USB-driver surface whose sensor replies depend on received piezo commands."""
    def __init__(self):
        """Track a small plane and direction-dependent friction behind fake PyLabLib calls."""
        self.attached=False
        self.last_x=0
        self.direction=0
        super().__init__()

    def constructor(self,kind):
        """Wrap fake device construction with physical-command-dependent sensor replies."""
        make=super().constructor(kind)
        def create(serial,**kwargs):
            """Initialize fine axes at declared clearance and bind the detector reply model."""
            device=make(serial,**kwargs)
            if kind=='KinesisPiezoController':
                device.positions={1:10,2:10,3:9.68}
            if kind=='KinesisQuadDetector':
                device.get_readings=self.signals
            return device
        return create

    def signals(self):
        """Generate optical voltages from the actual native voltage command history."""
        from collections import namedtuple
        device=self.devices['71000001']
        x,y,z=(device.positions[i]-10 for i in (1,2,3))
        if abs(x-self.last_x)>1e-10:
            self.direction=1 if x>self.last_x else -1
        self.last_x=x
        force,_,self.attached=contact_response(z*1000+4*x+2*y,0.2,35,2,0.6,self.attached,50)
        lateral=-self.direction*(0.18 if x<1 else 0.45)*max(force,0)
        return namedtuple('Signals','xdiff ydiff sum xpos ypos')(force/10,lateral/10,2.5,0,0)


@pytest.fixture
def physical_gateway():
    """Connect only fake driver objects and close them after the acquisition test."""
    module=PhysicsThorlabs()
    gateway=ThorlabsCommunication(physical_profile(),enabled=True,module_loader=lambda:module)
    gateway.connect()
    yield gateway,module
    gateway.disconnect()


@pytest.mark.parametrize('mode',['constant_force','constant_height','force_distance','force_volume','single_curve'])
def test_connector_executes_modes_through_real_adapter_contract(tmp_path,physical_gateway,mode):
    """Run shared strategies through PyLabLib-shaped commands, never a simulated adapter."""
    gateway,module=physical_gateway
    manager=ExperimentManager(RunStore(tmp_path),hardware_factory=lambda c:HardwareMicroscope(gateway,c))
    config=ScanConfig(backend='hardware',mode=mode,nx=4,ny=4,width_um=0.1,height_um=0.1,
                      thermal_mode='passive',speed=1,dwell_ms=2)
    manager.start(config)
    manager.worker.join(30)
    assert not manager.worker.is_alive()
    assert manager.state=='completed',manager.message
    assert manager.instrument.backend=='hardware'
    assert any(c[0]=='voltage' for c in module.devices['71000001'].calls)
    assert not gateway.status()['scan_active']
    assert all(not any(key.startswith('truth_') for key in p) for p in manager.points)
    assert all(r['probe_temperature_c'] is None for r in manager.trace)
    payload,_,_=manager.store.export(manager.run_id,'hdf5')
    with h5py.File(io.BytesIO(payload),'r') as h5:
        assert json.loads(h5.attrs['metadata_json'])['backend']=='hardware'
        assert 'simulation_truth' not in h5['curves/0']
    if mode=='constant_height':
        assert len({p['measurement_z_nm'] for p in manager.points})==1


def test_connector_ownership_rejects_competing_commands(physical_gateway):
    """A different thread cannot move or close a session reserved by acquisition."""
    gateway,_=physical_gateway
    instrument=HardwareMicroscope(gateway,ScanConfig(backend='hardware',speed=1,thermal_mode='passive'))
    errors=[]
    def interfere():
        """Attempt an unrelated manual move while the scan reservation is active."""
        try:
            gateway.set_voltage('x',10.01)
        except InstrumentFault as error:
            errors.append(str(error))
    worker=threading.Thread(target=interfere)
    worker.start();worker.join()
    assert errors and 'owns' in errors[0]
    with pytest.raises(InstrumentFault,match='Stop acquisition'):
        gateway.disconnect()
    instrument.close()


def test_hardware_request_without_calibration_never_falls_back(tmp_path):
    """Reject an unprepared physical run before it creates a measurement or moves."""
    with TestClient(create_app(tmp_path)) as client:
        response=client.post('/api/runs',json={'backend':'hardware','speed':1,'thermal_mode':'passive'})
        assert response.status_code==409
        assert client.get('/api/runs').json()==[]
        assert client.get('/api/live').json()['backend']=='simulation'
        methods=client.get('/api/methods').json()
        assert not methods['hardware_ready']
        assert {m['id'] for m in methods['methods']}=={'constant_force','constant_height','lateral_force','force_distance'}
