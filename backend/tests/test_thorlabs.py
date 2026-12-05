"""Command/reply contract tests; no USB discovery or physical device is used."""
from collections import namedtuple
from copy import deepcopy
import inspect
import json
import struct
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError

from afm.api import create_app
from afm.hardware_config import HardwareProfile
from afm.instruments import InstrumentFault
from afm.thorlabs import ThorlabsCommunication


PROFILE = {
    'controllers': [
        {'id':'coarse', 'driver':'KinesisMotor', 'serial':'27000001'},
        {'id':'inertial', 'driver':'KinesisPiezoMotor', 'serial':'65000001', 'channels':[1,2]},
        {'id':'fine', 'driver':'KinesisPiezoController', 'serial':'71000001', 'is_rack_system':True, 'channels':[1,2,3]},
        {'id':'detector', 'driver':'KinesisQuadDetector', 'serial':'89000001', 'detector_writes':True},
    ],
    'axes': [
        {'id':'coarse_z', 'controller':'coarse', 'unit':'steps', 'minimum':-100, 'maximum':100, 'max_increment':10, 'writable':True,
         'motor_reference':{'home_direction':2,'home_limit_switch':1,'home_offset_steps':0,
             'cw_hard_limit':2,'ccw_hard_limit':1,'backlash_steps':0,
             'max_velocity_native':100,'max_acceleration_native':100,'max_home_velocity_native':100}},
        {'id':'intermediate_z', 'controller':'inertial', 'channel':2, 'unit':'steps', 'minimum':-100, 'maximum':100, 'max_increment':5, 'writable':True},
        {'id':'fine_x', 'controller':'fine', 'channel':1, 'unit':'V', 'minimum':0, 'maximum':20, 'max_increment':1, 'writable':True},
        {'id':'fine_z', 'controller':'fine', 'channel':3, 'unit':'V', 'minimum':0, 'maximum':20, 'max_increment':1, 'writable':False},
    ],
    'motion_timeout_s':0.5,
}


class FakeDevice:
    _invert_xdiff = True

    def query(self, command, subtype, dest=None):
        """Return a raw Quad_Readings payload without implementing a physical transport."""
        if self.kind == 'KinesisMotor':
            self.motor_queries.append((command, subtype, dest))
            channel = 1 if self.kwargs.get('is_rack_system') else dest[1]
            assert subtype == channel
            formats = {0x0441:'HHii',0x0424:'HHiiH',0x0414:'iii',0x043B:'i'}
            return SimpleNamespace(messageID=command+1,
                data=struct.pack('<H'+formats[command],channel,*self.motor_parameters[command]))
        assert (command, subtype) == (0x0871, 3)
        values = self.get_readings()
        def signed(value):
            """Encode fake optical voltages with the same signed endpoints as the manual."""
            return round(value * (32768 if value < 0 else 32767) / 10)
        return SimpleNamespace(data=struct.pack('<HhhHhh', 3, signed(-values.xdiff), signed(values.ydiff),
                               round(values.sum * 65535 / 10), signed(-values.xpos), signed(values.ypos)))

    def __init__(self, kind, serial, **kwargs):
        """Initialize an in-memory controller double with channel counters, recorded
        commands and injectable read/wait failures. No USB transport exists in this
        object.
        """
        self.kind, self.serial, self.kwargs = kind, serial, kwargs
        self.calls, self.closed = [], False
        self.positions = {1:0, 2:0, 3:0}
        self.status = ['enabled']
        if kind == 'KinesisMotor':
            self.status.append('homed')
        self.motor_queries = []
        self.motor_parameters = {0x0441:(2,1,100,0),0x0424:(2,1,100,-100,3),
                                 0x0414:(0,100,100),0x043B:(0,)}
        self.fail_read = False
        self.fail_wait = False
        self.sources = ['software']
        self.enabled_channels = [1,2]

    def get_device_info(self):
        """Return a fake identity record so connection tests can exercise the driver
        identity-read stage.
        """
        return {'serial':self.serial}

    def set_supported_channels(self, channels):
        """Record channel registration requested by the adapter for a standard Kinesis
        motor.
        """
        self.calls.append(('channels',channels))

    def get_all_channels(self):
        """Advertise four fake piezo-motor channels so the adapter can validate configured
        channel routing.
        """
        return [1,2,3,4]

    def get_position(self, channel=None, **kwargs):
        """Return the chosen fake channel counter, enforce driver-specific scaling
        arguments, or raise an injected USB timeout.
        """
        if self.fail_read:
            raise TimeoutError('USB timeout')
        if self.kind == 'KinesisPiezoMotor':
            assert 'scale' not in kwargs
        else:
            assert kwargs == {'scale':False}
        return self.positions[channel]

    def get_status(self, channel=None):
        """Return controllable status flags used to test limits, active motion and enabled-
        output guards.
        """
        return self.status

    def get_enabled_channels(self):
        """Return the enabled fake inertial channels so tests can reject implicit channel
        enabling.
        """
        return self.enabled_channels

    def move_by(self, distance, channel=None, **kwargs):
        """Validate motor-versus-piezo keyword routing, record the command and update only
        the requested in-memory channel counter.
        """
        assert kwargs == ({'auto_enable':False} if self.kind == 'KinesisPiezoMotor' else {'scale':False})
        self.calls.append(('move_by',distance,channel,kwargs))
        self.positions[channel] += distance

    def wait_move(self, channel=None, timeout=None):
        """Record the channel/timeout passed to the movement wait and optionally raise a
        simulated timeout.
        """
        self.calls.append(('wait_move',channel,timeout))
        if self.fail_wait:
            raise TimeoutError('move timeout')

    def stop(self, channel=None, sync=True):
        """Verify the adapter requests a nonblocking stop and record the targeted channel
        for fault-cleanup assertions.
        """
        assert sync is False
        self.calls.append(('stop',channel))

    def get_output_voltage(self, units='V', channel=None):
        """Return a fake channel voltage and require explicit volt units, without
        converting it to physical position.
        """
        assert units == 'V'
        return self.positions[channel]

    def set_output_voltage(self, voltage, units='V', channel=None):
        """Record a fake voltage command and update that channel for readback assertions.
        """
        self.calls.append(('voltage',voltage,channel))
        self.positions[channel] = voltage

    def get_voltage_range(self, channel=None):
        """Return a fixed 75 V controller range used to test adapter voltage validation.
        """
        return 75

    def get_voltage_source(self, channel=None):
        """Return configurable voltage-source flags so tests can reject mixed
        software/external input.
        """
        return self.sources

    def get_readings(self):
        """Return named fake quadrant-detector voltages, including sum, to test signal-name
        preservation.
        """
        return namedtuple('Readings','xdiff ydiff sum xpos ypos')(0.1,0.2,2.5,0,0)

    def get_operation_mode(self):
        """Return monitor mode as the initial fake detector state.
        """
        return 'monitor'

    def get_pid_parameters(self):
        """Return normalized fake p/i/d gains as a named tuple for JSON conversion.
        """
        return namedtuple('PID','p i d')(0.1,0.2,0.3)

    def set_pid_parameters(self, **kwargs):
        """Record normalized PID settings sent to the fake detector.
        """
        self.calls.append(('pid',kwargs))

    def set_operation_mode(self, mode):
        """Record an explicitly requested fake detector operation mode.
        """
        self.calls.append(('mode',mode))

    def close(self):
        """Mark the fake device closed so rollback, disconnect and shutdown cleanup can be
        asserted.
        """
        self.closed = True


class FakeThorlabs:
    def __init__(self):
        """Build fake constructors matching the four PyLabLib driver names and track every
        opened fake controller.
        """
        self.devices = {}
        self.constructors = []
        self.fail_kind = None
        for kind in ('KinesisMotor','KinesisPiezoMotor','KinesisPiezoController','KinesisQuadDetector'):
            setattr(self, kind, self.constructor(kind))

    def constructor(self, kind):
        """Return a driver-specific fake factory that can inject open failure and validate
        constructor keywords.
        """
        def create(serial, **kwargs):
            """Construct and register one fake controller unless its driver is configured
            to fail. Verify quadrant-detector construction omits the unsupported rack
            keyword.
            """
            if kind == self.fail_kind:
                raise TimeoutError('open failed')
            if kind == 'KinesisQuadDetector':
                assert kwargs == {}  # original PFM script passes an unsupported rack keyword
            device = FakeDevice(kind, serial, **kwargs)
            self.devices[serial] = device
            self.constructors.append((kind,serial,kwargs))
            return device
        return create

    def list_kinesis_devices(self):
        """Return a deterministic fake discovery result without invoking FTDI or accessing
        USB.
        """
        return [('27000001','Kinesis DC servo')]


def test_motor_wrong_final_counter_latches_fault_and_does_not_retry(gateway):
    """A returned idle status must not conceal a motor that failed to reach its target."""
    communication, module = gateway
    communication.connect()
    motor = module.devices['27000001']
    def stalled(distance, **kwargs):
        """Accept one fake command while leaving the position counter unchanged."""
        motor.calls.append(('stalled', distance))
    motor.move_by = stalled
    with pytest.raises(InstrumentFault, match='did not reach'):
        communication.move_relative('coarse_z', 1)
    assert sum(call[0] == 'stalled' for call in motor.calls) == 1
    assert ('stop', 1) in motor.calls
    assert communication.status()['fault']


def test_wrong_voltage_readback_latches_fault_without_retry(gateway,tmp_path):
    """Retain the failed request, allow fresh reads and keep all further writes locked."""
    communication,module=gateway
    communication.connect()
    piezo=module.devices['71000001']
    def ignored(voltage,**kwargs):
        """Record one SET without changing the fake output."""
        piezo.calls.append(('ignored_voltage',voltage))
    piezo.set_output_voltage=ignored
    with pytest.raises(InstrumentFault,match='differs'):
        communication.set_voltage('fine_x',0.1)
    attempt=communication.status()['last_voltage_attempt']
    assert attempt['requested_voltage_v']==0.1 and attempt['reported_voltage_v']==0
    assert attempt['difference_v']==-0.1 and attempt['outcome']=='failed'
    piezo.positions[1]=0.15
    with TestClient(create_app(tmp_path,hardware=communication)) as client:
        response=client.post('/api/hardware/readings')
        assert response.status_code==200
        assert next(a for a in response.json()['axes'] if a['id']=='fine_x')['value']==0.15
        assert communication.status()['fault']
        assert client.post('/api/hardware/axes/fine_x/voltage',json={'voltage_v':0.15}).status_code==409
        assert sum(c[0]=='ignored_voltage' for c in piezo.calls)==1
        communication.disconnect()
        communication.connect()
        assert communication.status()['last_voltage_attempt']==attempt


def test_voltage_setter_value_error_latches_uncertain_output(gateway):
    """An exception inside SET must not be mistaken for pre-command validation."""
    communication,module=gateway
    communication.connect()
    piezo=module.devices['71000001']
    def failed(voltage,**kwargs):
        """Record one transport call and simulate its ambiguous failure."""
        piezo.calls.append(('failed_set',voltage))
        raise ValueError('Malformed response after SET')
    piezo.set_output_voltage=failed
    with pytest.raises(InstrumentFault,match='output unverified'):
        communication.set_voltage('fine_x',0.1)
    attempt=communication.status()['last_voltage_attempt']
    assert attempt['outcome']=='failed' and attempt['reported_voltage_v'] is None
    assert sum(c[0]=='failed_set' for c in piezo.calls)==1
    assert communication.status()['fault']


def test_diagnostic_reads_cannot_bypass_acquisition_ownership(gateway):
    """Inspection cannot inject read traffic into another thread's scan session."""
    communication,_=gateway
    communication.connect()
    token=object()
    communication.claim_scan(token)
    owner=communication._scan_thread
    communication._scan_thread=-1
    try:
        with pytest.raises(InstrumentFault,match='worker owns'):
            communication.read(allow_fault=True)
    finally:
        communication._scan_thread=owner
        communication.release_scan(token)


def test_write_lock_reason_cannot_accompany_a_writable_axis():
    """A diagnostic hold must never accompany an enabled write channel."""
    config=deepcopy(PROFILE)
    config['axes'][2]['write_lock_reason']='Voltage readback investigation.'
    with pytest.raises(ValidationError,match='write-lock reason'):
        HardwareProfile.model_validate(config)
    config['axes'][2]['writable']=False
    profile=HardwareProfile.model_validate(config)
    assert profile.axes[2].write_lock_reason=='Voltage readback investigation.'


def test_commissioned_manual_voltage_tolerance_still_rejects_larger_errors():
    """An explicit monitor tolerance accepts the measured offset without hiding a larger discrepancy."""
    profile=deepcopy(PROFILE)
    profile['axes'][2].update(maximum=.3,max_increment=.1,manual_voltage_readback_tolerance_v=.03)
    module=FakeThorlabs()
    communication=ThorlabsCommunication(HardwareProfile.model_validate(profile),enabled=True,module_loader=lambda:module)
    try:
        communication.connect()
        piezo=module.devices['71000001']
        def offset(voltage,units='V',channel=None):
            """Emulate a controller monitor with a small repeatable offset."""
            piezo.calls.append(('voltage',voltage,channel))
            piezo.positions[channel]=max(0,voltage-.02)
        piezo.set_output_voltage=offset
        assert communication.set_voltage('fine_x',.1)['value']==pytest.approx(.08)
        assert communication.status()['last_voltage_attempt']['tolerance_v']==.03
        piezo.set_output_voltage=lambda voltage,units='V',channel=None:piezo.positions.update({channel:voltage+.04})
        with pytest.raises(InstrumentFault,match='differs'):
            communication.set_voltage('fine_x',.15)
        assert communication.status()['fault']
    finally:communication.disconnect()


def test_manual_monitor_tolerance_does_not_change_acquisition_verification():
    """A manual-only allowance must not relax a claimed physical scan's validation."""
    profile=deepcopy(PROFILE)
    profile['axes'][2]['manual_voltage_readback_tolerance_v']=.03
    module=FakeThorlabs()
    communication=ThorlabsCommunication(HardwareProfile.model_validate(profile),enabled=True,module_loader=lambda:module)
    token=object()
    try:
        communication.connect()
        piezo=module.devices['71000001']
        piezo.set_output_voltage=lambda voltage,units='V',channel=None:piezo.positions.update({channel:voltage-.02})
        communication.claim_scan(token)
        with pytest.raises(InstrumentFault,match='differs'):
            communication.set_voltage('fine_x',.1)
        assert communication.status()['last_voltage_attempt']['tolerance_v']<.005
    finally:
        communication.release_scan(token)
        communication.disconnect()


@pytest.fixture
def gateway():
    """Yield an enabled adapter with the validated test profile and injected fake Thorlabs
    module. Disconnect fake devices after each test.
    """
    module = FakeThorlabs()
    communication = ThorlabsCommunication(HardwareProfile.model_validate(PROFILE), enabled=True, module_loader=lambda:module)
    yield communication, module
    communication.disconnect()


def test_manual_voltage_cap_blocks_large_commands_before_usb_write():
    """The browser/API cannot exceed the manual cap even with a wider native axis envelope."""
    profile=deepcopy(PROFILE)
    profile['axes'][2]['max_increment']=20
    module=FakeThorlabs()
    communication=ThorlabsCommunication(HardwareProfile.model_validate(profile),enabled=True,module_loader=lambda:module)
    try:
        communication.connect()
        piezo=module.devices['71000001']
        assert communication.status()['manual_voltage_limit_v']==15
        with pytest.raises(ValueError,match='Manual voltage exceeds'):
            communication.set_voltage('fine_x',15.01)
        assert not any(c[0]=='voltage' for c in piezo.calls)
        assert communication.set_voltage('fine_x',15)['value']==15
    finally:communication.disconnect()


def test_unsuitable_controller_range_is_rejected_without_adjusting_settings(gateway):
    """A low requested command must not hide a 100/150 V controller range on an AFM stage."""
    communication,module=gateway
    communication.connect()
    piezo=module.devices['71000001']
    piezo.get_voltage_range=lambda **kwargs:150
    with pytest.raises(ValueError,match='no greater than 75'):
        communication.set_voltage('fine_x',.1)
    assert not any(c[0]=='voltage' for c in piezo.calls)
    assert piezo.sources==['software']


def test_repeated_small_voltage_targets_use_quantized_readback():
    """Allow floating subtraction noise while rejecting changes beyond the actual readback envelope."""
    profile=deepcopy(PROFILE)
    profile['axes'][2]['max_increment']=0.1
    module=FakeThorlabs()
    communication=ThorlabsCommunication(HardwareProfile.model_validate(profile),enabled=True,module_loader=lambda:module)
    try:
        communication.connect()
        piezo=module.devices['71000001']
        def quantized(voltage,units='V',channel=None):
            """Emulate the KPZ 16-bit command counter without physical hardware."""
            piezo.calls.append(('voltage',voltage,channel))
            piezo.positions[channel]=int(voltage/75*32767)*75/32767
        piezo.set_output_voltage=quantized
        for _ in range(5):
            current=piezo.positions[1]
            result=communication.set_voltage('fine_x',current+0.1)
            assert 0<result['value']-current<=0.1+1e-10
        count=sum(call[0]=='voltage' for call in piezo.calls)
        with pytest.raises(ValueError,match='increment'):
            communication.set_voltage('fine_x',piezo.positions[1]+0.100001)
        assert sum(call[0]=='voltage' for call in piezo.calls)==count
    finally:communication.disconnect()


def test_read_only_profile_disconnect_does_not_send_motor_stops():
    """Closing an inspection-only session changes neither motor motion nor piezo output."""
    profile=deepcopy(PROFILE)
    for axis in profile['axes']:axis['writable']=False
    module=FakeThorlabs()
    communication=ThorlabsCommunication(HardwareProfile.model_validate(profile),enabled=True,module_loader=lambda:module)
    communication.connect()
    communication.disconnect()
    assert all(not any(c[0] in {'stop','voltage','move_by'} for c in d.calls) for d in module.devices.values())


def test_manual_cap_rejects_nonfinite_and_out_of_stage_limits():
    """Manual ceilings must be finite positive voltages and cannot authorize more than 75 V."""
    for limit in [0,-15,75.01,float('nan'),float('inf')]:
        with pytest.raises(ValidationError):
            HardwareProfile.model_validate({**PROFILE,'manual_voltage_limit_v':limit})


def test_windows_bom_profile_loads_without_opening_usb(tmp_path,monkeypatch):
    """A profile saved by Windows PowerShell must load while controllers remain disconnected."""
    path=tmp_path/'hardware.local.json'
    path.write_text(json.dumps(PROFILE),encoding='utf-8-sig')
    monkeypatch.setenv('AFM_ENABLE_HARDWARE','1')
    monkeypatch.setenv('AFM_HARDWARE_PROFILE',str(path))
    with TestClient(create_app(tmp_path/'data')) as client:
        status=client.get('/api/hardware/status').json()
        assert status['enabled'] and status['configured'] and not status['connected']
        assert status['manual_voltage_limit_v']==15


def test_default_disabled_does_not_load_or_enumerate():
    """Verify status and rejected communication requests never load PyLabLib or enumerate
    USB when physical communication is disabled.
    """
    def forbidden():
        """Fail the test immediately if the disabled gateway unexpectedly tries to load the
        Thorlabs module.
        """
        pytest.fail('PyLabLib must not load in simulation mode')
    communication = ThorlabsCommunication(module_loader=forbidden)
    assert communication.status()['enabled'] is False
    for operation in (communication.discover, communication.connect, communication.read, communication.stop):
        with pytest.raises(InstrumentFault, match='disabled'):
            operation()
    assert communication.disconnect()['retraction_verified'] is False


def test_shared_controller_opens_once_and_sensor_signals_are_not_height(gateway):
    """Verify one connection per physical serial, correct constructor arguments, named
    detector signals, native-unit labels and cleanup without connection-time motion.
    """
    communication, module = gateway
    snapshot = communication.connect()
    assert len(module.constructors) == 4
    assert module.devices['71000001'].kwargs == {'is_rack_system':True}
    assert module.devices['27000001'].kwargs['scale'] == 'step'
    assert snapshot['detectors']['detector']['signals_v']['sum'] == pytest.approx(16384 * 10 / 65535)
    assert snapshot['sample_temperature_c'] is None
    assert snapshot['physical_position_verified'] is False
    assert snapshot['axes'][1]['readback_kind'] == 'open_loop_step_counter'
    assert snapshot['axes'][2]['unit'] == 'V'
    assert all(not any(c[0] in {'move_by','voltage','pid','mode'} for c in d.calls) for d in module.devices.values())
    communication.disconnect()
    assert all(d.closed for d in module.devices.values())


def test_motor_and_piezo_commands_use_correct_units_channels_and_timeout(gateway):
    """Verify driver-specific relative move arguments, channel selection, bounded waits,
    voltage readback and honest stop verification.
    """
    communication, module = gateway
    communication.connect()
    assert communication.move_relative('coarse_z',-5)['value'] == -5
    assert communication.move_relative('intermediate_z',3)['value'] == 3
    assert ('wait_move',2,0.5) in module.devices['65000001'].calls
    assert communication.set_voltage('fine_x',0.5)['value'] == 0.5
    assert module.devices['71000001'].positions[3] == 0
    assert communication.stop()['physical_stop_verified'] is False


def test_limits_read_only_and_fractional_steps_prevent_transmission(gateway):
    """Verify oversized, fractional, out-of-envelope and read-only requests fail before a
    physical motion command would be sent.
    """
    communication, module = gateway
    communication.connect()
    for axis, distance in [('coarse_z',11), ('intermediate_z',1.5), ('fine_z',1)]:
        with pytest.raises(ValueError):
            communication.move_relative(axis,distance)
    module.devices['27000001'].positions[1] = 99
    with pytest.raises(ValueError, match='envelope'):
        communication.move_relative('coarse_z',2)
    with pytest.raises(ValueError):
        communication.set_voltage('fine_z',0.5)
    with pytest.raises(ValueError, match='increment'):
        communication.set_voltage('fine_x',2)
    assert not any(c[0] == 'move_by' for c in module.devices['27000001'].calls)


def test_status_flags_and_external_voltage_source_block_writes(gateway):
    """Verify limit flags and external voltage sources prevent motor/voltage output
    commands.
    """
    communication, module = gateway
    communication.connect()
    module.devices['27000001'].status = ['enabled','sw_fw_lim']
    with pytest.raises(InstrumentFault, match='status'):
        communication.move_relative('coarse_z',1)
    module.devices['71000001'].sources = ['software','ext_in']
    with pytest.raises(ValueError, match='source'):
        communication.set_voltage('fine_x',0.5)
    assert not any(c[0] == 'voltage' for c in module.devices['71000001'].calls)


def test_timeout_stops_correct_motor_and_latches_fault(gateway):
    """Inject a movement timeout, verify the correct channel receives a stop request, and
    require disconnect/reconnect before new commands.
    """
    communication, module = gateway
    communication.connect()
    device = module.devices['27000001']
    device.fail_wait = True
    with pytest.raises(InstrumentFault, match='unverified'):
        communication.move_relative('coarse_z',1)
    assert ('stop',1) in device.calls
    with pytest.raises(InstrumentFault, match='latched'):
        communication.move_relative('coarse_z',1)
    communication.disconnect()
    assert communication.connect()['source'] == 'pylablib_hardware'


def test_partial_connection_is_closed(gateway):
    """Inject failure while opening the last controller and verify all earlier connections
    are closed and no session remains.
    """
    communication, module = gateway
    module.fail_kind = 'KinesisQuadDetector'
    with pytest.raises(InstrumentFault, match='Connection failed'):
        communication.connect()
    assert not communication.status()['connected']
    assert all(d.closed for d in module.devices.values())


def test_lost_pre_move_readback_latches_fault_without_sending_motion(gateway):
    """Inject a readback failure before motion and verify it latches an unverified-position
    fault without transmitting move_by.
    """
    communication, module = gateway
    communication.connect()
    device = module.devices['27000001']
    device.fail_read = True
    with pytest.raises(InstrumentFault, match='unverified'):
        communication.move_relative('coarse_z',1)
    assert not any(c[0] == 'move_by' for c in device.calls)
    assert communication.status()['fault']


def test_read_only_detector_rejects_mode_changes_and_piezo_never_autoenables(gateway):
    """Verify detector-write permissions and disabled inertial channels block commands
    without silently enabling hardware.
    """
    communication, module = gateway
    config = deepcopy(PROFILE)
    config['controllers'][-1]['detector_writes'] = False
    communication.profile = HardwareProfile.model_validate(config)
    communication.connect()
    with pytest.raises(ValueError, match='not enabled'):
        communication.configure_detector('detector',mode='closed_loop')
    device = module.devices['65000001']
    device.enabled_channels = [1]
    with pytest.raises(InstrumentFault, match='already be enabled'):
        communication.move_relative('intermediate_z',1)
    assert not any(c[0] == 'move_by' for c in device.calls)


def test_lost_pre_move_readback_latches_fault_without_sending_motion(gateway):
    """Inject a readback failure before motion and verify it latches an unverified-position
    fault without transmitting move_by.
    """
    communication, module = gateway
    communication.connect()
    device = module.devices['27000001']
    device.fail_read = True
    with pytest.raises(InstrumentFault, match='unverified'):
        communication.move_relative('coarse_z',1)
    assert not any(c[0] == 'move_by' for c in device.calls)
    assert communication.status()['fault']


def test_read_only_detector_rejects_mode_changes_and_piezo_never_autoenables(gateway):
    """Verify detector-write permissions and disabled inertial channels block commands
    without silently enabling hardware.
    """
    communication, module = gateway
    config = deepcopy(PROFILE)
    config['controllers'][-1]['detector_writes'] = False
    communication.profile = HardwareProfile.model_validate(config)
    communication.connect()
    with pytest.raises(ValueError, match='not enabled'):
        communication.configure_detector('detector',mode='closed_loop')
    device = module.devices['65000001']
    device.enabled_channels = [1]
    with pytest.raises(InstrumentFault, match='already be enabled'):
        communication.move_relative('intermediate_z',1)
    assert not any(c[0] == 'move_by' for c in device.calls)


def test_detector_uses_named_signals_normalized_pid_and_operation_mode(gateway):
    """Verify explicit detector settings use named normalized gains and reject the out-of-
    range PID values in the original PFM script.
    """
    communication, module = gateway
    communication.connect()
    communication.configure_detector('detector',pid={'p':0.2,'i':0.1,'d':0},mode='monitor')
    assert ('pid',{'p':0.2,'i':0.1,'d':0}) in module.devices['89000001'].calls
    with pytest.raises(ValueError, match='between 0 and 1'):
        communication.configure_detector('detector',pid={'p':6,'i':0.12,'d':7})


@pytest.mark.parametrize('change', ['placeholder','units','shared_serial','duplicate_channel','detector_rack'])
def test_invalid_mapping_rejected_before_library_import(change):
    """Verify placeholder serials, wrong units, duplicate serial/channel mappings and
    invalid detector rack flags fail profile validation before driver loading.
    """
    config = deepcopy(PROFILE)
    if change == 'placeholder': config['controllers'][0]['serial'] = '00000000'
    if change == 'units': config['axes'][1]['unit'] = 'V'
    if change == 'shared_serial': config['controllers'][1]['serial'] = config['controllers'][0]['serial']
    if change == 'duplicate_channel': config['axes'][1]['controller'] = 'coarse'; config['axes'][1]['channel'] = 1
    if change == 'detector_rack': config['controllers'][-1]['is_rack_system'] = True
    with pytest.raises(ValidationError):
        HardwareProfile.model_validate(config)


def test_hardware_api_uses_adapter_and_keeps_scans_simulated(tmp_path, gateway):
    """Exercise hardware API routes against injected fake controllers while confirming the
    scan backend remains simulated, invalid bodies fail, foreign origins are blocked and
    lifespan cleanup closes devices.
    """
    communication, module = gateway
    with TestClient(create_app(tmp_path,hardware=communication)) as client:
        assert client.get('/api/hardware/status').json()['library'] == 'pylablib.devices.Thorlabs'
        assert not module.constructors
        assert client.post('/api/hardware/connect').status_code == 200
        assert client.post('/api/hardware/axes/coarse_z/move',json={'distance_steps':2}).json()['value'] == 2
        assert client.post('/api/hardware/axes/coarse_z/move',json={'distance_steps':0.5}).status_code == 422
        assert client.post('/api/hardware/detectors/detector/pid',json={'p':6,'i':0.1,'d':7}).status_code == 422
        assert client.post('/api/hardware/readings').json()['source'] == 'pylablib_hardware'
        assert client.get('/api/live').json()['backend'] == 'simulation'
        assert client.post('/api/hardware/stop',headers={'Origin':'https://untrusted.example'}).status_code == 403
    assert all(d.closed for d in module.devices.values())


def test_hardware_api_disabled_without_explicit_launch(tmp_path):
    """Verify the normal app exposes disabled hardware status and refuses
    discovery/connection requests.
    """
    with TestClient(create_app(tmp_path)) as client:
        assert client.get('/api/hardware/status').json()['enabled'] is False
        assert client.post('/api/hardware/discover').status_code == 409
        assert client.post('/api/hardware/connect').status_code == 409


def test_contract_matches_installed_pylablib_without_opening_usb():
    # No constructors/discovery calls: binding signatures cannot send hardware commands.
    """Bind the adapter command arguments against installed PyLabLib signatures without
    constructing a device or enumerating USB. Skip only when the optional package is
    absent.
    """
    pytest.importorskip('pylablib')
    from pylablib.devices import Thorlabs
    inspect.signature(Thorlabs.KinesisMotor).bind('27000001',scale='step',is_rack_system=False)
    inspect.signature(Thorlabs.KinesisPiezoMotor).bind('65000001',is_rack_system=False)
    inspect.signature(Thorlabs.KinesisPiezoController).bind('71000001',is_rack_system=True)
    inspect.signature(Thorlabs.KinesisQuadDetector).bind('89000001')
    for kind, kwargs in [(Thorlabs.KinesisMotor, {'scale':False}), (Thorlabs.KinesisPiezoMotor, {'auto_enable':False})]:
        inspect.signature(kind.move_by).bind(None,1,channel=1,**kwargs)
        inspect.signature(kind.wait_move).bind(None,channel=1,timeout=1)
        inspect.signature(kind.stop).bind(None,channel=1,sync=False)
    inspect.signature(Thorlabs.KinesisPiezoController.set_output_voltage).bind(None,1,units='V',channel=1)
