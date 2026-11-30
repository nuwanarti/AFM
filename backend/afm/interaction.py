"""Labels derived from sampled force/contact/motion, never from a rendered schematic."""


def interaction_state(reading, phase, safe_z, tolerance_nm):
    """Classify one observed interaction; physical contact remains a detector estimate.

    Adhesion requires tensile force while attachment is indicated. Detached
    attraction alone is not labelled adhesion. Fully retracted means the declared
    clearance coordinate has been reached with no indicated contact.
    """
    if reading.get("contact"):
        if reading["force_nn"] < 0:
            return "adhesive"
        return "retracting" if phase == "retract" else "touching"
    if phase in {"constant height", "hold"}:
        return "contact_lost"
    if reading["z_nm"] <= safe_z + tolerance_nm and phase == "retract":
        return "fully_retracted"
    return "retracting" if phase == "retract" else "approaching"
