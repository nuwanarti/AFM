"""Validated experiment configuration; all lengths and signals carry explicit units."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ScanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str = Field(default="Calibration grating", min_length=1, max_length=100)
    backend: Literal["simulation", "hardware"] = "simulation"
    mode: Literal["force_volume", "contact_raster", "single_curve", "constant_force", "constant_height", "force_distance"] = "force_volume"
    lateral_force: bool = False
    bidirectional: bool = False
    curve_start_nm: float = Field(default=-120, ge=-400, le=-5)
    curve_end_nm: float = Field(default=15, ge=1, le=100)
    hamaker_zj: float = Field(default=50, ge=1, le=200)
    lateral_sensitivity_nn_v: float = Field(default=10, ge=0.1, le=1000)
    lateral_crosstalk: float = Field(default=0.1, ge=0, le=1)
    surface: Literal["grating", "particles", "terrace", "plane"] = "grating"
    width_um: float = Field(default=2.0, ge=0.1, le=20)
    height_um: float = Field(default=2.0, ge=0.1, le=20)
    origin_x_um: float = Field(default=0, ge=-10, le=10)
    origin_y_um: float = Field(default=0, ge=-10, le=10)
    nx: int = Field(default=24, ge=4, le=64)
    ny: int = Field(default=24, ge=4, le=64)
    setpoint_nn: float = Field(default=3, ge=0.2, le=12)
    max_force_nn: float = Field(default=12, ge=1, le=30)
    clearance_nm: float = Field(default=120, ge=40, le=300)
    approach_step_nm: float = Field(default=2, ge=0.25, le=5)
    dwell_ms: float = Field(default=20, ge=2, le=1000)
    spring_constant_n_m: float = Field(default=0.2, ge=0.05, le=1)
    tip_radius_nm: float = Field(default=35, ge=5, le=100)
    modulus_gpa: float = Field(default=2, ge=0.05, le=50)
    adhesion_nn: float = Field(default=0.6, ge=0, le=3)
    noise_nm: float = Field(default=0.15, ge=0, le=2)
    drift_nm_s: float = Field(default=0.002, ge=0, le=0.05)
    thermal_mode: Literal["active", "passive"] = "active"
    probe_power_uw: float = Field(default=150, ge=0, le=500)
    thermal_tau_ms: float = Field(default=1.6, ge=0.2, le=100)
    excitation_sweep: bool = False
    speed: float = Field(default=100, ge=1, le=1000)
    seed: int = Field(default=42, ge=0, le=2147483647)
    fault: Literal["none", "force_spike", "optical_dropout", "z_limit", "communication"] = "none"
    fault_at_percent: float = Field(default=35, ge=0, le=95)

    @model_validator(mode="after")
    def validate_experiment(self):
        """Validate relationships between already parsed scan settings. Reject a force
        setpoint too close to its limit, an XY area outside the virtual travel envelope,
        or an excitation sweep in passive mode. Return this configuration when valid;
        Pydantic exposes failures as request validation errors.
        """
        if self.setpoint_nn >= self.max_force_nn * 0.8:
            raise ValueError("Force setpoint must be below 80% of the force limit.")
        if self.origin_x_um + self.width_um > 20 or self.origin_y_um + self.height_um > 20:
            raise ValueError("Scan exceeds the virtual XY travel envelope (-10 to 20 µm).")
        if self.thermal_mode == "passive" and self.excitation_sweep:
            raise ValueError("Excitation sweeps require active thermal mode.")
        raster = self.mode in {"contact_raster", "constant_force", "constant_height"}
        if self.excitation_sweep and (raster or self.mode == "force_distance"):
            raise ValueError("Excitation sweeps require force volume or a force-controlled single curve.")
        if (self.lateral_force or self.bidirectional) and not raster:
            raise ValueError("Lateral-force recording and retrace require a contact raster mode.")
        if self.backend == "hardware" and (self.speed != 1 or self.fault != "none" or self.thermal_mode != "passive" or self.excitation_sweep):
            raise ValueError("Hardware acquisition requires speed=1, no injected fault, passive mode and no thermal sweep.")
        return self

    @property
    def point_count(self):
        """Return the expected number of acquired points: one for a center-point force
        curve, otherwise nx times ny, doubled for separately acquired raster retrace.
        Progress reporting and fault-trigger thresholds use this value.
        """
        if self.mode in {"single_curve", "force_distance"}:
            return 1
        return self.nx * self.ny * (2 if self.bidirectional else 1)


class JogCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    axis: Literal["x_um", "y_um", "z_nm"]
    delta: float = Field(ge=-100, le=100)


class CurveLabel(BaseModel):
    label: Literal["unreviewed", "accepted", "suspect", "rejected"]
    note: str = Field(default="", max_length=1000)
