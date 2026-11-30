"""Calibrated, explicitly armed PyLabLib adapter for the shared AFM strategies.

This is a slow sampled software controller, not the KPA101 real-time DSP. It does
not perform coarse approach, invent stage calibration, or simulate missing sensors.
"""
import math
import time

from .instruments import InstrumentFault


class HardwareMicroscope:
    """Own a connected gateway during one scan and convert only supplied calibration."""
    backend = "hardware"

    def __init__(self, gateway, config):
        """Validate acquisition readiness before claiming controllers or issuing motion."""
        self.gateway, self.config = gateway, config
        profile = gateway.profile
        calibration = profile.acquisition if profile else None
        if not calibration or not calibration.enabled:
            raise ValueError("Physical acquisition requires an explicitly enabled acquisition calibration profile.")
        if not calibration.manual_clearance_verified or not calibration.software_force_control_verified:
            raise ValueError("Verify the manual fine-scan clearance and sampled software force-control setup before enabling acquisition.")
        if abs(calibration.spring_constant_n_m-config.spring_constant_n_m) > 1e-9:
            raise ValueError("Scan spring constant must match the physical cantilever calibration.")
        self.calibration = calibration
        self.safe_z_nm = calibration.retract_nm
        self._token = object()
        self._start = time.monotonic()
        self._last_read = self._start
        self._last_force = 0.0
        self._z_direction = 0
        self.time_s = 0.0
        self.attached = False
        self.scan_direction = 0
        self.x_um = self.y_um = self.fine_z_nm = self.target_z_nm = 0.0
        self.power_uw = 0.0
        self.metadata = {"kind": "operator_supplied", **calibration.model_dump(),
                         "height_source": "calibrated_controller_readback",
                         "physical_position_verified": False, "sample_temperature_inferred": False,
                         "feedback": "bounded sampled Python loop; not vendor DSP",
                         "thermal_sensor_available": False, "contact_events": "deflection threshold estimates"}
        gateway.claim_scan(self._token)
        try:
            first = self.read(0)
            self.target_z_nm = first["z_nm"]
            self._validate_envelope(config)
        except Exception:
            self.close()
            raise

    def _validate_envelope(self, config):
        """Reject impossible scan extents or clearance coordinates before the first move."""
        axes = {a.id:a for a in self.gateway.profile.axes}
        for mapping, values in ((self.calibration.x,(config.origin_x_um*1000,(config.origin_x_um+config.width_um)*1000)),
                                (self.calibration.y,(config.origin_y_um*1000,(config.origin_y_um+config.height_um)*1000)),
                                (self.calibration.z,(self.safe_z_nm,))):
            axis = axes[mapping.axis]
            for value in values:
                native = mapping.zero_native+value/mapping.nm_per_unit
                if not axis.minimum <= native <= axis.maximum:
                    raise ValueError(f"The calibrated {mapping.axis} scan/clearance coordinate exceeds its native envelope.")

    def prepare_for_scan(self, safe_z):
        """Bind the worker and request only fine-Z clearance; never move coarse motors."""
        self.gateway.bind_scan_thread(self._token)
        self.set_fine_z(safe_z)
        if self.read(0)["contact"]:
            raise InstrumentFault("The declared fine-Z clearance still produces a contact signal.")

    def _drive(self, mapping, coordinate_nm):
        """Convert a calibrated target into bounded native-unit PyLabLib commands."""
        axis, controller, device = self.gateway._axis(mapping.axis)
        target = mapping.zero_native+coordinate_nm/mapping.nm_per_unit
        if axis.unit == "steps":
            target = round(target)
        if not axis.minimum <= target <= axis.maximum:
            raise InstrumentFault(f"Calibrated {mapping.axis} target exceeds its native travel envelope.")
        before = self.gateway._read_axis(axis,controller,device)["value"]
        count = max(1,math.ceil(abs(target-before)/(axis.max_increment*0.99)))
        if count > 1000:
            raise InstrumentFault("Move requires more than 1000 bounded native increments; revise the commissioning envelope.")
        for n in range(1,count+1):
            next_value = before+(target-before)*n/count
            if axis.unit == "V":
                self.gateway.set_voltage(axis.id,next_value)
            else:
                current = self.gateway._read_axis(axis,controller,device)["value"]
                self.gateway.move_relative(axis.id,round(next_value)-int(current))
            if self.calibration.settle_s:
                time.sleep(self.calibration.settle_s)
            # A native sub-move cannot silently bypass normal-force/optical checks.
            self.read(0)

    def position(self):
        """Return cached calibrated readbacks without concurrent USB traffic from snapshots."""
        return {"x_um":self.x_um,"y_um":self.y_um,"z_nm":self.fine_z_nm,
                "coarse_gap_nm":None,"intermediate_gap_nm":None,"contact":self.attached,
                "position_verified":False,"position_source":"calibrated_controller_readback"}

    def move_xy(self,x_um,y_um):
        """Require sensor-estimated detachment for a non-scanning XY reposition."""
        if self.attached:
            raise InstrumentFault("Physical lateral reposition requires declared clearance and no contact signal.")
        self.scan_xy(x_um,y_um)

    def scan_xy(self,x_um,y_um):
        """Command calibrated fine X/Y; the shared worker supplies normal force feedback."""
        self._drive(self.calibration.x,x_um*1000)
        self._drive(self.calibration.y,y_um*1000)

    def set_fine_z(self,z_nm):
        """Command calibrated fine Z through the native envelope and bounded increments."""
        self._z_direction = 1 if z_nm>self.target_z_nm else -1 if z_nm<self.target_z_nm else 0
        self.target_z_nm = z_nm
        self._drive(self.calibration.z,z_nm)

    def read(self,dt_s):
        """Poll real controller/detector replies and convert operator-supplied calibration.

        Time is actual elapsed wall time. USB readouts are sequential, not a
        synchronized NI DAQ stream. Contact is an estimate from deflection, and
        unavailable thermal and truth channels remain absent/None.
        """
        wait = dt_s-(time.monotonic()-self._last_read)
        if wait>0:
            time.sleep(wait)
        snapshot = self.gateway.read()
        axes = {a["id"]:a for a in snapshot["axes"]}
        detector = snapshot["detectors"][self.calibration.detector]
        if detector["mode"] != "monitor":
            raise InstrumentFault("Physical acquisition requires detector monitor mode; another normal-force loop must not compete.")
        signals = detector["signals_v"]
        calibration = self.calibration
        normal_v = (signals["xdiff"]-calibration.normal_zero_v)*calibration.normal_sign
        deflection = normal_v*calibration.normal_nm_per_v
        force = deflection*calibration.spring_constant_n_m
        total = signals["sum"]
        if not all(math.isfinite(v) for v in (force,total,normal_v)):
            raise InstrumentFault("A physical detector reply is nonfinite.")
        if total<calibration.minimum_sum_v or abs(force)>self.config.max_force_nn:
            raise InstrumentFault("Physical optical-signal or normal-force limit exceeded.")
        # This threshold flags a signal, not physical proof of tip attachment.
        self.attached = abs(force)>calibration.contact_threshold_nn
        self._last_force = force
        for name,mapping in (("x_um",calibration.x),("y_um",calibration.y),("fine_z_nm",calibration.z)):
            nm = (axes[mapping.axis]["value"]-mapping.zero_native)*mapping.nm_per_unit
            setattr(self,name,nm/1000 if name.endswith("um") else nm)
        self.time_s = time.monotonic()-self._start
        self._last_read = time.monotonic()
        lateral = (signals["ydiff"]-calibration.lateral_zero_v)*calibration.lateral_sign
        return {"time_s":self.time_s,"x_um":self.x_um,"y_um":self.y_um,"z_nm":self.fine_z_nm,
                "force_nn":force,"deflection_nm":deflection,"deflection_v":normal_v,
                "detector_sum_v":total,"detector_x_v":signals["xdiff"],"detector_y_v":signals["ydiff"],
                "contact":self.attached,"contact_estimated":True,"lateral_v":lateral,
                "lateral_force_nn":lateral*calibration.lateral_nn_per_v if calibration.lateral_nn_per_v else None,
                "thermal_v":None,"probe_temperature_c":None,"power_uw":0.0}

    def retract(self):
        """Request calibrated fine-Z clearance and verify only the sensor-based estimate."""
        try:
            self.set_fine_z(self.safe_z_nm)
            reading = self.read(0)
            return abs(reading["force_nn"]) < self.calibration.contact_threshold_nn
        except Exception:
            return False

    def close(self):
        """Release controller ownership while leaving the explicit USB session connected."""
        self.gateway.release_scan(self._token)
