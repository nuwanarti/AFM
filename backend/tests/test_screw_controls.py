"""Exercise screw reference and travel guards with fake devices; never open real USB."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from afm.hardware_config import HardwareProfile
from afm.instruments import InstrumentFault
from afm.thorlabs import ThorlabsCommunication
from test_thorlabs import PROFILE, FakeThorlabs


@pytest.mark.parametrize('flags', [[], ['enabled'], ['homed']])
def test_screw_requires_enabled_homed_reference(flags):
    """An idle counter alone cannot authorize a screw move."""
    gateway, motor = connected()
    try:
        motor.status = flags
        with pytest.raises(ValueError, match='enabled, homed'):
            gateway.move_relative('coarse_z', 1)
        assert not motor.calls_contain_move()
    finally:
        gateway.disconnect(stop_motors=False)


def connected(profile=None):
    """Construct an isolated fake gateway for native reference-reply tests."""
    module = FakeThorlabs()
    gateway = ThorlabsCommunication(HardwareProfile.model_validate(profile or PROFILE),
                                   enabled=True, module_loader=lambda: module)
    gateway.connect()
    motor = module.devices['27000001']
    motor.calls_contain_move = lambda: any(c[0] == 'move_by' for c in motor.calls)
    return gateway, motor


@pytest.mark.parametrize('command,values', [
    (0x0441, (2,1,100,1)), (0x0441, (1,1,100,0)), (0x0441, (2,4,100,0)),
    (0x0441, (2,1,101,0)), (0x0441, (2,1,0,0)),
    (0x0424, (2,1,100,-100,1)), (0x0424, (2,1,101,-100,3)),
    (0x0424, (2,1,100,-101,3)), (0x0424, (1,1,100,-100,3)),
    (0x0414, (0,100,101)), (0x0414, (0,101,100)), (0x0414, (1,100,100)),
    (0x0414, (0,0,100)), (0x0414, (0,100,0)), (0x043B, (1,)),
])
def test_changed_screw_settings_refuse_motion(command, values):
    """Reference, enabled software limits, speed and backlash must match the commission."""
    gateway, motor = connected()
    try:
        motor.motor_parameters[command] = values
        with pytest.raises(ValueError):
            gateway.move_relative('coarse_z', 1)
        assert not motor.calls_contain_move()
        assert not gateway.status()['fault']
    finally:
        gateway.disconnect(stop_motors=False)


@pytest.mark.parametrize('failure', ['timeout', 'channel', 'length', 'message'])
def test_bad_reference_reply_latches_fault_before_any_move(failure):
    """Uncertain reference traffic cannot fall back to a position-only move."""
    gateway, motor = connected()
    original = motor.query

    def broken(command, channel, dest=None):
        """Corrupt one real-shaped parameter reply or simulate a transport timeout."""
        if failure == 'timeout':
            raise TimeoutError('reference USB timeout')
        reply = original(command, channel, dest)
        if failure == 'channel':
            return SimpleNamespace(messageID=reply.messageID, data=b'\x02\x00' + reply.data[2:])
        if failure == 'length':
            return SimpleNamespace(messageID=reply.messageID, data=reply.data[:-1])
        return SimpleNamespace(messageID=0, data=reply.data)

    try:
        motor.query = broken
        with pytest.raises(InstrumentFault, match='reference read failed'):
            gateway.move_relative('coarse_z', 1)
        assert not motor.calls_contain_move()
        with pytest.raises(InstrumentFault, match='latched'):
            gateway.move_relative('coarse_z', 1)
    finally:
        gateway.disconnect(stop_motors=False)


@pytest.mark.parametrize('side', [-1, 1])
def test_screw_target_retains_backlash_margin(side):
    """Reject compensation paths beyond travel while accepting a target at the margin."""
    profile = deepcopy(PROFILE)
    profile['axes'][0]['motor_reference']['backlash_steps'] = 10
    gateway, motor = connected(profile)
    try:
        motor.motor_parameters[0x043B] = (10,)
        motor.positions[1] = side * 90
        with pytest.raises(ValueError, match='backlash compensation'):
            gateway.move_relative('coarse_z', side)
        assert not motor.calls_contain_move()
        motor.positions[1] = side * 80
        assert gateway.move_relative('coarse_z', side * 10)['value'] == side * 90
    finally:
        gateway.disconnect(stop_motors=False)


def test_rack_reference_queries_and_move_use_selected_bay():
    """Rack bays use payload channel 1 while addressing the mapped physical bay."""
    profile = deepcopy(PROFILE)
    profile['controllers'][0].update(is_rack_system=True, channels=[1,2,3])
    profile['axes'][0]['channel'] = 2
    gateway, motor = connected(profile)
    try:
        assert gateway.move_relative('coarse_z', 2)['value'] == 2
        assert all(q[1:] == (1, ('channel', 2)) for q in motor.motor_queries)
        assert ('move_by', 2, 2, {'scale':False}) in motor.calls
        assert motor.positions[1] == motor.positions[3] == 0
    finally:
        gateway.disconnect(stop_motors=False)


def test_slower_commissioned_velocity_is_allowed_without_changing_it():
    """A reduced speed is accepted; the gateway sends no configuration SET."""
    gateway, motor = connected()
    try:
        motor.motor_parameters[0x0414] = (0,50,50)
        assert gateway.move_relative('coarse_z', 1)['value'] == 1
        assert motor.motor_parameters[0x0414] == (0,50,50)
    finally:
        gateway.disconnect(stop_motors=False)


@pytest.mark.parametrize('change', ['missing_reference', 'piezo_reference', 'voltage_scale', 'no_backlash_clearance'])
def test_motor_profile_validation(change):
    """Reject unsafe or misapplied motor metadata without loading a driver."""
    profile = deepcopy(PROFILE)
    if change == 'missing_reference':
        profile['axes'][0].pop('motor_reference')
    elif change == 'piezo_reference':
        profile['axes'][1]['motor_reference'] = profile['axes'][0]['motor_reference']
    elif change == 'voltage_scale':
        profile['axes'][2]['nominal_steps_per_um'] = 819.2
    else:
        profile['axes'][0]['motor_reference']['backlash_steps'] = 100
    with pytest.raises(ValidationError):
        HardwareProfile.model_validate(profile)
