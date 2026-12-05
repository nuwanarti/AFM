"""Explicit controller/channel mapping. Device steps are never assumed to be nm."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class HardwareModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class ControllerConfig(HardwareModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    driver: Literal["KinesisMotor", "KinesisPiezoMotor", "KinesisPiezoController", "KinesisQuadDetector", "KSG101"]
    serial: str = Field(pattern=r"^[0-9]{8}$")
    is_rack_system: bool = False
    channels: tuple[int, ...] = (1,)
    detector_writes: bool = False
    sensor_axis: Literal['x', 'y', 'z'] | None = None
    sensor_zero_writes: bool = False
    paired_piezo_axis: str | None = None

    @model_validator(mode="after")
    def valid_controller(self):
        """Reject placeholder serials, invalid/duplicate channels, detector rack arguments
        unsupported by PyLabLib, or detector-write flags on a motor. Return the
        validated immutable controller configuration before any USB library is loaded.
        """
        if self.serial == "00000000":
            raise ValueError("Replace the placeholder serial number before enabling hardware.")
        if not self.channels or len(set(self.channels)) != len(self.channels) or any(c < 1 or c > 4 for c in self.channels):
            raise ValueError("Controller channels must be distinct integers from 1 to 4.")
        if self.driver == "KinesisQuadDetector" and (self.is_rack_system or self.channels != (1,)):
            raise ValueError("KinesisQuadDetector does not accept rack/channel constructor arguments.")
        if self.detector_writes and self.driver != "KinesisQuadDetector":
            raise ValueError("detector_writes applies only to a quadrant detector.")
        if self.driver == 'KSG101':
            if self.is_rack_system or self.channels != (1,) or self.sensor_axis is None:
                raise ValueError('KSG101 requires a named sensor_axis and standalone channel 1.')
            if self.sensor_zero_writes and not self.paired_piezo_axis:
                raise ValueError('Sensor zeroing requires its verified paired piezo axis.')
        elif self.sensor_axis is not None or self.sensor_zero_writes or self.paired_piezo_axis is not None:
            raise ValueError('Sensor mapping and zero permission apply only to KSG101.')
        return self


class MotorReference(HardwareModel):
    """Recorded native settings required before a referenced screw motor can move."""
    home_direction: Literal[1, 2]
    home_limit_switch: Literal[1, 4]
    home_offset_steps: int = Field(strict=True, ge=-2147483648, le=2147483647)
    cw_hard_limit: int = Field(strict=True, ge=1, le=6)
    ccw_hard_limit: int = Field(strict=True, ge=1, le=6)
    backlash_steps: int = Field(strict=True, ge=0, le=2147483647)
    max_velocity_native: int = Field(strict=True, gt=0, le=2147483647)
    max_acceleration_native: int = Field(strict=True, gt=0, le=2147483647)
    max_home_velocity_native: int = Field(strict=True, gt=0, le=2147483647)


class AxisConfig(HardwareModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    controller: str
    channel: int = Field(default=1, ge=1, le=4)
    unit: Literal["steps", "V"]
    minimum: float
    maximum: float
    max_increment: float = Field(gt=0)
    writable: bool = False
    write_lock_reason: str | None = Field(default=None, min_length=1, max_length=400)
    manual_voltage_readback_tolerance_v: float | None = Field(default=None, gt=0, le=0.1)
    manual_voltage_settle_s: float = Field(default=0, ge=0, le=2)
    motor_reference: MotorReference | None = None
    nominal_steps_per_um: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def valid_bounds(self):
        """Require ordered travel bounds, integer step envelopes for motor axes, and
        voltage limits within 0 to 150 V. Return this axis configuration; limits remain
        native controller units and imply no nanometre calibration.
        """
        if self.minimum >= self.maximum:
            raise ValueError("Axis minimum must be below maximum.")
        if self.writable and self.write_lock_reason is not None:
            raise ValueError("A writable axis cannot carry a write-lock reason.")
        if self.unit != "V" and (self.manual_voltage_readback_tolerance_v is not None or self.manual_voltage_settle_s):
            raise ValueError("Manual voltage verification settings apply only to voltage axes.")
        if self.unit == "steps" and any(v != int(v) for v in (self.minimum, self.maximum, self.max_increment)):
            raise ValueError("Step limits and increments must be whole numbers.")
        if self.unit == "V" and not (0 <= self.minimum < self.maximum <= 150):
            raise ValueError("Piezo voltage limits must be within 0 to 150 V.")
        if self.unit != "steps" and (self.motor_reference is not None or self.nominal_steps_per_um is not None):
            raise ValueError("Motor reference and nominal step scale apply only to step axes.")
        if self.motor_reference and self.maximum - self.minimum <= 2 * self.motor_reference.backlash_steps:
            raise ValueError("Motor envelope must leave clearance for backlash compensation.")
        return self


class HardwareProfile(HardwareModel):
    controllers: tuple[ControllerConfig, ...] = Field(min_length=1)
    axes: tuple[AxisConfig, ...] = ()
    motion_timeout_s: float = Field(default=10, ge=0.1, le=120)
    manual_voltage_limit_v: float = Field(default=15, gt=0, le=75)
    acquisition: "AcquisitionCalibration | None" = None

    @model_validator(mode="after")
    def valid_mapping(self):
        """Validate the complete controller-to-axis graph. Require unique controller
        IDs/serials and axis IDs, existing channels, the correct unit for each driver,
        and one logical axis per physical channel. Shared controllers use multiple axis
        channels instead of duplicate USB connections.
        """
        devices = {c.id: c for c in self.controllers}
        if len(devices) != len(self.controllers) or len({c.serial for c in self.controllers}) != len(self.controllers):
            raise ValueError("Each physical serial must have one controller entry; share it using axis channels.")
        if len({a.id for a in self.axes}) != len(self.axes):
            raise ValueError("Axis IDs must be unique.")
        seen = set()
        sensors = [c.sensor_axis for c in self.controllers if c.driver == 'KSG101']
        if len(set(sensors)) != len(sensors):
            raise ValueError('Each strain-gauge sensor axis must have a unique mapping.')
        by_axis = {a.id: a for a in self.axes}
        for controller in self.controllers:
            if controller.paired_piezo_axis is not None:
                paired = by_axis.get(controller.paired_piezo_axis)
                if paired is None or devices.get(paired.controller) is None or devices[paired.controller].driver != 'KinesisPiezoController':
                    raise ValueError('Sensor pairing must reference an existing piezo voltage axis.')
        for axis in self.axes:
            controller = devices.get(axis.controller)
            if controller is None or axis.channel not in controller.channels:
                raise ValueError(f"Axis {axis.id} references an unknown controller/channel.")
            expected = "V" if controller.driver == "KinesisPiezoController" else "steps"
            if controller.driver in {"KinesisQuadDetector", "KSG101"} or axis.unit != expected:
                raise ValueError(f"Axis {axis.id}: use {expected} for {controller.driver}; a detector is not an axis.")
            if controller.driver == "KinesisMotor" and axis.writable and axis.motor_reference is None:
                raise ValueError("Writable KinesisMotor axes require a commissioned motor_reference.")
            if controller.driver != "KinesisMotor" and axis.motor_reference is not None:
                raise ValueError("motor_reference applies only to KinesisMotor screw axes.")
            key = (axis.controller, axis.channel)
            if key in seen:
                raise ValueError("A controller channel can belong to only one logical axis.")
            seen.add(key)
        if self.acquisition is not None:
            calibration = self.acquisition
            by_axis = {a.id: a for a in self.axes}
            mapped = (calibration.x, calibration.y, calibration.z)
            if len({a.axis for a in mapped}) != 3:
                raise ValueError("Acquisition XYZ must map to three distinct axes.")
            for item in mapped:
                axis = by_axis.get(item.axis)
                if axis is None or not axis.writable:
                    raise ValueError("Every acquisition axis must exist and be explicitly writable.")
                if axis.unit == "V" and axis.maximum > calibration.stage_voltage_limit_v:
                    raise ValueError("Acquisition voltage envelope exceeds the configured stage limit (at most 75 V).")
                if not axis.minimum <= item.zero_native <= axis.maximum:
                    raise ValueError("Calibrated coordinate origin is outside the native envelope.")
            detector = devices.get(calibration.detector)
            if detector is None or detector.driver != "KinesisQuadDetector":
                raise ValueError("Acquisition requires a configured KinesisQuadDetector.")
        return self


class RelativeMove(HardwareModel):
    distance_steps: int = Field(strict=True, ge=-2147483647, le=2147483647)


class VoltageCommand(HardwareModel):
    voltage_v: float = Field(ge=0, le=150)


class DetectorPID(HardwareModel):
    p: float = Field(ge=0, le=1)
    i: float = Field(ge=0, le=1)
    d: float = Field(ge=0, le=1)


class DetectorMode(HardwareModel):
    mode: Literal["monitor", "open_loop", "closed_loop", "auto_loop"]


class SensorZeroCommand(HardwareModel):
    """Require an explicit request before replacing an established sensor reference."""
    re_reference: bool = Field(default=False, strict=True)

class AxisCalibration(HardwareModel):
    """Map a calibrated coordinate in nm to one native controller channel."""
    axis: str
    nm_per_unit: float
    zero_native: float

    @model_validator(mode="after")
    def nonzero_scale(self):
        """Reject an undefined coordinate conversion, including an unknown direction."""
        if self.nm_per_unit == 0:
            raise ValueError("Axis calibration nm_per_unit must be nonzero and signed for the installed direction.")
        return self


class AcquisitionCalibration(HardwareModel):
    """Explicit physical acquisition settings; no defaults constitute measured calibration."""
    enabled: bool = False
    manual_clearance_verified: bool = False
    software_force_control_verified: bool = False
    x: AxisCalibration
    y: AxisCalibration
    z: AxisCalibration
    detector: str
    normal_zero_v: float
    normal_nm_per_v: float = Field(gt=0)
    normal_sign: Literal[-1, 1] = 1
    spring_constant_n_m: float = Field(gt=0)
    lateral_zero_v: float = 0
    lateral_sign: Literal[-1, 1] = 1
    lateral_nn_per_v: float | None = Field(default=None, gt=0)
    retract_nm: float = Field(default=-320, ge=-900, le=500)
    minimum_sum_v: float = Field(default=0.2, gt=0)
    contact_threshold_nn: float = Field(default=0.05, gt=0)
    settle_s: float = Field(default=0.02, ge=0, le=1)
    stage_voltage_limit_v: float = Field(default=75, gt=0, le=75)


HardwareProfile.model_rebuild()
