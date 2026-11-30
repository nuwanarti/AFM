"""Virtual instrument adapter and its minimal replaceable control interface."""
from typing import Protocol
import random

from .models import ScanConfig
from .physics import contact_response, lateral_response, relax, surface_at, thermal_equilibrium


class InstrumentFault(RuntimeError):
    pass


class MotionAdapter(Protocol):
    def move_xy(self, x_um: float, y_um: float) -> None:
        """Declare detached-tip lateral positioning in micrometres. Implementations must
        enforce their own travel limits and clearance checks.
        """
        ...
    def set_fine_z(self, z_nm: float) -> None:
        """Declare a fine-Z target command in nanometres. Commanding a target does not
        imply that the actuator has already settled.
        """
        ...
    def retract(self) -> bool:
        """Declare a retraction request and return whether clearance could be verified. A
        failed communication path must not claim successful retraction.
        """
        ...
    def read(self, dt_s: float) -> dict:
        """Declare a sensor sample after advancing by dt_s. Return a dictionary of channels
        with explicit units; this minimal protocol is not the complete interface
        currently used by the scan engine.
        """
        ...


class SimulatedMicroscope:
    backend = "simulation"

    def __init__(self, config: ScanConfig):
        """Create a fresh virtual instrument from ScanConfig. Seed reproducible noise,
        initialize detached stage gaps and fine Z, set the thermal starting temperature,
        and enable heater power only for active thermal mode. No hardware library or USB
        connection is used.
        """
        self.config = config
        self.rng = random.Random(config.seed)
        self.x_um = config.origin_x_um
        self.y_um = config.origin_y_um
        self.fine_z_nm = -400.0
        self.target_z_nm = -400.0
        self.coarse_gap_nm = 10_000.0
        self.intermediate_gap_nm = 1000.0
        self.attached = False
        self.time_s = 0.0
        self.probe_temperature_c = 23.0
        self.power_uw = config.probe_power_uw if config.thermal_mode == "active" else 0.0
        self.injected_fault = "none"
        self.scan_direction = 0
        self.metadata = {"kind": "synthetic", "deflection_sensitivity_nm_v": 50,
                         "lateral_sensitivity_nn_v": config.lateral_sensitivity_nn_v,
                         "thermal_sensitivity_v_k": 0.01, "ambient_c": 23,
                         "sample_temperature_inferred": False}

    def position(self):
        """Return current virtual XYZ, coarse/intermediate gaps, attachment state and
        communication-verification flag. This reads state without advancing simulated
        time or changing the instrument.
        """
        return {"x_um": self.x_um, "y_um": self.y_um, "z_nm": self.fine_z_nm,
                "coarse_gap_nm": self.coarse_gap_nm, "intermediate_gap_nm": self.intermediate_gap_nm,
                "contact": self.attached, "position_verified": self.injected_fault != "communication"}

    def move_xy(self, x_um: float, y_um: float):
        """Move to absolute virtual X/Y coordinates in micrometres only while the tip is
        detached. Raise InstrumentFault if lateral movement would drag an attached tip,
        then delegate the travel-bound check to scan_xy.
        """
        if self.attached:
            raise InstrumentFault("Lateral move requires verified tip clearance.")
        self.scan_xy(x_um, y_um)

    def scan_xy(self, x_um: float, y_um: float):
        """Update absolute virtual X/Y within the -10 to 20 micrometre envelope. This
        lower-level method permits contact motion for the raster strategy; the engine
        must run force feedback around those moves.
        """
        if not (-10 <= x_um <= 20 and -10 <= y_um <= 20):
            raise InstrumentFault("XY travel envelope exceeded.")
        if abs(x_um - self.x_um) > 1e-12:
            self.scan_direction = (1 if x_um > self.x_um else -1) if self.attached else 0
        self.x_um, self.y_um = x_um, y_um

    def set_fine_z(self, z_nm: float):
        """Validate and store a virtual fine-Z target in nm. Reject communication loss,
        injected Z limits, or targets outside -900 to 500 nm. Actual fine Z approaches
        this target during subsequent read calls.
        """
        if self.injected_fault == "communication":
            raise InstrumentFault("Instrument communication timeout; position cannot be verified.")
        if not (-900 <= z_nm <= 500) or self.injected_fault == "z_limit":
            raise InstrumentFault("Fine Z travel limit reached.")
        self.target_z_nm = z_nm

    def retract(self):
        """Use the simulator emergency path to set fine Z to -850 nm and detach
        immediately, bypassing an injected normal Z limit. Return False without claiming
        clearance during an injected communication failure. This behavior represents a
        virtual fixture, not a physical emergency stop.
        """
        if self.injected_fault == "communication":
            return False
        # Independent virtual emergency path bypasses an injected normal Z limit.
        self.target_z_nm = -850.0
        self.fine_z_nm = -850.0
        self.attached = False
        return True

    def read(self, dt_s: float):
        """Advance simulated time by dt_s, relax fine Z, evaluate local sample height and
        drift, solve contact force, and add seeded detector noise. Relax probe
        temperature toward thermal equilibrium and return measured channels plus
        separately named simulation truth. Injected force, optical and communication
        faults alter the corresponding signals.
        """
        if self.injected_fault == "communication":
            raise InstrumentFault("Instrument communication timeout; acquisition stopped.")
        self.time_s += dt_s
        self.fine_z_nm = relax(self.fine_z_nm, self.target_z_nm, dt_s, 0.0005)
        sample = surface_at(self.config.surface, self.x_um, self.y_um)
        drift = self.config.drift_nm_s * self.time_s
        overlap = (self.fine_z_nm + sample.height_nm + drift
                   - self.coarse_gap_nm - self.intermediate_gap_nm)
        force, indentation, self.attached = contact_response(
            overlap, self.config.spring_constant_n_m, self.config.tip_radius_nm,
            self.config.modulus_gpa, self.config.adhesion_nn, self.attached, self.config.hamaker_zj)
        deflection = force / self.config.spring_constant_n_m
        measured_deflection = deflection + self.rng.gauss(0, self.config.noise_nm)
        measured_force = measured_deflection * self.config.spring_constant_n_m
        if self.injected_fault == "force_spike":
            measured_force = self.config.max_force_nn * 1.4
            measured_deflection = measured_force / self.config.spring_constant_n_m
        total = 0.001 if self.injected_fault == "optical_dropout" else 2.5 + self.rng.gauss(0, 0.005)
        equilibrium = thermal_equilibrium(sample, -overlap, self.attached, indentation,
                                           self.config.tip_radius_nm, self.power_uw)
        self.probe_temperature_c = relax(self.probe_temperature_c, equilibrium, dt_s,
                                        self.config.thermal_tau_ms / 1000)
        sensed_c = self.probe_temperature_c + self.rng.gauss(0, 0.002)
        slope = (surface_at(self.config.surface, self.x_um + 0.001, self.y_um).height_nm
                 - surface_at(self.config.surface, self.x_um - 0.001, self.y_um).height_nm) / 2
        lateral_nn = lateral_response(sample, force, self.scan_direction, slope,
                                      self.config.lateral_crosstalk) if self.attached and self.scan_direction else 0.0
        lateral_v = lateral_nn / self.config.lateral_sensitivity_nn_v
        return {
            "time_s": round(self.time_s, 6), "x_um": self.x_um, "y_um": self.y_um,
            "z_nm": self.fine_z_nm, "force_nn": measured_force,
            "deflection_nm": measured_deflection, "deflection_v": measured_deflection / 50,
            "detector_sum_v": total, "probe_temperature_c": sensed_c,
            "thermal_v": (sensed_c - 23) * 0.01, "power_uw": self.power_uw,
            "contact": self.attached, "indentation_nm": indentation,
            "truth_height_nm": sample.height_nm, "truth_temperature_c": sample.temperature_c,
            "truth_conductivity_w_mk": sample.conductivity_w_mk,
            "lateral_v": lateral_v, "lateral_force_nn": lateral_nn,
            "detector_x_v": measured_deflection / 50, "detector_y_v": lateral_v,
            "truth_friction_coefficient": sample.friction_coefficient,
        }

    def close(self):
        """Release acquisition ownership; the simulator has no external handles."""
        return None
