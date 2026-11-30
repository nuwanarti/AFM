"""Single-owner acquisition worker and experiment state machine.

The API never issues motion concurrently with the worker. Pausing occurs only at
a retracted boundary; cancellation and faults retain completed and partial curves.
"""
from collections import deque
from copy import deepcopy
import math
import threading
import time

from .instruments import InstrumentFault, SimulatedMicroscope
from .models import ScanConfig
from .acquisition_methods import RASTER_MODES, point_result, run_raster, run_force_distance
from .storage import RunStore, utc_now
from .interaction import interaction_state


ACTIVE_STATES = {"approaching", "running", "pausing", "paused", "stopping"}


class Cancelled(Exception):
    pass


def grid_coordinates(config: ScanConfig):
    """Yield (idx, row, col, x_um, y_um) for each requested sample. A single curve uses the
    area center. Force volume reverses alternate rows; contact raster always scans each
    row forward. idx remains the row-major map address even when traversal order
    reverses.
    """
    if config.mode in {"single_curve", "force_distance"}:
        yield 0, 0, 0, config.origin_x_um + config.width_um / 2, config.origin_y_um + config.height_um / 2
        return
    for row in range(config.ny):
        # Force volume uses serpentine traversal. Raster lifts and returns each line.
        columns = range(config.nx - 1, -1, -1) if config.mode == "force_volume" and row % 2 else range(config.nx)
        for column in columns:
            yield row * config.nx + column, row, column, config.origin_x_um + column * config.width_um / (config.nx - 1), config.origin_y_um + row * config.height_um / (config.ny - 1)


class ExperimentManager:
    def __init__(self, store: RunStore, hardware_factory=None):
        """Create the shared acquisition manager, synchronization primitives, idle state,
        default virtual instrument and initial reading. Keep live points, traces and a
        bounded event buffer in memory while RunStore owns durable records. No
        acquisition worker starts here.
        """
        self.store = store
        self.hardware_factory = hardware_factory
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.resume_event = threading.Event()
        self.resume_event.set()
        self.worker = None
        self.state = "idle"
        self.message = "Simulator ready. Configure an experiment to begin."
        self.config = ScanConfig()
        self.instrument = SimulatedMicroscope(self.config)
        self.reading = self.instrument.read(0.002)
        self.run_id = None
        self.points = []
        self.trace = []
        self.trace_index = 0
        self.interaction_history = deque(maxlen=600)
        self.interaction_examples = {}
        self.events = deque(maxlen=120)
        self.completed = 0
        self.peak_force = 0.0
        self.retraction_verified = True
        self.pause_requested = False
        self._wall_target = time.monotonic()
        self._steps = 0
        self._fault_fired = False
        self._current = None

    def log(self, message, level="info"):
        """Timestamp an event in UTC, append it to the live event buffer under the manager
        lock, and persist it when a run exists. Events explain state changes and
        acquisition outcomes to both the UI and exported run metadata.
        """
        entry = {"time": utc_now(), "level": level, "message": message}
        with self.lock:
            self.events.append(entry)
        if self.run_id:
            self.store.event(self.run_id, level, message)

    def snapshot(self):
        """Return a deep-copied, internally consistent view of live state under the lock.
        Include configuration, progress, channels, trace, events and virtual position so
        HTTP/WebSocket readers cannot mutate acquisition state.
        """
        with self.lock:
            return deepcopy({"backend": self.instrument.backend, "state": self.state, "message": self.message,
                             "run_id": self.run_id, "config": self.config.model_dump(), "points": self.points,
                             "trace": self.trace, "trace_index": self.trace_index, "events": list(self.events),
                             "interaction_history": list(self.interaction_history), "interaction_examples": self.interaction_examples,
                             "completed": self.completed, "total": self.config.point_count,
                             "peak_force_nn": self.peak_force, "reading": self.reading,
                             "position": self.instrument.position(), "retraction_verified": self.retraction_verified,
                             "simulation_time_s": self.instrument.time_s})

    def start(self, config: ScanConfig):
        """Reject overlapping runs/faults and prepare the explicitly selected adapter.
        Validate physical readiness without fallback, create a durable run, clear live
        buffers and launch the sole acquisition worker. Release a candidate adapter
        if initial reads or storage fail before worker startup. Return the run ID.
        """
        with self.lock:
            if self.state in ACTIVE_STATES or (self.worker and self.worker.is_alive()):
                raise ValueError("An experiment is already active.")
            if self.state == "fault":
                raise ValueError("Reset the simulator after a fault before starting another run.")
            if config.backend == "hardware":
                if self.hardware_factory is None:
                    raise ValueError("Hardware acquisition is not configured; no fallback to simulation is performed.")
                candidate = self.hardware_factory(config)
            else:
                candidate = SimulatedMicroscope(config)
            try:
                initial = candidate.read(0.002)
                run_id = self.store.create(config.model_dump())
            except Exception:
                candidate.close()
                raise
            self.instrument.close()
            self.config, self.instrument, self.reading, self.run_id = config, candidate, initial, run_id
            self.points, self.trace = [], []
            self.interaction_history.clear()
            self.interaction_examples.clear()
            self.events.clear()
            self.completed, self.peak_force = 0, 0.0
            self.cancel.clear()
            self.resume_event.set()
            self.pause_requested = False
            self.retraction_verified = False
            self._fault_fired = False
            self._current = None
            self._steps = 0
            self._wall_target = time.monotonic()
            self.state, self.message = "approaching", ("Preparing calibrated fine scanner" if config.backend == "hardware" else "Initializing virtual coarse approach")
            self.worker = threading.Thread(target=self._run, daemon=True, name="afm-acquisition")
            self.worker.start()
            return self.run_id

    def control(self, action):
        """Validate pause/resume/stop against worker state and request cooperative changes.
        With no worker, reset returns to simulation; retract requests clearance from
        the selected adapter. Reset never repairs or proves clearance on hardware.
        Record accepted actions in the event log.
        """
        with self.lock:
            if action == "pause":
                if self.state not in {"approaching", "running"}:
                    raise ValueError("Only an acquiring experiment can be paused.")
                self.pause_requested = True
                self.state, self.message = "pausing", "Finishing the current point, then retracting to pause"
            elif action == "resume":
                if self.state != "paused":
                    raise ValueError("The experiment is not paused.")
                self.pause_requested = False
                self.resume_event.set()
            elif action == "stop":
                if self.state not in ACTIVE_STATES:
                    raise ValueError("No active experiment to stop.")
                self.state, self.message = "stopping", "Stopping acquisition and requesting retraction"
                self.cancel.set()
                self.resume_event.set()
            elif action in {"reset", "retract"}:
                if self.state in ACTIVE_STATES or (self.worker and self.worker.is_alive()):
                    raise ValueError("Stop the active experiment first.")
                if action == "reset":
                    self.instrument.close()
                    self.config = self.config.model_copy(update={"backend": "simulation"})
                    self.instrument = SimulatedMicroscope(self.config)
                    self.reading = self.instrument.read(0.002)
                    self.state, self.message = "idle", "Virtual instrument reset; saved runs are retained"
                    self.retraction_verified = True
                else:
                    self.retraction_verified = self.instrument.retract()
                    self.message = "Tip retracted" if self.retraction_verified else "Retraction unverified: communication unavailable"
            else:
                raise ValueError("Unknown control action.")
        self.log(f"Operator requested {action}.")

    def jog(self, axis, delta):
        """Apply a manual relative virtual move only between acquisitions and outside fault
        state. X/Y increments are micrometres and Z increments are nm. Acquire a 10 ms
        virtual sample and apply force/optical guards; a failed guard requests
        retraction and enters fault state.
        """
        with self.lock:
            if self.state in ACTIVE_STATES or self.state == "fault":
                raise ValueError("Manual motion is available only when the simulator is idle or finished.")
            stage = self.instrument
            if stage.backend != "simulation":
                raise ValueError("Simulator jog controls cannot move a physical instrument. Use explicit hardware controls.")
            if axis == "z_nm":
                stage.set_fine_z(stage.target_z_nm + delta)
            else:
                stage.move_xy(stage.x_um + (delta if axis == "x_um" else 0), stage.y_um + (delta if axis == "y_um" else 0))
            reading = stage.read(0.01)
            try:
                self._check(reading)
            except InstrumentFault:
                self.retraction_verified = stage.retract()
                self.state = "fault"
                raise
            self.reading = reading

    def _check(self, reading):
        """Reject low optical sum or excessive absolute normal force in a sampled reading.
        The physical adapter additionally enforces its calibrated detector threshold.
        These software checks are not an autonomous hardware interlock.
        """
        if reading["detector_sum_v"] < 0.2:
            raise InstrumentFault("Optical signal lost: detector sum below 0.2 V.")
        if abs(reading["force_nn"]) > self.config.max_force_nn:
            raise InstrumentFault(f"Force limit exceeded ({reading['force_nn']:.2f} nN).")

    def _step(self, phase, target=None, dt=0.002, record=True):
        """Perform one acquisition tick: check cancellation, optionally command fine Z,
        advance/read the selected adapter, label the observed interaction, update live
        channels/peak force, and optionally retain raw/history/representative samples. Apply force/optical guards and pace wall time
        in batches using speed. Return the reading; virtual dynamics use dt, not browser
        timing.
        """
        if self.cancel.is_set():
            raise Cancelled()
        with self.lock:
            if target is not None:
                self.instrument.set_fine_z(target)
            reading = self.instrument.read(dt)
            reading["phase"] = phase
            reading["interaction_state"] = interaction_state(reading, phase, self.safe_z, self.config.approach_step_nm/2)
            self.reading = reading
            self.peak_force = max(self.peak_force, abs(reading["force_nn"]))
            if record:
                self.trace.append(reading)
                self.interaction_history.append(dict(reading))
                state = reading["interaction_state"]
                previous = self.interaction_examples.get(state)
                if previous is None or (state == "adhesive" and reading["force_nn"] < previous["force_nn"]) or (state == "touching" and reading["force_nn"] > previous["force_nn"]):
                    self.interaction_examples[state] = dict(reading)
            self._steps += 1
        self._check(reading)
        # Pace in batches: simulated dynamics never depend on browser or wall timing.
        self._wall_target += dt / self.config.speed
        if self._steps % 32 == 0:
            delay = min(0.05, max(0, self._wall_target - time.monotonic()))
            if delay and self.cancel.wait(delay):
                raise Cancelled()
        return reading

    @property
    def safe_z(self):
        # The simulator fixture declares a 200 nm maximum topographic envelope.
        """Return the scan retraction target in nm: -(200 + clearance_nm). The 200 nm
        allowance comes from the virtual sample fixture; it is not measured or
        calibrated clearance for a physical microscope.
        """
        if self.instrument.backend == "hardware":
            return self.instrument.safe_z_nm
        return -200 - self.config.clearance_nm

    def _retract_curve(self):
        """Record gradual fine-Z withdrawal down to safe_z, using smaller steps while
        contact persists and larger steps after detachment. Take a final sample, verify
        detachment, and mark retraction verified. Raise a fault if attachment remains.
        """
        while self.instrument.target_z_nm > self.safe_z:
            step = self.config.approach_step_nm if self.reading["contact"] else 15
            self._step("retract", max(self.safe_z, self.instrument.target_z_nm - step))
        self._step("retract", self.safe_z)
        if self.instrument.attached:
            raise InstrumentFault("Retraction failed to verify detachment.")
        self.retraction_verified = True

    def _engage(self):
        """Prepare physical fine-Z clearance or initialize the virtual approach sequence.
        Physical setup never automates coarse motion. Simulation clears the coarse gap, advancing
        eight 10 ms samples, then clearing the intermediate gap and settling fine Z for
        another eight samples. Publish running status and log the handoff to fine-Z
        scanning. These are simulated state changes, not motor commands.
        """
        if self.instrument.backend == "hardware":
            self.instrument.prepare_for_scan(self.safe_z)
            self.reading = self.instrument.read(0.002)
            self._check(self.reading)
            self.state, self.message = "running", "Acquiring calibrated physical AFM channels"
            self.log("Physical fine scanner prepared. Coarse approach was not automated; software force feedback is bounded and quasi-static.")
            self.store.finish(self.run_id, "running", self._summary())
            return
        self.log("Simulation initialized: synthetic calibration and seed recorded.")
        self.instrument.coarse_gap_nm = 0.0
        for _ in range(8):
            self._step("coarse approach", record=False, dt=0.01)
        self.log("Virtual coarse approach complete; intermediate stage owns the next approach.")
        self.instrument.intermediate_gap_nm = 0.0
        self.instrument.set_fine_z(self.safe_z)
        for _ in range(8):
            self._step("intermediate approach", record=False, dt=0.01)
        self.log("Intermediate approach complete; fine Z owns contact and scanning.")
        with self.lock:
            if not self.pause_requested:
                self.state = "running"
            self.message = "Acquiring approach–retraction curves" if self.config.mode != "contact_raster" else "Acquiring constant-force raster"
        self.store.finish(self.run_id, "running", self._summary())

    def _approach(self):
        """Advance fine Z by approach_step_nm until measured force reaches setpoint_nn.
        Track and return the last detached reading as the thermal baseline. Every step
        checks guards/cancellation; give up after 2400 iterations if contact force never
        reaches the target.
        """
        baseline = self.reading
        for _ in range(2400):
            reading = self._step("approach", self.instrument.target_z_nm + self.config.approach_step_nm)
            if not reading["contact"]:
                baseline = reading
            if reading["force_nn"] >= self.config.setpoint_nn:
                return baseline
        raise InstrumentFault("Approach timed out without reaching the force setpoint.")

    def _feedback(self):
        """Run a bounded sampled force servo for the selected adapter. Compare force with its
        setpoint and adjust Z by at most 2 nm per correction until contact and the
        noise-aware force tolerance are satisfied. Raise a fault after 500 iterations;
        this is not the manufacturer's real-time DSP PID implementation.
        """
        for _ in range(500):
            reading = self._step("feedback")
            error = self.config.setpoint_nn - reading["force_nn"]
            if reading["contact"] and abs(error) < max(0.12, self.config.noise_nm * self.config.spring_constant_n_m * 3):
                return
            correction = max(-2, min(2, 0.7 * error / self.config.spring_constant_n_m))
            self._step("feedback", self.instrument.target_z_nm + correction)
        raise InstrumentFault("Force-feedback settling timed out.")

    def _hold(self):
        """Sample a stationary contact for at least two 2 ms ticks and at least the
        configured dwell duration. Average force, deflection, fine Z, probe temperature
        and thermal voltage over the latter half, retaining the remaining fields from
        the last sample. Return this per-pixel measurement.
        """
        count = max(2, math.ceil(self.config.dwell_ms / 2))
        readings = [self._step("hold") for _ in range(count)]
        selected = readings[-max(2, count // 2):]
        averaged = dict(selected[-1])
        for key in ("force_nn", "deflection_nm", "deflection_v", "z_nm", "probe_temperature_c", "thermal_v", "lateral_v", "lateral_force_nn"):
            values = [r[key] for r in selected if isinstance(r.get(key), (int, float))]
            averaged[key] = sum(values) / len(values) if values else None
        return averaged

    def _sweep(self):
        """Record optional active-probe excitation at 25%, 50% and 100% of the initial
        heater power, holding each level for the configured dwell. Restore the original
        power after normal completion. Sweep samples extend the raw trace; the map value
        was measured before the sweep.
        """
        original = self.instrument.power_uw
        for fraction in (0.25, 0.5, 1):
            self.instrument.power_uw = original * fraction
            for _ in range(max(2, math.ceil(self.config.dwell_ms / 2))):
                self._step("excitation sweep")
        self.instrument.power_uw = original

    def _pause_boundary(self):
        """If pause is pending, retract the virtual tip, persist paused status and wait on
        the resume event while still checking cancellation. On resume, reset wall pacing
        and persist running status. Return True so the scan loop reapproaches before
        measuring the next pixel.
        """
        if not self.pause_requested:
            return False
        if not self.instrument.retract():
            raise InstrumentFault("Pause retraction could not be verified.")
        self.retraction_verified = True
        self.resume_event.clear()
        with self.lock:
            self.state, self.message = "paused", "Paused with tip retracted; completed data saved"
        self.store.finish(self.run_id, "paused", self._summary())
        self.log("Paused at a retracted boundary.")
        while not self.resume_event.wait(0.05):
            if self.cancel.is_set():
                raise Cancelled()
        if self.cancel.is_set():
            raise Cancelled()
        self._wall_target = time.monotonic()
        with self.lock:
            self.state, self.message = "running", "Acquisition resumed"
        self.store.finish(self.run_id, "running", self._summary())
        self.log("Acquisition resumed from verified clearance.")
        return True

    def _maybe_fault(self):
        """Arm the selected simulated fault once completed-point progress reaches the
        configured percentage. This changes the virtual instrument fault flag; the
        normal acquisition guards and error handling detect its consequences.
        """
        if (not self._fault_fired and self.config.fault != "none"
                and self.completed >= math.floor(self.config.point_count * self.config.fault_at_percent / 100)):
            self.instrument.injected_fault = self.config.fault
            self._fault_fired = True
            self.log(f"Injected simulator scenario: {self.config.fault}.", "warning")

    def _summary(self):
        """Build the serializable run summary containing completed/total points, peak
        force, elapsed virtual time, retraction verification and the current message.
        Used for paused, running and terminal database updates.
        """
        return {"completed": self.completed, "total": self.config.point_count,
                "backend": self.instrument.backend, "calibration": self.instrument.metadata,
                "interaction_examples": self.interaction_examples,
                "peak_force_nn": self.peak_force, "simulation_time_s": self.instrument.time_s,
                "retraction_verified": self.retraction_verified, "message": self.message}

    def _run(self):
        """Own the acquisition from engagement to terminal cleanup. Traverse the grid using
        the selected scan strategy, acquire force/thermal traces, reconstruct per-point
        results, and save each point before increasing progress. Convert cancellation to
        stopped and exceptions to fault; finally request retraction, retain partial
        traces, and persist the terminal outcome.
        """
        # Default to success; cancellation/errors change the outcome before final cleanup.
        outcome = "completed"
        try:
            # Phase 1: hand the virtual approach from coarse/intermediate offsets to fine Z.
            self._engage()
            handled = self.config.mode in RASTER_MODES or self.config.mode == "force_distance"
            if self.config.mode in RASTER_MODES:
                run_raster(self)
            elif self.config.mode == "force_distance":
                run_force_distance(self)
            needs_approach = True
            last_row = -1
            # Phase 2: acquire one durable pixel at a time in the chosen traversal order.
            coordinates = () if handled else grid_coordinates(self.config)
            for idx, row, col, x, y in coordinates:
                if self._pause_boundary():
                    needs_approach = True
                with self.lock:
                    self.trace = []
                    self.trace_index = idx
                    self._current = {"idx": idx, "row": row, "col": col, "x_um": x, "y_um": y}
                # Force volume lifts at every pixel; raster retains contact within each row.
                raster = self.config.mode == "contact_raster"
                if not raster or row != last_row or needs_approach:
                    if self.instrument.attached:
                        self._retract_curve()
                    self.instrument.move_xy(x, y)
                    needs_approach = True
                else:
                    # Interpolate the lateral movement; validate every force sample.
                    start_x = self.instrument.x_um
                    steps = max(1, math.ceil(abs(x - start_x) / 0.005))
                    for n in range(1, steps + 1):
                        self.instrument.scan_xy(start_x + (x - start_x) * n / steps, y)
                        self._feedback()
                self._maybe_fault()
                # Phase 3: engage if needed, settle force, then measure the stationary contact.
                baseline = self._approach() if needs_approach else None
                needs_approach = False
                self._feedback()
                value = self._hold()
                # Map values use hold averages; raw trace and truth channels remain available.
                result = point_result(self, value, baseline)
                # A power sweep adds raw samples after the ordinary map measurement.
                if self.config.excitation_sweep:
                    self._sweep()
                if not raster or col == self.config.nx - 1:
                    self._retract_curve()
                    needs_approach = True
                # Commit first: live progress must never count a point that was not saved.
                self.store.save_point(self.run_id, idx, result, self.trace)
                with self.lock:
                    self.points.append(result)
                    self.completed += 1
                    self._current = None
                last_row = row
                if self.completed % max(1, self.config.nx) == 0 or self.config.mode == "single_curve":
                    self.log(f"Saved {self.completed} of {self.config.point_count} points.")
            self.message = "Experiment complete. Tip retracted and all data saved."
        except Cancelled:
            outcome = "stopped"
            self.message = "Experiment stopped. Partial data retained."
            self.log(self.message, "warning")
        except Exception as error:
            outcome = "fault"
            self.message = str(error)
            self.log(self.message, "error")
        finally:
            # Phase 4: cleanup applies to success, operator stop and every acquisition fault.
            try:
                verified = self.instrument.retract()
            except Exception:
                verified = False
            if not verified:
                outcome = "fault"
                self.message += " Retraction could not be verified."
            with self.lock:
                self.retraction_verified = verified
            try:
                if self._current is not None and self.trace:
                    result = {**self._current, "valid": False, "status": outcome, "reason": self.message}
                    self.store.save_point(self.run_id, self._current["idx"], result, self.trace)
                if not verified:
                    self.log("Retraction could not be verified; physical clearance requires independent verification on hardware.", "error")
                else:
                    self.log("Retraction verified in the model." if self.instrument.backend == "simulation" else "Declared clearance reached; detector contact estimate is clear. Physical position is not independently verified.")
                self.store.finish(self.run_id, outcome, self._summary())
            except Exception as storage_error:
                outcome = "fault"
                self.message = f"Data storage failed: {storage_error}. Virtual retraction requested."
            finally:
                with self.lock:
                    self.state = outcome
                self.instrument.close()

    def shutdown(self):
        """Request cooperative cancellation, wake a paused worker and wait up to five
        seconds for it to finish cleanup. Called by the API lifespan during a graceful
        service shutdown; it does not close the separate PyLabLib session.
        """
        self.cancel.set()
        self.resume_event.set()
        if self.worker:
            self.worker.join(timeout=5)
