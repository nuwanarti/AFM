"""Synthetic contact and heat-transfer models, independent of control and storage.

Hertz contact + an adhesive branch is a phenomenological simulator, not a fitted
JKR/DMT model. The thermal model is a lumped RC approximation, not a quantitative
model of a spatially distributed palladium sensor. Parameters are synthetic.
"""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SurfacePoint:
    height_nm: float
    conductivity_w_mk: float
    temperature_c: float
    friction_coefficient: float = 0.25


def surface_at(kind: str, x_um: float, y_um: float) -> SurfacePoint:
    """Evaluate the chosen analytical sample at world coordinates x_um and y_um. Return
    synthetic height in nm, thermal conductivity in W/(m K), and sample temperature in
    Celsius. The same world coordinate describes the same sample independently of scan
    size or pixel count.
    """
    if kind == "grating":
        raised = (x_um % 0.6 < 0.3) and (y_um % 0.6 < 0.3)
        # Rounded manufactured edges avoid an unphysical infinite vertical slope.
        sx = 0.5 + 0.5 * math.tanh(math.sin(2 * math.pi * x_um / 0.6) / 0.18)
        sy = 0.5 + 0.5 * math.tanh(math.sin(2 * math.pi * y_um / 0.6) / 0.18)
        height = 65.0 * sx * sy
        conductivity = 8.0 if raised else 1.4
    elif kind == "particles":
        dx, dy = (x_um + 0.3) % 0.6 - 0.3, (y_um + 0.3) % 0.6 - 0.3
        height = 80 * math.exp(-(dx * dx + dy * dy) / 0.018)
        conductivity = 1.4 + 5 * height / 80
    elif kind == "terrace":
        height = 35 + 17.5 * (1 + math.tanh((x_um - 0.7) / 0.035)) - 35 * (1 + math.tanh((x_um - 1.4) / 0.035))
        conductivity = 1.4 if x_um < 0.7 else 4.0
    else:
        height = 4 * x_um + 2 * y_um
        conductivity = 2.0
    temperature = 23.0 + 25 * math.exp(-((x_um - 1.25) ** 2 + (y_um - 0.9) ** 2) / 0.14)
    # Friction contrast need not coincide with a topographic edge.
    friction = 0.18 if x_um < 1.0 else 0.45
    return SurfacePoint(height, conductivity, temperature, friction)


def contact_force(overlap_nm: float, k_n_m: float, radius_nm: float,
                  modulus_gpa: float, adhesion_nn: float, attached: bool):
    """Solve stage overlap = cantilever deflection + elastic indentation using a bounded
    Hertz contact calculation. k_n_m is cantilever stiffness; modulus_gpa describes
    sample stiffness. On withdrawal, retain an adhesive tensile branch until detachment.
    Return force in nN, indentation in nm, and the new attachment flag; this is a
    synthetic model rather than a calibrated JKR/DMT solution.
    """
    if overlap_nm < 0:
        force = k_n_m * overlap_nm
        if attached and force >= -adhesion_nn:
            return force, 0.0, True
        return 0.0, 0.0, False
    coefficient = (4 / 3) * (modulus_gpa * 1e9 / (1 - 0.3 ** 2)) * math.sqrt(radius_nm * 1e-9)
    lo, hi = 0.0, max(overlap_nm, 1e-9)
    for _ in range(36):
        indentation = (lo + hi) / 2
        elastic_nn = coefficient * (indentation * 1e-9) ** 1.5 * 1e9
        deflection_nm = (elastic_nn - adhesion_nn) / k_n_m
        if indentation + deflection_nm > overlap_nm:
            hi = indentation
        else:
            lo = indentation
    indentation = (lo + hi) / 2
    force = k_n_m * (overlap_nm - indentation)
    return force, indentation, True


def contact_radius_m(radius_nm: float, indentation_nm: float) -> float:
    """Estimate the circular contact radius from tip radius and indentation using a =
    sqrt(R * indentation). Convert nm to metres and impose small numerical floors so the
    thermal spreading-resistance calculation cannot divide by zero.
    """
    return max(math.sqrt(radius_nm * max(indentation_nm, 0.02)) * 1e-9, 1e-9)


def thermal_equilibrium(sample: SurfacePoint, gap_nm: float, attached: bool,
                        indentation_nm: float, tip_radius_nm: float, power_uw: float):
    """Calculate the steady probe temperature in Celsius from heater power and parallel
    heat paths to the 23 C probe base, air gap, and sample. Contact adds interface and
    diffusive spreading resistance 1/(4ka), where k is conductivity and a is contact
    radius. This returns the equilibrium target, not the transient temperature or an
    inferred sample temperature.
    """
    base_g = 1 / 80_000.0
    air_g = 1 / (15e6 + max(gap_nm, 0) * 2e5)
    solid_g = 0.0
    if attached:
        radius = contact_radius_m(tip_radius_nm, indentation_nm)
        spreading_r = 1 / (4 * sample.conductivity_w_mk * radius)
        solid_g = 1 / (1.8e6 + spreading_r)
    sample_g = air_g + solid_g
    return (power_uw * 1e-6 + base_g * 23 + sample_g * sample.temperature_c) / (base_g + sample_g)


def relax(value: float, equilibrium: float, dt_s: float, tau_s: float) -> float:
    """Advance a first-order system toward equilibrium over dt_s using an exponential time
    constant tau_s. Used for both fine-Z settling and thermal memory; no wall-clock time
    or device I/O is involved.
    """
    return equilibrium + (value - equilibrium) * math.exp(-dt_s / tau_s)

def contact_response(overlap_nm, k_n_m, radius_nm, modulus_gpa, adhesion_nn, attached, hamaker_zj):
    """Add bounded dispersion attraction and synthetic snap-in to Hertz/adhesive contact.

    Hamaker energy describes dispersion attraction. The sphere-plane spring
    instability supplies a teaching approximation of snap-in; it is not a fitted
    atomic potential or quantitative JKR/DMT model. Withdrawal retains adhesion
    until its tensile threshold, giving a different pull-off position.
    """
    if attached or overlap_nm >= 0:
        return contact_force(overlap_nm, k_n_m, radius_nm, modulus_gpa, adhesion_nn, attached)
    gap = -overlap_nm
    critical = (hamaker_zj * 0.001 * radius_nm / (3 * k_n_m)) ** (1 / 3)
    snap_gap = min(1.5 * critical, 0.9 * adhesion_nn / k_n_m)
    if gap <= snap_gap:
        return k_n_m * overlap_nm, 0.0, True
    attraction = -hamaker_zj * 0.001 * radius_nm / (6 * max(gap, 0.2) ** 2)
    return max(attraction, -max(adhesion_nn, 0.05) * 0.8), 0.0, False


def lateral_response(sample, normal_force_nn, direction, slope, crosstalk):
    """Return direction-odd Coulomb friction plus direction-even topographic coupling.

    Paired trace/retrace half-difference cancels this simplified edge term. The
    model does not infer real friction coefficients from an uncalibrated detector.
    """
    load = max(0.0, normal_force_nn)
    return -direction * sample.friction_coefficient * load + crosstalk * slope * load
