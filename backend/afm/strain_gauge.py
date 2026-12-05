"""KSG101 request/reply decoding over PyLabLib BasicKinesisDevice; APT Issue 37."""
import struct


def query_payload(device, command, size):
    """Reject wrong message IDs, payload lengths and channels before interpreting a sensor reply."""
    reply = device.query(command, 1)
    if reply.messageID != command + 1 or len(reply.data) != size or struct.unpack_from('<H', reply.data)[0] != 1:
        raise ValueError(f'Malformed KSG101 reply to {command:#06x}.')
    return reply.data


def read_strain_gauge(device):
    """Read mode, hardware full scale, zero flags and signed counts without altering reference or routing."""
    settings = query_payload(device, 0x07DB, 14)
    travel = query_payload(device, 0x0650, 4)
    status = query_payload(device, 0x0660, 10)
    device.send_comm(0x0662)  # Acknowledge the status stream; no output, mode or reference change.
    reading = query_payload(device, 0x07DD, 6)
    mode = {1: 'position', 2: 'voltage', 3: 'force'}.get(struct.unpack_from('<H', settings, 4)[0], 'unknown')
    full_scale_um = struct.unpack_from('<H', travel, 2)[0] / 10
    bits = struct.unpack_from('<I', status, 6)[0]
    counts, smoothed = struct.unpack_from('<hH', reading, 2)
    zeroed, zeroing = bool(bits & 0x10), bool(bits & 0x20)
    position = counts * full_scale_um / 32767 if mode == 'position' and full_scale_um > 0 else None
    return {'position_um': position, 'raw_counts': counts, 'smoothed_raw': smoothed,
            'full_scale_um': full_scale_um, 'mode': mode, 'zeroed': zeroed, 'zeroing': zeroing,
            'valid': position is not None and zeroed and not zeroing,
            'status_bits': f'0x{bits:08x}', 'hub_feedback_channel': struct.unpack_from('<H', settings, 2)[0],
            'conversion': 'Signed TSG_READING × reported MAXTRAVEL / 32767; independent calibration not established.'}
