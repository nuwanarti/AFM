"""Contact AFM strategies shared by the virtual and calibrated physical adapters."""
import math


RASTER_MODES = {"contact_raster", "constant_force", "constant_height"}
POINT_MODES = {"single_curve", "force_distance"}


def point_result(manager, value, baseline=None):
    """Build a map result from acquired channels without inventing missing measurements.

    Height is unavailable when a constant-height scan loses contact. Truth fields
    are copied only if the instrument actually supplies simulation truth.
    """
    config = manager.config
    contact = bool(value.get("contact"))
    result = {**manager._current, "height_nm": value["deflection_nm"] - value["z_nm"] if contact else None,
              "force_nn": value["force_nn"], "force_error_nn": value["force_nn"] - config.setpoint_nn,
              "deflection_nm": value["deflection_nm"], "deflection_v": value["deflection_v"],
              "z_nm": value["z_nm"], "contact": contact, "valid": True,
              "probe_temperature_c": value.get("probe_temperature_c"), "thermal_v": value.get("thermal_v"),
              "status": "complete" if contact else "contact_lost", "thermal_jump": None,
              "height_source": "simulation_reconstruction" if manager.instrument.backend == "simulation" else "calibrated_controller_readback"}
    for key in value:
        if key.startswith("truth_"):
            result[key] = value[key]
    if config.lateral_force:
        result.update(lateral_v=value.get("lateral_v"), lateral_force_nn=value.get("lateral_force_nn"))
    if (baseline and config.mode not in RASTER_MODES and config.thermal_mode == "active"
            and isinstance(baseline.get("thermal_v"), (int, float)) and abs(baseline["thermal_v"]) > 1e-5
            and isinstance(value.get("thermal_v"), (int, float))):
        result["thermal_jump"] = (baseline["thermal_v"] - value["thermal_v"]) / baseline["thermal_v"]
    return result


def begin_pixel(manager, idx, row, col, x, y, scan_pass="point", direction=0):
    """Create the current raw-trace buffer and durable map address before a pixel starts."""
    with manager.lock:
        manager.trace = []
        manager.trace_index = idx
        manager._current = {"idx": idx, "row": row, "col": col, "x_um": x, "y_um": y,
                            "scan_pass": scan_pass, "direction": direction}


def save_pixel(manager, result):
    """Commit one result/trace before publishing progress; retain every retrace curve separately."""
    manager.store.save_point(manager.run_id, result["idx"], result, manager.trace)
    with manager.lock:
        manager.points.append(result)
        manager.completed += 1
        manager._current = None
    if manager.completed % manager.config.nx == 0 or manager.config.mode in POINT_MODES:
        manager.log(f"Saved {manager.completed} of {manager.config.point_count} points.")


def lateral_move(manager, x, y, fixed_z=None):
    """Interpolate contact XY motion, checking normal force at each lateral step.

    A fixed_z value disables force corrections and keeps the commanded measurement
    plane constant. Passing None invokes the normal-force feedback strategy.
    """
    stage = manager.instrument
    start_x, start_y = stage.x_um, stage.y_um
    count = max(1, math.ceil(max(abs(x-start_x), abs(y-start_y)) / 0.005))
    for n in range(1, count+1):
        stage.scan_xy(start_x+(x-start_x)*n/count, start_y+(y-start_y)*n/count)
        if fixed_z is None:
            manager._feedback()
        else:
            manager._step("constant height", fixed_z)


def run_raster(manager):
    """Acquire constant-force or constant-height rows, with optional LFM and retrace.

    Constant height locks one Z plane after the initial engagement, including after
    row lifts and pauses. Trace/retrace use distinct IDs. Paired half-differences
    are written on retrace results, preserving the original forward raw data.
    """
    config, stage = manager.config, manager.instrument
    fixed_z = None
    first = True
    forward = {}
    for row in range(config.ny):
        y = config.origin_y_um + row * config.height_um / (config.ny-1)
        directions = (1, -1) if config.bidirectional else (1,)
        for direction in directions:
            columns = range(config.nx) if direction == 1 else range(config.nx-1, -1, -1)
            for col in columns:
                resumed = manager._pause_boundary()
                x = config.origin_x_um + col * config.width_um / (config.nx-1)
                idx = row*config.nx+col + (config.nx*config.ny if direction == -1 else 0)
                begin_pixel(manager, idx, row, col, x, y, "forward" if direction == 1 else "retrace", direction)
                manager._maybe_fault()
                row_start = direction == 1 and col == 0
                if first or resumed or row_start:
                    if stage.attached:
                        manager._retract_curve()
                    stage.move_xy(x, y)
                    if first:
                        manager._approach()
                        manager._feedback()
                        if config.mode == "constant_height":
                            fixed_z = stage.target_z_nm
                            manager.log(f"Constant-height measurement plane locked at {fixed_z:.4f} nm.")
                        first = False
                    elif config.mode == "constant_height":
                        # Return to the SAME plane; never seek a new setpoint on later rows.
                        manager._step("constant height", fixed_z)
                    else:
                        manager._approach()
                else:
                    lateral_move(manager, x, y, fixed_z)
                if config.mode != "constant_height":
                    manager._feedback()
                value = manager._hold()
                result = point_result(manager, value)
                result["measurement_z_nm"] = fixed_z if fixed_z is not None else value["z_nm"]
                key = (row, col)
                if direction == 1:
                    forward[key] = result
                elif config.lateral_force and key in forward:
                    # Turning points and the initial stationary pixel lack paired sliding.
                    result["friction_valid"] = 0 < col < config.nx-1
                    for measured, paired in (("lateral_v", "friction_v"), ("lateral_force_nn", "friction_nn")):
                        a, b = forward[key].get(measured), result.get(measured)
                        result[paired] = (b-a)/2 if result["friction_valid"] and isinstance(a, (int,float)) and isinstance(b, (int,float)) else None
                row_end = col == (0 if direction == -1 else config.nx-1)
                if row_end and direction == directions[-1]:
                    manager._retract_curve()
                save_pixel(manager, result)


def run_force_distance(manager):
    """Record a position-controlled approach/retraction curve with force guards.

    A preliminary guarded approach estimates the contact reference; it remains in
    the raw trace as 'contact reference'. The subsequent displacement ramp has no
    force feedback. Separation is estimated from displacement and deflection, not
    from knowledge of the sample surface. Contact events are sensor estimates on
    physical hardware and exact model state only in simulation.
    """
    config, stage = manager.config, manager.instrument
    x, y = config.origin_x_um+config.width_um/2, config.origin_y_um+config.height_um/2
    begin_pixel(manager, 0, 0, 0, x, y)
    stage.move_xy(x, y)
    manager._maybe_fault()
    manager._approach()
    reference = manager.reading["z_nm"] - manager.reading["deflection_nm"]
    manager._retract_curve()
    for sample in manager.trace:
        sample["phase"] = "contact reference"
    # Keep the phase inspector focused on the programmed ramp, not its preliminary seek.
    manager.interaction_history.clear()
    manager.interaction_examples.clear()
    start, end = reference+config.curve_start_nm, reference+config.curve_end_nm
    count = max(1, math.ceil((end-start)/config.approach_step_nm))
    snap, pull = None, None
    peak = None
    previous_contact = False
    for phase, targets in (
        ("approach", (start+(end-start)*n/count for n in range(count+1))),
        ("retract", (end-(end-start)*n/count for n in range(1,count+1))),
    ):
        for target in targets:
            reading = manager._step(phase, target)
            reading["z_displacement_nm"] = reading["z_nm"]-reference
            reading["separation_estimate_nm"] = reference-reading["z_nm"]+reading["deflection_nm"]
            if phase == "approach" and reading["contact"] and not previous_contact and snap is None:
                snap = reading["z_displacement_nm"]
            if phase == "retract" and previous_contact and not reading["contact"] and pull is None:
                pull = reading["z_displacement_nm"]
            previous_contact = reading["contact"]
            if peak is None or reading["force_nn"] > peak["force_nn"]:
                peak = dict(reading)
    result = point_result(manager, peak)
    result.update(contact_reference_z_nm=reference, snap_in_displacement_nm=snap,
                  pull_off_displacement_nm=pull, curve_complete=snap is not None and pull is not None,
                  pull_off_force_nn=min((r["force_nn"] for r in manager.trace if r["phase"]=="retract"), default=None),
                  event_source="model_contact" if stage.backend=="simulation" else "deflection_threshold_estimate")
    if not result["curve_complete"]:
        manager.log("The programmed curve range did not contain both contact transitions; raw data retained.", "warning")
    manager._retract_curve()
    save_pixel(manager, result)
