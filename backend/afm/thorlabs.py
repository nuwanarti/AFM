"""Thorlabs command/reply adapter using PyLabLib, independent of AFM physics.

No import, enumeration, connection, homing, enabling or motion occurs at startup.
An explicit hardware-enabled service, valid profile and connect request are required.
Tests inject a fake Thorlabs module; production always loads pylablib.devices.Thorlabs.
"""
from collections import deque
from importlib import metadata
import math
import struct
import sys
import threading
import time

from .hardware_config import HardwareProfile
from .instruments import InstrumentFault


def load_thorlabs():
    """Import and return the real pylablib.devices.Thorlabs module only when communication
    is requested. Convert missing packages or native-library load errors into an
    actionable InstrumentFault. This function itself does not enumerate or connect
    devices.
    """
    try:
        from pylablib.devices import Thorlabs
    except (ImportError, OSError) as error:
        raise InstrumentFault(
            "PyLabLib could not load. Install requirements-hardware.txt in this Python environment; "
            "Windows USB communication also requires the FTDI drivers. " + str(error)
        ) from error
    return Thorlabs


def _record(value):
    """Convert a PyLabLib named tuple to a JSON-friendly dictionary that preserves signal
    names. Pass through other already serializable values; never reinterpret tuple
    positions as height or temperature.
    """
    return dict(value._asdict()) if hasattr(value, "_asdict") else value


class ThorlabsCommunication:
    """One lock owns all serial traffic, including shared multi-channel controllers."""

    def __init__(self, profile: HardwareProfile | None = None, *, enabled=False, module_loader=load_thorlabs):
        """Store the validated optional profile, explicit enable flag and injectable module
        loader. Initialize the shared serial lock, empty device registry, fault latch
        and recent-event buffer. Do not load PyLabLib, enumerate devices or open USB.
        """
        self.profile = profile
        self.enabled = enabled
        self._loader = module_loader
        self._module = None
        self._devices = {}
        self._lock = threading.RLock()
        self._fault = None
        self._events = deque(maxlen=40)
        self._scan_token = None
        self._scan_thread = None
        self._last_voltage_attempt = None

    def status(self):
        # Metadata lookup does not import PyLabLib or open the FTDI driver.
        """Return library metadata, enable/configuration/connection state, controller
        mapping, fault and recent events. Package-version lookup does not import
        PyLabLib or perform device I/O. Report acquisition readiness and exclusive
        scan ownership without polling physical devices.
        """
        try:
            version = metadata.version("pylablib")
        except metadata.PackageNotFoundError:
            version = None
        with self._lock:
            return {"library": "pylablib.devices.Thorlabs", "library_version": version,
                    "enabled": self.enabled, "configured": self.profile is not None,
                    "connected": bool(self._devices), "fault": self._fault,
                    "scan_backend": "calibrated_hardware" if self._scan_token is not None else "idle",
                    "acquisition_calibration": self.profile.acquisition.model_dump() if self.profile and self.profile.acquisition else None,
                    "hardware_scanning_available": bool(self.enabled and self._devices and self.profile and self.profile.acquisition
                        and self.profile.acquisition.enabled and self.profile.acquisition.manual_clearance_verified
                        and self.profile.acquisition.software_force_control_verified and not self._fault),
                    "scan_active": self._scan_token is not None,
                    "last_voltage_attempt": dict(self._last_voltage_attempt) if self._last_voltage_attempt else None,
                    "manual_voltage_limit_v": self.profile.manual_voltage_limit_v if self.profile else 15,
                    "methods": ["constant_force", "constant_height", "force_distance", "force_volume", "single_curve"],
                    "controllers": [c.model_dump() for c in self.profile.controllers] if self.profile else [],
                    "axes": [a.model_dump() for a in self.profile.axes] if self.profile else [],
                    "events": list(self._events)}

    def _require_enabled(self):
        """Reject physical communication unless the service was explicitly enabled. This
        guard also blocks USB discovery during the normal simulation-only launch.
        """
        if not self.enabled:
            raise InstrumentFault("Physical communication is disabled. Start with --enable-hardware and --hardware-profile when ready.")

    def _library(self):
        """Check the explicit enable flag, lazily load the Thorlabs module once and return
        the cached module. Tests replace the loader with fake drivers; production uses
        PyLabLib.
        """
        self._require_enabled()
        if self._module is None:
            self._module = self._loader()
        return self._module

    def discover(self):
        """Under the serial lock, enumerate PyLabLib Kinesis serial numbers/descriptions on
        Windows only. Require enabled communication and wrap discovery failures as
        InstrumentFault. This does not connect the configured controllers.
        """
        with self._lock:
            self._require_enabled()
            if self._scan_token is not None:
                raise InstrumentFault("Discovery is unavailable while acquisition owns the controllers.")
            if sys.platform != "win32":
                raise InstrumentFault("Automatic Kinesis discovery is supported here only on Windows.")
            try:
                return [{"serial": str(serial), "description": description}
                        for serial, description in self._library().list_kinesis_devices()]
            except Exception as error:
                raise InstrumentFault(f"PyLabLib device discovery failed: {error}") from error

    def connect(self):
        """Open each configured physical controller exactly once with its driver-specific
        constructor arguments, register motor channels and read device identity. Read
        the initial axis/detector state without issuing motion or changing control
        modes. Roll back all opened handles if any connection or initial read fails.
        """
        with self._lock:
            self._require_enabled()
            if self._devices:
                raise InstrumentFault("Disconnect the existing hardware session first.")
            if self.profile is None:
                raise InstrumentFault("A validated controller profile is required.")
            library = self._library()
            opened = {}
            try:
                for config in self.profile.controllers:
                    constructor = getattr(library, 'BasicKinesisDevice' if config.driver == 'KSG101' else config.driver)
                    if config.driver == "KinesisQuadDetector":
                        device = constructor(config.serial)  # no is_rack_system keyword in PyLabLib
                    else:
                        kwargs = {"is_rack_system": config.is_rack_system}
                        if config.driver == "KinesisMotor":
                            kwargs["scale"] = "step"
                        device = constructor(config.serial, **kwargs)
                    opened[config.id] = device
                    if config.driver == "KinesisMotor":
                        device.set_supported_channels(list(config.channels))
                    if config.driver == "KinesisPiezoMotor":
                        if not set(config.channels).issubset(device.get_all_channels()):
                            raise InstrumentFault(f"{config.id}: configured channel is not supported.")
                    # Read identity only. No enable, home, PID, loop mode or output changes.
                    info = device.get_device_info()
                    if config.driver == 'KSG101' and (str(info.serial_no) != config.serial or info.model_no.upper().strip() != 'KSG101'):
                        raise InstrumentFault('Strain-gauge controller identity does not match the mapped KSG101.')
                self._devices = opened
                self._fault = None
                self._events.append("Connected through PyLabLib; no motion or control mode changes requested.")
                return self.read()
            except Exception as error:
                for device in reversed(list(opened.values())):
                    try:
                        device.close()
                    except Exception:
                        pass
                self._devices = {}
                self._fault = f"Connection failed: {error}"
                raise InstrumentFault(self._fault) from error

    def _require_session(self, *, allow_fault=False):
        """Require enabled communication and at least one connected controller. Normally
        reject a latched fault until disconnect/reconnect; allow_fault permits best-
        effort stop requests even after communication trouble.
        """
        self._require_enabled()
        if self._scan_token is not None and self._scan_thread != threading.get_ident() and not allow_fault:
            raise InstrumentFault("The acquisition worker owns the controllers; stop the scan before manual commands.")
        if not self._devices:
            raise InstrumentFault("The Thorlabs controllers are disconnected.")
        if self._fault and not allow_fault:
            raise InstrumentFault("Hardware communication fault is latched. Disconnect and reconnect before continuing: " + self._fault)

    def _axis(self, axis_id):
        """Resolve a logical axis ID into its validated axis configuration, controller
        configuration and shared live device handle. Require a healthy session and
        reject unknown axis names before sending commands.
        """
        self._require_session()
        axis = next((a for a in self.profile.axes if a.id == axis_id), None)
        if axis is None:
            raise ValueError(f"Unknown hardware axis: {axis_id}")
        controller = next(c for c in self.profile.controllers if c.id == axis.controller)
        return axis, controller, self._devices[axis.controller]

    @staticmethod
    def _axis_read(axis, config, device):
        """Read one controller channel and label its native readback: motor controller
        steps, open-loop piezo step counter, or commanded voltage. Include status flags
        and reject nonfinite values. Always leave physical displacement unverified; this
        function does not convert native units to nm.
        """
        kwargs = {"channel": axis.channel}
        status = device.get_status(**kwargs)
        if config.driver == "KinesisPiezoController":
            value = device.get_output_voltage(units="V", **kwargs)
            kind = "controller_output_voltage"
            electrical = {"selected_voltage_range_v": device.get_voltage_range(**kwargs),
                          "voltage_source": list(device.get_voltage_source(**kwargs))}
        elif config.driver == "KinesisMotor":
            value = device.get_position(scale=False, **kwargs)
            kind = "controller_steps"
            electrical = {}
        else:
            value = device.get_position(**kwargs)
            kind = "open_loop_step_counter"
            electrical = {}
        if not math.isfinite(float(value)):
            raise InstrumentFault("Controller returned a nonfinite axis value.")
        return {"id": axis.id, "value": value, "unit": axis.unit,
                "readback_kind": kind, "status": list(status), "physical_position_verified": False, **electrical}

    def _read_axis(self, axis, config, device):
        """Wrap a single-axis read so any device/readback error latches a communication
        fault with an unverified-position message. Re-raise InstrumentFault so the API
        returns a controlled failure and later writes are blocked.
        """
        try:
            return self._axis_read(axis, config, device)
        except Exception as error:
            self._fault = f"{axis.id}: readback failed; physical position unverified: {error}"
            raise InstrumentFault(self._fault) from error

    def read(self, *, allow_fault=False):
        """Read every configured axis and named quadrant-detector signals, mode and PID
        under one serial lock. Return a hardware-source snapshot without inferring
        sample temperature. Latch failures and require reconnection before further
        normal operations. Explicit diagnostic reads may preserve an existing fault
        while obtaining fresh signals; they never release acquisition ownership.
        """
        with self._lock:
            if allow_fault and self._scan_token is not None and self._scan_thread != threading.get_ident():
                raise InstrumentFault("The acquisition worker owns the controllers; diagnostic reads are unavailable.")
            self._require_session(allow_fault=allow_fault)
            try:
                configs = {c.id: c for c in self.profile.controllers}
                axes = [self._read_axis(a, configs[a.controller], self._devices[a.controller]) for a in self.profile.axes]
                detectors, strain_gauges = {}, {}
                for config in self.profile.controllers:
                    if config.driver == 'KSG101':
                        from .strain_gauge import read_strain_gauge
                        strain_gauges[config.id] = {'axis': config.sensor_axis, **read_strain_gauge(self._devices[config.id])}
                    if config.driver == "KinesisQuadDetector":
                        device = self._devices[config.id]
                        from .commissioning import quad_readings
                        reading = quad_readings(device)
                        # Preserve the library X convention used by existing calibration.
                        if device._invert_xdiff:
                            reading['signals_v']['xdiff'] *= -1
                            reading['signals_v']['xpos'] *= -1
                        reading['coordinate_convention'] = 'PyLabLib X sign convention; protocol SUM scaling'
                        detectors[config.id] = {**reading,
                                                "mode": device.get_operation_mode(),
                                                "pid": _record(device.get_pid_parameters())}
                return {"source": "pylablib_hardware", "axes": axes, "detectors": detectors, 'strain_gauges': strain_gauges,
                        "sample_temperature_c": None, "physical_position_verified": False}
            except Exception as error:
                self._fault = f"Read failed: {error}"
                raise InstrumentFault(self._fault) from error

    @staticmethod
    def _guard_motion_status(status):
        """Reject step motion when controller flags report an active move, limit, homing,
        interlock or relevant error. Inspect membership in PyLabLib status strings
        rather than searching an assumed text status.
        """
        forbidden = {"hw_bk_lim", "hw_fw_lim", "sw_bk_lim", "sw_fw_lim", "motion_error", "instr_error",
                     "interlock", "overtemp", "error", "current_limit", "encoder_fault", "overcurrent",
                     "moving_bk", "moving_fw", "jogging_bk", "jogging_fw", "homing", "active"}
        if forbidden.intersection(status):
            raise InstrumentFault("Move refused due to controller status: " + ", ".join(status))

    def move_relative(self, axis_id, distance_steps: int):
        """Validate a writable step axis, integer increment, controller status and target
        envelope, then issue driver-specific PyLabLib move_by and wait_move with a
        bounded timeout. Never implicitly enable an inertial piezo channel. Read back
        the counter; a failure requests stop on that axis and latches a fault without
        retrying the move.
        """
        with self._lock:
            axis, config, device = self._axis(axis_id)
            if not axis.writable or axis.unit != "steps":
                raise ValueError("This axis is not enabled for step motion in the hardware profile.")
            if type(distance_steps) is not int or abs(distance_steps) > axis.max_increment:
                raise ValueError("Move must be a whole number of steps within the configured increment limit.")
            before = self._read_axis(axis, config, device)
            self._guard_motion_status(before["status"])
            target = before["value"] + distance_steps
            if not axis.minimum <= before['value'] <= axis.maximum or not axis.minimum <= target <= axis.maximum:
                raise ValueError("Move would exceed the configured controller-step envelope.")
            if config.driver == 'KinesisMotor':
                self._guard_motor_reference(axis, config, device, before, target)
            try:
                kwargs = {"channel": axis.channel}
                if config.driver == "KinesisMotor":
                    kwargs["scale"] = False
                else:
                    # Avoid PyLabLib's default implicit channel enabling.
                    if axis.channel not in device.get_enabled_channels():
                        raise ValueError("Piezo motor channel must already be enabled by the operator.")
                    kwargs["auto_enable"] = False
                device.move_by(distance_steps, **kwargs)
                device.wait_move(channel=axis.channel, timeout=self.profile.motion_timeout_s)
                result = self._read_axis(axis, config, device)
                self._guard_motion_status(result["status"])
                if result['value'] != target:
                    raise InstrumentFault('Motor counter did not reach the requested target; no retry will be sent.')
                self._events.append(f"{axis_id}: relative move {distance_steps} controller steps.")
                return result
            except Exception as error:
                try:
                    device.stop(channel=axis.channel, sync=False)
                except Exception:
                    pass
                self._fault = f"{axis_id}: motion failed; stop requested, physical position unverified: {error}"
                raise InstrumentFault(self._fault) from error

    def _guard_motor_reference(self, axis, config, device, before, target):
        """Read reference, speed, software limits and backlash before each screw command.

        Never home, enable or repair settings here. Refuse changed settings and retain
        a backlash margin around the target. A malformed or lost reply latches a fault
        before any motion SET is sent. Native counters do not measure stage travel.
        """
        reference = axis.motor_reference
        if reference is None or not {'enabled', 'homed'}.issubset(before['status']):
            raise ValueError('Screw motion requires a commissioned reference and an enabled, homed motor.')
        channel = 1 if config.is_rack_system else axis.channel
        values = {}
        try:
            for name, command, size, fmt in (
                ('home', 0x0441, 14, '<HHii'), ('limits', 0x0424, 16, '<HHiiH'),
                ('velocity', 0x0414, 14, '<iii'), ('backlash', 0x043B, 6, '<i'),
            ):
                reply = device.query(command, channel, dest=('channel', axis.channel))
                if reply.messageID != command + 1 or len(reply.data) != size or struct.unpack_from('<H', reply.data)[0] != channel:
                    raise ValueError('Malformed motor parameter reply: ' + name)
                values[name] = struct.unpack_from(fmt, reply.data, 2)
        except Exception as error:
            self._fault = f'{axis.id}: reference read failed; no move sent: {error}'
            raise InstrumentFault(self._fault) from error
        direction, switch, home_velocity, offset = values['home']
        if (direction, switch, offset) != (reference.home_direction, reference.home_limit_switch, reference.home_offset_steps):
            raise ValueError('Motor homing settings changed; re-establish the commissioned reference before moving.')
        if not 0 < home_velocity <= reference.max_home_velocity_native:
            raise ValueError('Motor homing speed exceeds the commissioned limit.')
        if values['limits'] != (reference.cw_hard_limit, reference.ccw_hard_limit, axis.maximum, axis.minimum, 3):
            raise ValueError('Motor travel settings changed; verified bounds and profiled-stop software limits are required.')
        minimum_velocity, acceleration, maximum_velocity = values['velocity']
        if not (minimum_velocity == 0 and 0 < acceleration <= reference.max_acceleration_native
                and 0 < maximum_velocity <= reference.max_velocity_native):
            raise ValueError('Motor velocity or acceleration exceeds the commissioned limit.')
        if values['backlash'] != (reference.backlash_steps,):
            raise ValueError('Motor backlash settings changed; no move sent.')
        if not axis.minimum + reference.backlash_steps <= target <= axis.maximum - reference.backlash_steps:
            raise ValueError('Motor target lacks clearance for backlash compensation.')

    def set_voltage(self, axis_id, voltage_v):
        """Validate a writable voltage axis, absolute bounds, increment size, enabled open-
        loop mode, software-only source and selected voltage range. Send
        set_output_voltage in volts and read back the command value. Do not infer
        displacement, alter voltage-source settings or silently enable an output.
        """
        with self._lock:
            axis, config, device = self._axis(axis_id)
            if not axis.writable or axis.unit != "V":
                raise ValueError("This axis is not enabled for voltage output in the hardware profile.")
            if not math.isfinite(voltage_v) or not axis.minimum <= voltage_v <= axis.maximum:
                raise ValueError("Voltage is outside the configured envelope.")
            if self._scan_token is None and voltage_v > self.profile.manual_voltage_limit_v:
                raise ValueError(f"Manual voltage exceeds the profile limit of {self.profile.manual_voltage_limit_v:g} V.")
            attempt = None
            try:
                before = self._read_axis(axis, config, device)
                # Ignore floating-point subtraction noise, not controller quantization
                # or a genuinely larger requested change.
                if abs(voltage_v - before["value"]) > axis.max_increment + 1e-10:
                    raise ValueError("Voltage change exceeds the configured increment limit.")
                kwargs = {"channel": axis.channel}
                if "enabled" not in before["status"] or "closed_loop" in before["status"]:
                    raise ValueError("Voltage output requires an enabled piezo in open loop.")
                if set(before["voltage_source"]) != {"software"}:
                    raise ValueError("Set the voltage source to software in the controller before using this command.")
                selected_range = before["selected_voltage_range_v"]
                if self._scan_token is None and selected_range > 75:
                    raise ValueError("Manual AFM control requires a controller range no greater than 75 V; verify the stage and controller settings.")
                if voltage_v > selected_range:
                    raise ValueError("Voltage exceeds the controller's selected range.")
                attempt = {"axis": axis_id, "requested_voltage_v": voltage_v,
                    "before_voltage_v": before["value"], "reported_voltage_v": None,
                    "difference_v": None, "outcome": "sending", "detail": None}
                self._last_voltage_attempt = attempt
                device.set_output_voltage(voltage_v, units="V", **kwargs)
                # Commissioned manual channels may need their output monitor to settle.
                # Acquisition retains its separate calibrated timing and strict check.
                if self._scan_token is None and axis.manual_voltage_settle_s:
                    time.sleep(axis.manual_voltage_settle_s)
                result = self._read_axis(axis, config, device)
                self._last_voltage_attempt.update(reported_voltage_v=result["value"],
                    difference_v=result["value"]-voltage_v)
                tolerance = device.get_voltage_range(**kwargs) / 32767 * 2
                if self._scan_token is None and axis.manual_voltage_readback_tolerance_v is not None:
                    tolerance = axis.manual_voltage_readback_tolerance_v
                attempt.update(tolerance_v=tolerance)
                if abs(result['value'] - voltage_v) > tolerance:
                    raise InstrumentFault(f'Piezo voltage readback differs: requested {voltage_v:.6g} V, '
                        f'controller reported {result["value"]:.6g} V; output unverified. No retry sent.')
                self._last_voltage_attempt.update(outcome="within_readback_tolerance")
                self._events.append(f"{axis_id}: set output to {voltage_v:g} V; displacement is uncalibrated.")
                return result
            except Exception as error:
                if isinstance(error, ValueError) and attempt is None:
                    raise  # Validation failed before SET; no output was requested.
                if attempt and attempt["outcome"] == "sending":
                    attempt.update(outcome="failed", detail=str(error))
                self._fault = f"{axis_id}: voltage communication failed; output unverified: {error}"
                raise InstrumentFault(self._fault) from error

    def zero_strain_gauge(self, controller_id, *, re_reference=False):
        """Zero one explicitly permitted sensor once, with stationary motors and all mapped piezos at zero/open loop.

        Never change drive outputs or mode to satisfy this guard. Hold the shared I/O lock
        until the zero flag is verified, or latch a fault on an uncertain command outcome.
        Replacing an existing reference needs explicit re_reference=True and an observed
        new zero cycle, so an old zeroed flag cannot be mistaken for completion.
        """
        from .strain_gauge import read_strain_gauge
        with self._lock:
            self._require_session()
            config = next((c for c in self.profile.controllers if c.id == controller_id), None)
            if config is None or config.driver != 'KSG101' or not config.sensor_zero_writes:
                raise ValueError('Sensor zeroing is not enabled for this reader.')
            configs = {c.id: c for c in self.profile.controllers}
            for axis in self.profile.axes:
                before = self._read_axis(axis, configs[axis.controller], self._devices[axis.controller])
                if axis.unit == 'steps':
                    self._guard_motion_status(before['status'])
                elif (abs(before['value']) > .01 or 'closed_loop' in before['status']
                      or set(before['voltage_source']) != {'software'}):
                    raise ValueError('Sensor zeroing requires all mapped piezos at 0 V, open loop and software-only input.')
            device = self._devices[controller_id]
            before = read_strain_gauge(device)
            if before['zeroed'] and not re_reference:
                raise ValueError('This sensor is already zeroed; its existing reference is preserved.')
            if before['mode'] != 'position' or before['zeroing'] or before['full_scale_um'] <= 0:
                raise ValueError('Sensor must be in position mode with a valid range and no zeroing in progress.')
            try:
                device.send_comm(0x0658, param1=1)
                deadline = time.monotonic() + 20
                reference_reset_observed = not before['zeroed']
                while time.monotonic() < deadline:
                    result = read_strain_gauge(device)
                    reference_reset_observed |= result['zeroing'] or not result['zeroed']
                    if reference_reset_observed and result['valid']:
                        self._events.append(f'{controller_id}: sensor reference zero verified; no drive change requested.')
                        return self.read()
                    time.sleep(.25)
                raise InstrumentFault('Sensor zero was not verified within 20 seconds; no retry sent.')
            except Exception as error:
                self._fault = f'{controller_id}: sensor zero outcome unverified; no retry sent: {error}'
                raise InstrumentFault(self._fault) from error

    def configure_detector(self, controller_id, *, pid=None, mode=None):
        """Require a healthy session and detector-write permission. Validate normalized PID
        gains in 0 to 1 and allowed operation modes, apply explicitly supplied settings,
        and return a fresh hardware snapshot. Latch driver failures; changing a loop
        mode may affect a physical controller output.
        """
        with self._lock:
            self._require_session()
            config = next((c for c in self.profile.controllers if c.id == controller_id), None)
            if config is None or config.driver != "KinesisQuadDetector" or not config.detector_writes:
                raise ValueError("Detector writes are not enabled for this controller.")
            if pid is not None and (set(pid) != {"p", "i", "d"} or any(not math.isfinite(v) or not 0 <= v <= 1 for v in pid.values())):
                raise ValueError("PyLabLib detector PID gains must be between 0 and 1.")
            if mode is not None and mode not in {"monitor", "open_loop", "closed_loop", "auto_loop"}:
                raise ValueError("Unknown detector operation mode.")
            try:
                device = self._devices[controller_id]
                if pid is not None:
                    device.set_pid_parameters(**pid)
                if mode is not None:
                    device.set_operation_mode(mode)
                self._events.append(f"{controller_id}: detector settings updated.")
                return self.read()
            except Exception as error:
                self._fault = f"Detector communication failed: {error}"
                raise InstrumentFault(self._fault) from error

    def stop(self):
        """Send nonblocking best-effort stop requests to all mapped step-motor channels,
        including during a latched fault. Hold voltage-driven piezos because they have
        no motor stop command. Return per-axis request outcomes and explicitly leave
        physical stopping unverified.
        """
        with self._lock:
            self._require_session(allow_fault=True)
            result = {}
            for axis in self.profile.axes:
                if axis.unit == "V":
                    result[axis.id] = "voltage held; no motor stop command exists"
                    continue
                try:
                    self._devices[axis.controller].stop(channel=axis.channel, sync=False)
                    result[axis.id] = "stop requested; physical stop unverified"
                except Exception as error:
                    result[axis.id] = f"stop request failed: {error}"
            self._events.append("Motor stop requests sent. No automatic retraction or piezo voltage change.")
            return {"axes": result, "physical_stop_verified": False}

    def disconnect(self, *, stop_motors=True):
        """Request motor stops when connected, then close all opened device handles in
        reverse order and collect close errors. Clear the session registry without
        changing piezo voltage or detector mode. Read-only CLI sessions can explicitly
        close handles with stop_motors=False to avoid sending stop commands.
        Report disconnection while leaving
        physical tip clearance unverified.
        """
        with self._lock:
            if self._scan_token is not None:
                raise InstrumentFault("Stop acquisition before disconnecting its controllers.")
            errors = []
            # Stopping controller-driven motion does not establish tip clearance.
            if self._devices and stop_motors and any(a.writable and a.unit == 'steps' for a in self.profile.axes):
                self.stop()
            for key, device in reversed(list(self._devices.items())):
                try:
                    device.close()
                except Exception as error:
                    errors.append(f"{key}: {error}")
            self._devices = {}
            self._fault = "; ".join(errors) if errors else None
            self._events.append("Disconnected. Physical tip clearance is unverified.")
            return {"disconnected": True, "close_errors": errors, "retraction_verified": False}

    def claim_scan(self, token):
        """Reserve the connected session for one acquisition adapter without moving it."""
        with self._lock:
            self._require_session()
            if self._scan_token is not None:
                raise InstrumentFault("A physical acquisition already owns this session.")
            self._scan_token, self._scan_thread = token, threading.get_ident()

    def bind_scan_thread(self, token):
        """Transfer the reservation from the request thread to its acquisition worker."""
        with self._lock:
            if self._scan_token is not token:
                raise InstrumentFault("The acquisition session reservation was lost.")
            self._scan_thread = threading.get_ident()

    def release_scan(self, token):
        """Release only the caller's acquisition reservation, preserving the USB session."""
        with self._lock:
            if self._scan_token is token:
                self._scan_token = self._scan_thread = None
