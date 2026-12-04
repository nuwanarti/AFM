"""Protocol, permission and replay tests. No FTDI driver or physical controller is used."""
from collections import namedtuple
import json
import sqlite3
import struct
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from afm.cli import CommandRunner, REQUEST, main, process_file
from afm.commissioning import decode_quad_readings, probe
from afm.hardware_config import HardwareProfile


def test_quad_manual_endpoints_and_signed_counts():
    """Check protocol endpoints, particularly unsigned SUM, against manual units."""
    data = struct.pack('<HhhHhh', 3, -32768, 32767, 65535, -16384, 0)
    reading = decode_quad_readings(data)
    assert reading['signals_v'] == {'xdiff':-10, 'ydiff':10, 'sum':10, 'xpos':-5, 'ypos':0}
    assert reading['raw_counts']['sum'] == 65535
    for bad in (b'', data[:-1], struct.pack('<H', 7) + data[2:]):
        with pytest.raises(ValueError):
            decode_quad_readings(bad)


class ProbeDevice:
    """Allow only the documented read messages, with deliberately encoded wire replies."""
    def __init__(self, serial, **kwargs):
        """Track initialization, supported replies and eventual handle cleanup."""
        self.serial, self.closed, self.calls = serial, False, []

    def get_device_info(self):
        """Report an actual-model-shaped identity; its serial must match the requested port."""
        model = {'71000001':'KPZ101', '89000001':'KPA101', '27000001':'KDC101'}[self.serial]
        return namedtuple('Info', 'serial_no model_no')(int(self.serial), model)

    def query(self, command, parameter):
        """Fail on any SET, then return a channel/subtype-specific read packet."""
        self.calls.append((command, parameter))
        responses = {
            (0x0641, 1):SimpleNamespace(param1=1, param2=1),
            (0x07D5, 1):SimpleNamespace(data=struct.pack('<HHHHH', 1, 1, 3, 0, 0)),
            (0x0644, 1):SimpleNamespace(data=struct.pack('<Hh', 1, 16384)),
            (0x0653, 1):SimpleNamespace(data=struct.pack('<HH', 1, 1)),
            (0x0660, 1):SimpleNamespace(data=struct.pack('<HhhI', 1, 16384, 0, 0x80000001)),
            (0x0871, 3):SimpleNamespace(data=struct.pack('<HhhHhh', 3, 100, -100, 65535, 0, 0)),
            (0x0871, 7):SimpleNamespace(data=struct.pack('<HH', 7, 3)),
        }
        return responses[(command, parameter)]

    def close(self):
        """Record closure without stopping or resetting outputs."""
        self.closed = True


def test_probe_models_are_identified_and_only_read_messages_sent():
    """Verify enumeration, actual model routing, raw channels and all transport closures."""
    devices = []
    def make(serial, **kwargs):
        """Record generic transports so the test can audit every sent command."""
        device = ProbeDevice(serial, **kwargs)
        devices.append(device)
        return device
    library = SimpleNamespace(BasicKinesisDevice=make,
        list_kinesis_devices=lambda:[('71000001','piezo'), ('89000001','detector'), ('27000001','motor')])
    result = probe(module_loader=lambda:library)
    assert result['ok'] and not result['motion_requested']
    assert result['devices'][0]['piezo']['command_voltage_v'] == pytest.approx(16384/32767*75)
    assert result['devices'][0]['piezo']['software_only'] is False
    assert result['devices'][1]['detector']['signals_v']['sum'] == 10
    assert result['devices'][1]['detector']['mode'] == 'closed_loop'
    assert devices[2].calls == []
    assert all(device.closed for device in devices)


def test_rack_identity_fallback_preserves_both_serial_numbers():
    """A rack motherboard reply can differ from USB identity without inventing axis mapping."""
    devices = []
    def make(serial, **kwargs):
        """Timeout at the standalone address and return a chassis reply at the rack address."""
        device = ProbeDevice(serial, **kwargs)
        devices.append(device)
        def identity():
            """Return a generic rack serial only when the correct motherboard address is used."""
            if not kwargs['is_rack_system']:
                raise TimeoutError('no standalone identity reply')
            return namedtuple('Info','serial_no model_no')(70000000,'BSC203')
        device.get_device_info = identity
        return device
    library = SimpleNamespace(BasicKinesisDevice=make,
        list_kinesis_devices=lambda:[('70000001','test rack')])
    result = probe(module_loader=lambda:library)
    assert result['ok'] and all(device.closed for device in devices)
    item = result['devices'][0]
    assert item['serial'] == '70000001' and item['identity']['serial_no'] == 70000000
    assert item['addressing'] == 'rack' and not item['reported_serial_matches_usb']
    assert all(not device.calls for device in devices)


def test_probe_failure_retains_other_results_and_closes():
    """A timeout must fail that readback without turning partial results into success."""
    device = ProbeDevice('71000001')
    def fail(*args):
        """Model a controller that does not answer its read request."""
        raise TimeoutError('no reply')
    device.query = fail
    library = SimpleNamespace(BasicKinesisDevice=lambda *a, **k:device,
                              list_kinesis_devices=lambda:[('71000001','piezo')])
    result = probe(module_loader=lambda:library)
    assert not result['ok'] and device.closed
    assert 'TimeoutError' in result['devices'][0]['error']


def test_permissions_and_stop_precede_any_transport(tmp_path):
    """Reject hardware, motion and STOP conditions before opening or enumerating devices."""
    def forbidden(*args, **kwargs):
        """Fail if denied requests reach an I/O constructor."""
        pytest.fail('unexpected hardware call')
    runner = CommandRunner(tmp_path, gateway_factory=forbidden, probe_function=forbidden)
    reply = runner.execute_once({'id':'p', 'operation':'probe'})
    assert not reply['ok'] and '--enable-hardware' in reply['error']
    runner.enable_hardware = True
    reply = runner.execute_once({'id':'m', 'operation':'move_relative', 'axis':'coarse_z',
                                'distance_steps':1, 'expected_before_native':0, 'clearance_verified':True})
    assert not reply['ok'] and '--allow-motion' in reply['error']
    (tmp_path / 'STOP').touch()
    reply = runner.execute_once({'id':'s', 'operation':'probe'})
    assert not reply['ok'] and 'STOP' in reply['error']


def test_request_validation_and_replay_protection(tmp_path):
    """Duplicate IDs cache results; changed/interrupted IDs never re-enter the transport."""
    calls = []
    runner = CommandRunner(tmp_path, enable_hardware=True,
        probe_function=lambda *a, **k:(calls.append(1) or {'ok':True}))
    payload = {'id':'once', 'operation':'probe'}
    first = runner.execute_once(payload)
    assert runner.execute_once(payload) == first and len(calls) == 1
    with pytest.raises(ValueError, match='different content'):
        runner.execute_once({**payload, 'timeout_s':3})
    with sqlite3.connect(runner.journal) as db:
        db.execute("UPDATE requests SET reply=NULL WHERE id='once'")
    with pytest.raises(ValueError, match='outcome unknown'):
        runner.execute_once(payload)
    assert len(calls) == 1
    for invalid in ({'id':'../evil', 'operation':'probe'},
                    {'id':'e', 'operation':'probe', 'shell':'anything'},
                    {'id':'e', 'operation':'move_relative', 'axis':'z', 'distance_steps':1.2,
                     'expected_before_native':0, 'clearance_verified':True}):
        with pytest.raises(ValidationError):
            REQUEST.validate_python(invalid)


def test_bom_file_request_and_complete_reply(tmp_path):
    """Accept PowerShell UTF-8 BOM files and leave only a complete JSON reply."""
    source, output = tmp_path / 'in.json', tmp_path / 'out.json'
    source.write_text(json.dumps({'id':'env', 'operation':'environment'}), encoding='utf-8-sig')
    reply = process_file(CommandRunner(tmp_path), source, output)
    assert reply['ok'] and not reply['result']['usb_accessed']
    assert json.loads(output.read_text()) == reply
    assert not list(tmp_path.glob('*.tmp'))


def test_simulated_force_volume_through_file_dispatch(tmp_path):
    """Exercise the complete worker/storage/export path through the same file command API."""
    runner = CommandRunner(tmp_path)
    reply = runner.execute_once({'id':'sim-volume', 'operation':'scan', 'config':{
        'backend':'simulation', 'mode':'force_volume', 'nx':4, 'ny':4, 'speed':1000, 'noise_nm':0}})
    assert reply['ok'], reply
    assert reply['result']['state'] == 'completed'
    assert reply['result']['record']['summary']['completed'] == 16
    assert (tmp_path / 'runs' / 'experiments.sqlite3').exists()


def test_help_never_opens_usb(tmp_path, capsys):
    """Help can run with physical hardware attached without importing its transport."""
    with pytest.raises(SystemExit) as exit_info:
        main(['--help'])
    assert exit_info.value.code == 0
    assert 'serve' in capsys.readouterr().out


def test_native_command_file_checks_readback_and_executes_once(tmp_path):
    """Use the real gateway with fake drivers to test bounded moves and durable replay."""
    from copy import deepcopy
    from test_thorlabs import FakeThorlabs, PROFILE
    from afm.thorlabs import ThorlabsCommunication
    settings = deepcopy(PROFILE)
    settings['axes'][-1]['writable'] = True
    profile = HardwareProfile.model_validate(settings)
    library = FakeThorlabs()
    def factory(profile, **kwargs):
        """Inject fake controllers only at the USB boundary of the production gateway."""
        return ThorlabsCommunication(profile, module_loader=lambda:library, **kwargs)
    runner = CommandRunner(tmp_path, enable_hardware=True, allow_motion=True,
                           profile=profile, gateway_factory=factory)
    command = {'id':'move-once', 'operation':'move_relative', 'axis':'coarse_z',
               'distance_steps':1, 'expected_before_native':0, 'clearance_verified':True,
               'samples':2, 'interval_s':0}
    reply = runner.execute_once(command)
    assert reply['ok'], reply
    device = library.devices['27000001']
    assert sum(item[0] == 'move_by' for item in device.calls) == 1
    assert runner.execute_once(command) == reply
    assert sum(item[0] == 'move_by' for item in device.calls) == 1
    stale = runner.execute_once({**command, 'id':'stale', 'expected_before_native':20})
    assert not stale['ok'] and 'expected_before_native' in stale['error']
    assert not any(item[0] == 'move_by' for item in library.devices['27000001'].calls)
    voltage = runner.execute_once({'id':'voltage', 'operation':'set_voltage', 'axis':'fine_z',
        'voltage_v':0.1, 'expected_before_native':0, 'clearance_verified':True, 'interval_s':0})
    assert voltage['ok'], voltage
    assert voltage['result']['samples'][-1]['reading']['axes'][-1]['value'] == 0.1


def test_read_only_request_closes_without_motor_stop(tmp_path):
    """A configured read must never stop or move a motor on disconnect."""
    from test_thorlabs import FakeThorlabs, PROFILE
    from afm.thorlabs import ThorlabsCommunication
    library = FakeThorlabs()
    runner = CommandRunner(tmp_path, enable_hardware=True, profile=HardwareProfile.model_validate(PROFILE),
        gateway_factory=lambda profile, **kw:ThorlabsCommunication(profile, module_loader=lambda:library, **kw))
    reply = runner.execute_once({'id':'read', 'operation':'read', 'interval_s':0})
    assert reply['ok'], reply
    assert all(device.closed for device in library.devices.values())
    assert not any(call[0] in {'move_by', 'stop', 'voltage', 'pid', 'mode'}
                   for device in library.devices.values() for call in device.calls)


def test_hardware_curve_through_cli_worker_and_storage(tmp_path):
    """Run an explicit hardware request against fake USB, never against a simulated fallback."""
    from test_contact_methods import PhysicsThorlabs, physical_profile
    from afm.thorlabs import ThorlabsCommunication
    library = PhysicsThorlabs()
    runner = CommandRunner(tmp_path, enable_hardware=True, allow_motion=True, profile=physical_profile(),
        gateway_factory=lambda profile, **kw:ThorlabsCommunication(profile, module_loader=lambda:library, **kw))
    reply = runner.execute_once({'id':'hardware-curve', 'operation':'scan', 'config':{
        'backend':'hardware', 'mode':'single_curve', 'nx':4, 'ny':4, 'width_um':0.1, 'height_um':0.1,
        'speed':1, 'thermal_mode':'passive', 'dwell_ms':2}})
    assert reply['ok'], reply
    assert reply['result']['record']['config']['backend'] == 'hardware'
    assert reply['result']['record']['summary']['completed'] == 1
    assert all(device.closed for device in library.devices.values())
