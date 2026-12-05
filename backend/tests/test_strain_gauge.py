"""Sensor wire-format, mapping and zero-operation contract tests without physical hardware."""
from copy import deepcopy
import struct
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from afm.hardware_config import HardwareProfile, SensorZeroCommand
from afm.instruments import InstrumentFault
from afm.strain_gauge import query_payload, read_strain_gauge
from afm.thorlabs import ThorlabsCommunication
from test_thorlabs import FakeThorlabs, PROFILE


class Sensor:
    """Record all wire requests and supply independently configurable KSG101 replies."""
    def __init__(self, serial='59000001', **kwargs):
        self.serial, self.closed, self.calls = serial, False, []
        self.mode, self.counts, self.travel, self.bits = 1, -327, 200, 0x20000011
        self.bad_command = None

    def get_device_info(self):
        """Identify the fake sensor without changing any hardware state."""
        return SimpleNamespace(serial_no=int(self.serial), model_no='KSG101')

    def query(self, command, channel):
        """Build documented payloads and optionally corrupt a reply's message identifier."""
        self.calls.append(('query', command, channel))
        payloads = {0x07DB: struct.pack('<7H', 1, 2, self.mode, 30000, 0, 0, 0),
                    0x0650: struct.pack('<HH', 1, self.travel),
                    0x0660: struct.pack('<HhhI', 1, 0, 0, self.bits),
                    0x07DD: struct.pack('<HhH', 1, self.counts, 50000)}
        return SimpleNamespace(messageID=command + (2 if command == self.bad_command else 1), data=payloads[command])

    def send_comm(self, command, **kwargs):
        """Acknowledge status or complete one simulated sensor-zero command."""
        self.calls.append(('send', command, kwargs))
        if command == 0x0658:
            self.bits |= 0x10
            self.counts = 0

    def close(self):
        """Release the fake sensor handle for connection-cleanup assertions."""
        self.closed = True


def sensor_gateway():
    """Add one verified reader to the existing fake motor/piezo profile."""
    data = deepcopy(PROFILE)
    data['controllers'].append({'id': 'strain_x', 'driver': 'KSG101', 'serial': '59000001',
                                'sensor_axis': 'x', 'sensor_zero_writes': True, 'paired_piezo_axis': 'fine_x'})
    library = FakeThorlabs()
    library.BasicKinesisDevice = Sensor
    gateway = ThorlabsCommunication(HardwareProfile.model_validate(data), enabled=True, module_loader=lambda: library)
    gateway.connect()
    return gateway, library, gateway._devices['strain_x']


def test_sensor_conversion_preserves_sign_range_raw_and_reference():
    """Signed readings use the reported 100-nm travel word; smoothed counts stay unsigned and unscaled."""
    sensor = Sensor()
    result = read_strain_gauge(sensor)
    assert result['position_um'] == pytest.approx(-327 * 20 / 32767)
    assert result['full_scale_um'] == 20 and result['smoothed_raw'] == 50000
    assert result['valid'] and result['zeroed'] and not result['zeroing']
    assert ('send', 0x0662, {}) in sensor.calls
    assert not any(call[0] == 'send' and call[1] != 0x0662 for call in sensor.calls)
    sensor.counts = 32767
    assert read_strain_gauge(sensor)['position_um'] == 20
    sensor.counts = -32768
    assert read_strain_gauge(sensor)['position_um'] < -20


@pytest.mark.parametrize('mode,bits,travel', [(2, 0x10, 200), (3, 0x10, 200), (1, 0, 200), (1, 0x30, 200), (1, 0x10, 0)])
def test_non_position_unreferenced_or_zeroing_sensor_is_not_valid(mode, bits, travel):
    """Do not present voltage/force mode, incomplete zero or unknown travel as a referenced position."""
    sensor = Sensor()
    sensor.mode, sensor.bits, sensor.travel = mode, bits, travel
    result = read_strain_gauge(sensor)
    assert not result['valid']
    if mode != 1 or not travel:
        assert result['position_um'] is None


def test_malformed_sensor_reply_latches_fault_and_rejects_motion():
    """A wrong reply ID never becomes a position value or silently permits a later write."""
    gateway, _, sensor = sensor_gateway()
    sensor.bad_command = 0x07DD
    with pytest.raises(InstrumentFault, match='Malformed'):
        gateway.read()
    with pytest.raises(InstrumentFault, match='latched'):
        gateway.move_relative('coarse_z', 1)


def test_reader_mapping_cannot_be_a_motion_axis_or_ambiguous():
    """The schema treats readers as named sensors and requires a real piezo pairing before zero writes."""
    for controller in [
        {'id': 's', 'driver': 'KSG101', 'serial': '59000001'},
        {'id': 's', 'driver': 'KSG101', 'serial': '59000001', 'sensor_axis': 'x', 'is_rack_system': True},
        {'id': 's', 'driver': 'KSG101', 'serial': '59000001', 'sensor_axis': 'x', 'sensor_zero_writes': True},
    ]:
        with pytest.raises(ValidationError):
            HardwareProfile.model_validate({'controllers': [controller]})
    gateway, _, _ = sensor_gateway()
    data = gateway.profile.model_dump()
    data['axes'] = [*data['axes'], {'id':'bad','controller':'strain_x','unit':'steps','minimum':0,'maximum':1,'max_increment':1}]
    with pytest.raises(ValidationError):
        HardwareProfile.model_validate(data)


def test_zero_guards_then_sends_once_and_never_changes_a_drive(monkeypatch):
    """Only a stationary zero-drive profile may establish an unreferenced sensor zero."""
    gateway, library, sensor = sensor_gateway()
    with pytest.raises(ValueError, match='already zeroed'):
        gateway.zero_strain_gauge('strain_x')
    sensor.bits &= ~0x10
    library.devices['71000001'].positions[1] = .02
    with pytest.raises(ValueError, match='0 V'):
        gateway.zero_strain_gauge('strain_x')
    assert not any(call[0] == 'send' and call[1] == 0x0658 for call in sensor.calls)
    library.devices['71000001'].positions[1] = 0
    monkeypatch.setattr('afm.thorlabs.time.sleep', lambda _: None)
    result = gateway.zero_strain_gauge('strain_x')
    assert result['strain_gauges']['strain_x']['valid']
    assert sum(call[0] == 'send' and call[1] == 0x0658 for call in sensor.calls) == 1
    assert not any(call[0] in ('move_by', 'voltage') for device in library.devices.values() for call in device.calls)


def test_zero_transport_failure_never_retries(monkeypatch):
    """An uncertain SET outcome latches a fault and sends no compensating zero or voltage command."""
    gateway, _, sensor = sensor_gateway()
    sensor.bits &= ~0x10
    original = sensor.send_comm
    def fail(command, **kwargs):
        """Record the one zero attempt before simulating a lost transport reply."""
        if command == 0x0658:
            sensor.calls.append(('zero_attempt',))
            raise TimeoutError('USB lost')
        original(command, **kwargs)
    sensor.send_comm = fail
    with pytest.raises(InstrumentFault, match='no retry'):
        gateway.zero_strain_gauge('strain_x')
    assert sensor.calls.count(('zero_attempt',)) == 1


def test_rezero_requires_explicit_request_and_observed_reference_reset(monkeypatch):
    """An established reference can be replaced only explicitly, after observing the new zero cycle."""
    gateway, library, sensor = sensor_gateway()
    original_send, original_query = sensor.send_comm, sensor.query

    def begin_zero(command, **kwargs):
        """Emulate the controller entering zeroing with its previous reference cleared."""
        original_send(command, **kwargs)
        if command == 0x0658:
            sensor.bits = (sensor.bits & ~0x10) | 0x20

    def complete_zero(command, channel):
        """Complete the zero cycle after the application has read its in-progress status."""
        result = original_query(command, channel)
        if command == 0x0660 and sensor.bits & 0x20:
            sensor.bits = (sensor.bits & ~0x20) | 0x10
        return result

    sensor.send_comm, sensor.query = begin_zero, complete_zero
    with pytest.raises(ValueError, match='already zeroed'):
        gateway.zero_strain_gauge('strain_x')
    library.devices['71000001'].positions[1] = .02
    with pytest.raises(ValueError, match='0 V'):
        gateway.zero_strain_gauge('strain_x', re_reference=True)
    library.devices['71000001'].positions[1] = 0
    monkeypatch.setattr('afm.thorlabs.time.sleep', lambda _: None)
    result = gateway.zero_strain_gauge('strain_x', re_reference=True)
    assert result['strain_gauges']['strain_x']['valid']
    assert result['strain_gauges']['strain_x']['position_um'] == 0
    assert sum(call[0] == 'send' and call[1] == 0x0658 for call in sensor.calls) == 1
    assert not any(call[0] in ('move_by', 'voltage') for device in library.devices.values() for call in device.calls)


def test_rezero_does_not_accept_old_zeroed_flag_as_completion(monkeypatch):
    """A controller that never exposes a new zero cycle times out after one SET and latches a fault."""
    gateway, _, sensor = sensor_gateway()
    ticks = iter([0, 0, 21])
    monkeypatch.setattr('afm.thorlabs.time.monotonic', lambda: next(ticks))
    monkeypatch.setattr('afm.thorlabs.time.sleep', lambda _: None)
    with pytest.raises(InstrumentFault, match='not verified within 20 seconds'):
        gateway.zero_strain_gauge('strain_x', re_reference=True)
    assert sum(call[0] == 'send' and call[1] == 0x0658 for call in sensor.calls) == 1
    with pytest.raises(InstrumentFault, match='latched'):
        gateway.move_relative('coarse_z', 1)


def test_rezero_request_requires_a_real_boolean():
    """JSON strings cannot accidentally opt into replacing an established zero reference."""
    assert SensorZeroCommand().re_reference is False
    assert SensorZeroCommand(re_reference=True).re_reference is True
    with pytest.raises(ValidationError):
        SensorZeroCommand(re_reference='false')
