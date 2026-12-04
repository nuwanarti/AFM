"""Read-only APT commissioning through PyLabLib's FTDI transport.

Only identity and documented request messages are sent. Opening the transport
cycles RTS and clears its buffers, as required by BasicKinesisDevice. No mode,
PID, enable, home, zero, position or voltage SET messages are sent here.
"""
import struct
from .thorlabs import load_thorlabs


def signed_voltage(count):
    """Convert a signed 16-bit detector count to the manual's ±10 V endpoints."""
    return count * 10 / (32768 if count < 0 else 32767)


def decode_quad_readings(data):
    """Validate subtype 3 and decode raw KPA counts with explicit voltage units.

    Issue 37, Quad_Readings: signed X/Y channels span ±10 V; unsigned SUM
    spans 0..10 V over 0..65535. Do not use PyLabLib 1.4.5's SUM scaling.
    """
    if len(data) != 12 or struct.unpack_from('<H', data)[0] != 3:
        raise ValueError('Malformed Quad_Readings reply: expected subtype 3 and 12 payload bytes.')
    values = struct.unpack_from('<hhHhh', data, 2)
    raw = dict(zip(('xdiff', 'ydiff', 'sum', 'xpos', 'ypos'), values))
    volts = {name: (value * 10 / 65535 if name == 'sum' else signed_voltage(value))
             for name, value in raw.items()}
    return {'raw_counts': raw, 'signals_v': volts,
            'conversion': 'APT issue 37 Quad_Readings; SUM 0..65535 = 0..10 V',
            'coordinate_convention': 'protocol X/Y; no library X sign inversion'}


def quad_readings(device):
    """Request detector subtype 3 through PyLabLib and return validated raw/scaled channels."""
    return decode_quad_readings(device.query(0x0871, 3).data)


def _quad_word(device, subtype):
    """Read one documented quadrant subtype containing a single unsigned word."""
    data = device.query(0x0871, subtype).data
    if len(data) != 4 or struct.unpack_from('<H', data)[0] != subtype:
        raise ValueError(f'Malformed detector subtype {subtype} reply.')
    return struct.unpack_from('<H', data, 2)[0]


def _channel_data(device, command, size):
    """Validate the reply length and channel of a single-channel KPZ query."""
    data = device.query(command, 1).data
    if len(data) != size or struct.unpack_from('<H', data)[0] != 1:
        raise ValueError(f'Malformed channel 1 reply for 0x{command:04x}.')
    return data


def read_kpz(device):
    """Read KPZ101 output settings without altering the source, mode or enable state."""
    mode_reply = device.query(0x0641, 1)
    if mode_reply.param1 != 1 or mode_reply.param2 not in (1, 2, 3, 4):
        raise ValueError('Malformed KPZ position-control-mode reply.')
    modes = {1:'open_loop', 2:'closed_loop', 3:'open_loop_smooth', 4:'closed_loop_smooth'}
    settings = _channel_data(device, 0x07D5, 10)
    range_code = struct.unpack_from('<H', settings, 2)[0]
    if range_code not in (1, 2, 3):
        raise ValueError('Unknown KPZ voltage-range code.')
    limit = {1:75, 2:100, 3:150}[range_code]
    raw_voltage = struct.unpack_from('<h', _channel_data(device, 0x0644, 4), 2)[0]
    source = struct.unpack_from('<H', _channel_data(device, 0x0653, 4), 2)[0]
    # KPZ firmware supports the full status update used by PyLabLib. Some units
    # do not answer the older standalone 0x065B status-bits request.
    status = struct.unpack_from('<I', _channel_data(device, 0x0660, 10), 6)[0]
    return {'channel':1, 'control_mode':modes[mode_reply.param2],
            'voltage_range_v':limit, 'output_voltage_count':raw_voltage,
            'command_voltage_v':raw_voltage / 32767 * limit,
            'input_source_bits':source, 'software_only':source == 0,
            'status_bits':f'0x{status:08x}',
            'physical_displacement_nm':None,
            'note':'Commanded voltage is not a measured displacement or total external-input voltage.'}


def inspect_device(serial, library, timeout_s=2, *, is_rack_system=False):
    """Open one generic transport, verify identity, query recognized models, and always close.

    Unknown models receive identity requests only. A timeout ends this device's
    probe; other discovered devices can still be inspected. Never guess axes from
    serial prefixes or open a motor constructor during discovery.
    """
    device = library.BasicKinesisDevice(serial, timeout=timeout_s, is_rack_system=is_rack_system)
    result = {'serial':serial, 'ok':False, 'addressing':'rack' if is_rack_system else 'standalone'}
    try:
        info = device.get_device_info()
        result['identity'] = dict(info._asdict())
        serial_matches = str(info.serial_no) == serial
        result['reported_serial_matches_usb'] = serial_matches
        # Rack motherboards can report a generic chassis identity rather than
        # their FTDI USB serial. Preserve both; this does not verify axis routing.
        rack_model = info.model_no.upper().startswith(('BSC', 'BPC', 'BBD', 'MST', 'MPZ'))
        if not serial_matches and not (is_rack_system and rack_model):
            raise ValueError('Device identity does not match the requested USB serial.')
        if not serial_matches:
            result['identity_note'] = 'Rack chassis serial differs from the FTDI USB serial; channel mapping remains unverified.'
        model = info.model_no.upper().strip()
        if model == 'KPZ101':
            result['piezo'] = read_kpz(device)
        elif model in {'KPA101', 'TPA101', 'TQD001'}:
            result['detector'] = quad_readings(device)
            mode = _quad_word(device, 7)
            if mode not in (1, 2, 3, 4):
                raise ValueError('Unknown detector operating mode.')
            result['detector']['mode'] = {1:'monitor', 2:'open_loop', 3:'closed_loop', 4:'auto_loop'}[mode]
        else:
            result['note'] = 'Identity only: no model-specific readout or movement was requested.'
        result['ok'] = True
    except Exception as error:
        result['error'] = f'{type(error).__name__}: {error}'
    finally:
        try:
            device.close()
        except Exception as error:
            result['ok'] = False
            result['close_error'] = str(error)
    return result


def probe(serials=None, *, timeout_s=2, module_loader=load_thorlabs):
    """Enumerate and inspect real USB controllers sequentially; retain per-device failures."""
    library = module_loader()
    found = [{'serial':str(serial), 'description':description}
             for serial, description in library.list_kinesis_devices()]
    requested = serials if serials is not None else [item['serial'] for item in found]
    results = []
    for serial in requested:
        try:
            result = inspect_device(serial, library, timeout_s)
            if not result['ok'] and 'identity' not in result and 'close_error' not in result:
                # Retry identity only at the documented rack motherboard address,
                # after closing the first handle. Never retry a motor/voltage SET.
                first_error = result.get('error')
                result = inspect_device(serial, library, timeout_s, is_rack_system=True)
                result['standalone_identity_error'] = first_error
            results.append(result)
        except Exception as error:
            results.append({'serial':serial, 'ok':False, 'error':f'{type(error).__name__}: {error}'})
    return {'source':'pylablib_hardware', 'devices_found':found, 'devices':results,
            'ok':bool(results) and all(item['ok'] for item in results),
            'motion_requested':False, 'physical_clearance_verified':False}
