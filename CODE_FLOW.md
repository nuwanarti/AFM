# How SThJump Studio works

The Python worker owns acquisition. React submits settings and displays snapshots; browser timers never control an axis. Functions have purpose/behavior comments. Read `start.py`, `api.py`, `engine.py`, then the selected acquisition strategy and instrument adapter.

## Structure

```mermaid
flowchart TD
  Launch[start.py] --> API[FastAPI: create_app]
  API --> UI[React workspace]
  UI -->|POST /api/runs| Config[ScanConfig validation]
  Config --> Manager[ExperimentManager.start]
  Manager --> Worker[One acquisition worker]
  Worker --> Strategies[Shared acquisition strategies]
  Strategies --> Sim[SimulatedMicroscope]
  Sim --> Physics[Contact, surface and thermal models]
  Strategies --> Physical[HardwareMicroscope: explicit calibrated source]
  Physical --> Gateway[ThorlabsCommunication: exclusive session]
  Gateway --> PyLabLib[pylablib.devices.Thorlabs]
  Worker --> Store[SQLite: points, raw curves, events]
  Manager -->|WebSocket / HTTP snapshots| UI
  Store -->|Inspect / annotate / HDF5 / CSV| UI
```

| File | Task |
| --- | --- |
| `models.py` | Settings, units, relationships and point counts |
| `engine.py` | Worker lifetime, engagement, step/force guards, hold, pause/stop and cleanup |
| `acquisition_methods.py` | Constant-force/height raster, retrace pairing, position ramps, common map records |
| `physics.py` | Analytical samples, Hertz contact, attraction/adhesion, friction and thermal response |
| `instruments.py` | Virtual stage dynamics, synthetic detector/thermal channels and truth |
| `interaction.py` | State labels derived from acquired motion, contact and force |
| `hardware_config.py` | Controller graph, native limits, signed calibration and explicit readiness flags |
| `thorlabs.py` | Lazy PyLabLib loading, bounded commands/replies, locks and fault latch |
| `hardware_microscope.py` | Calibrated physical coordinate/signal conversions and gateway ownership |
| `storage.py` | Transactions, annotations, interrupted-run recovery and exports |
| `api.py` | Validated local HTTP/WebSocket routes and compiled frontend hosting |
| `MethodSettings.tsx` | Source/method/ramp/LFM/retrace controls |
| `InteractionView.tsx` | Recorded phase timeline, sample inspector, schematic and SVG download |
| `plots.tsx` | Maps and null-safe raw force/lateral/thermal plots |

## Startup and preview

1. `Start-AFM.ps1` selects the project virtual environment when available. `start.py` parses launch flags, clears inherited hardware-enable settings and starts the loopback server. Explicit hardware launch requires both enable and profile flags.
2. `create_app()` validates an optional profile, constructs the gateway, opens the run store and creates an idle simulated microscope. Gateway construction/status reads perform no USB discovery or connection.
3. `RunStore` marks previously active persisted runs `interrupted`. Committed data remain available; acquisition never resumes automatically after a process restart.
4. FastAPI serves `frontend/dist`. React loads defaults/library/status and subscribes to `/api/live/ws`. HTTP fallback reconnects when necessary. The worker survives a browser disconnect.
5. Sample/area edits request a debounced 32 × 32 analytical truth preview. It is explicitly labeled and creates no acquired run. Physical-source selection does not display simulated preview/truth as physical measurements.

## Starting a run

```text
Browser form validation -> POST /api/runs -> ScanConfig validation
  -> manager rejects overlap/uncleared fault
  -> construct the explicitly selected instrument adapter
  -> initial read and create database run
  -> reset current buffers/events/observed phase examples
  -> state approaching -> launch acquisition thread -> return run ID
```

Simulation creates a fresh seeded model. Physical selection requires an enabled, connected, calibrated gateway; failure is returned without fallback or fabricated data. A failed initial read/database creation releases any newly claimed controller reservation.

The worker calls `_engage()`. Simulation clears virtual coarse/intermediate offsets in sequence and settles at `safe_z = -(200 + clearance_nm)`. The 200 nm envelope is a declared synthetic fixture assumption. Physical engagement binds gateway ownership to the worker and requests the profile's fine-Z clearance only. It does not automate mechanical/coarse approach.

## One sample

`_step()` checks cancellation, optionally commands fine Z, reads the selected instrument, tags the acquisition phase and observed interaction state, updates peak force/live readings, then applies force/optical guards. Recorded samples enter the pixel raw trace, a bounded 600-sample recent timeline and representative state examples. See METHOD_SUPPORT.md for state definitions. Raw partial samples are retained if a guard subsequently faults.

Virtual reads advance model time and calculate fine-stage settling, topography, contact force, deflection/noise, lateral torsion and thermal RC response. Increasing simulation speed only reduces wall pacing. Physical reads use actual elapsed time and sequential USB controller/detector replies, with the supplied conversion factors; they do not generate truth or a missing thermal signal. Physical native sub-moves also poll force/optical guards.

`_feedback()` applies bounded corrections of at most 2 nm until normal force is within tolerance, with an iteration timeout. `_hold()` samples a stationary dwell and averages available numeric channels over its latter half. It does not continuously correct Z during the dwell. This is quasi-static sampled control, not the KPA101 DSP implementation.

## Scenario: force-controlled single curve

At the area center: move detached -> approach in increments until force reaches the setpoint -> settle force -> dwell -> optional thermal excitation sweep -> record gradual retraction -> save result and raw trace -> final cleanup. The map value uses hold averages. This method is identified by `single_curve`; it is not the position-ramp method.

## Scenario: force-volume map

Repeat the complete single-curve sequence at every pixel. Every lateral reposition occurs after detachment. Alternate rows reverse X traversal, but IDs remain `row * nx + col`. Save the complete point transaction before incrementing progress. Pixel spacing is `width/(nx-1)` and `height/(ny-1)`, not a statement of spatial resolution.

## Scenario: constant-force raster

`run_raster()` approaches the first point of a row, settles force, then interpolates contact XY motion in at most 5 nm lateral increments with bounded normal-force feedback. Hold/save at each pixel. Retract after the last pass of the row; return detached and engage the next row. `contact_raster` is a legacy alias for `constant_force`.

Interior pixels contain actual feedback/hold samples, not a fabricated full force cycle. Height is reconstructed as `deflection_nm - z_nm` in this calibrated coordinate convention; indentation/noise/drift cause error. The physical result is derived from calibrated controller readbacks, not independent displacement metrology.

## Scenario: constant-height raster

Engage and settle the first pixel once, then lock that commanded Z for every measurement in the entire scan. During lateral motion, read normal deflection/force without normal Z feedback. Lift between rows, then return to the SAME measurement plane; do not seek a new force setpoint. After a pause, restore the same plane. A descending surface can lose contact; preserve raw data and save `height_nm = null`, `status = contact_lost`. A rising surface can trigger the force limit and fault.

## Scenario: lateral-force microscopy and retrace

LFM can augment either raster mode. Read torsion with raw volts and, when calibrated, lateral nN. The synthetic model adds material-dependent friction and slope crosstalk. With retrace enabled, acquire both directions before a line lift. Forward IDs are `row*nx+col`; retrace IDs add `nx*ny`, so the second pass never overwrites the first. Total durable records double.

Retrace records retain paired `(retrace-forward)/2` friction fields. Initial/turnaround columns have no valid pair of sliding measurements, so friction is absent there while raw signals remain. Missing physical lateral calibration leaves force units absent, with volts retained. The UI switches forward/retrace maps; friction maps use retrace records.

## Scenario: position-controlled force–distance curve

`run_force_distance()` moves detached to the area center, performs a guarded reference seek, estimates contact-reference Z from Z and deflection, then retracts. Those preliminary raw samples are labeled `contact reference`.

It then ramps Z from reference + start to reference + end and back in configured increments, with no normal-force feedback during the recorded ramp. Each step checks force/travel/optical/cancellation guards. Snap-in and pull-off are transitions of contact state; on hardware they are detector-threshold estimates. Save displacement, estimated separation, event positions and peak-force result. If both transitions were not observed, mark the curve incomplete and retain the data. Finish with a recorded lift to declared clearance, save, and clean up.

Reference seeks and clearance samples remain in exports. The curve plot excludes reference seeks and breaks paths where the selected ramp coordinate is unavailable. Attractive detached force is distinguished from adhesive tensile contact. The model is phenomenological, not a fitted atomistic/JKR/DMT simulation.

## Thermal scenarios

Simulation active mode heats the probe; passive mode sets heater power to zero. A lumped thermal RC model produces sensor temperature and voltage, distinct from sample-temperature truth. Optional power sweeps are supported for force volume or the force-controlled single curve only. The map hold result precedes the sweep; extra samples remain raw. The physical connector has no thermal DAQ/excitation path and requires passive mode. No method infers real sample temperature or intrinsic conductivity.

## Pause, resume, stop, fault and reset

Pause is cooperative at a pixel boundary: finish/save the current point, request retraction, persist `paused`, then wait. Resume resets wall pacing; force-control methods reapproach, while constant height restores its locked plane. A one-point curve may complete before another boundary exists. Stop sets cancellation and wakes a paused worker; `_step()` exits at its next check. It cannot interrupt an already executing serial operation or disk transaction.

Force/optical/travel/communication/timeout failures enter the common fault path. Cleanup requests retraction, retains completed points and an unfinished raw curve with `valid=False`, records the terminal outcome and releases adapter ownership. Unverified retraction forces a fault; hardware clearance is never independently established by the contact threshold alone. A database outage can prevent the final persistent status from being written even when cleanup runs.

Reset with no worker replaces the workspace instrument with a fresh simulation. It preserves saved runs. It does not reset a physical gateway fault, prove physical clearance, change controller modes or reconnect hardware. Simulator jog controls reject a physical instrument. Hardware manual commands/disconnect/discovery are blocked while the acquisition worker owns the controllers; best-effort stop remains available.

## Inspection, plots and exports

The library loads saved configuration/maps/events. Selecting a measured map pixel loads its own raw trace and annotation. Labels/notes change annotation fields only. The phase inspector passes raw records through `interactionData.ts`: classify sampled states, bracket contact-onset/release transitions, select the latest contact cycle and calculate contact-zoom bounds. It never changes stored measurements or invents missing stages. Reference-seek/invalid samples break event inference; detached attraction alone is not adhesion and lateral contact loss is not pull-off. `InteractionView.tsx` shows purple snap-in, green contact, magenta adhesion and red pull-off labels, plus an aligned force/Z/probe-temperature overview. `sequencePanels()` supplies independent readable scales while `sequenceSegments()` retains original timestamps and breaks thermal paths at missing samples. A common cursor and event lines connect the three channels; missing temperature is never filled with zero. Unobserved stages remain visible with a dash. The diagram is qualitative. Saving an SVG serializes both plots, event labels and the legend without issuing commands.

SQLite stores settings/status/summary, point results/raw traces/annotations, and timestamped events. HDF5 separates measured and simulation-truth groups only for virtual runs; physical runs contain no invented truth group. Missing numeric channels export as NaN in HDF5 and empty cells in CSV. Metadata retains source, calibration, timing basis, limits, state examples and final status. Actual physical timestamps are elapsed wall time; virtual timestamps are model time. Event timestamps remain UTC; the UI displays Europe/Brussels.

## Shutdown and physical communication

A graceful server shutdown cancels/wakes the worker and waits up to five seconds, then requests gateway disconnect. An active ownership reservation prevents a premature close if cleanup has not finished. Process termination/power loss can bypass cleanup; committed points remain, but motion/clearance must be checked independently on hardware. Restart marks incomplete active runs interrupted and never resumes them automatically.

PyLabLib is imported lazily only after explicit physical enablement/action. The gateway opens one object per serial, routes shared channels, validates native-unit increments/envelopes/status, and latches failed commands without automatic motion retries. Physical acquisition requires detector monitor mode and software-only open-loop voltage sources; it does not automatically reconfigure the manufacturer's DSP wiring. Installed EDU-AFM/NI software does not establish a simulator API or synchronized acquisition path. See THORLABS.md, MANUAL_NOTES.md, METHOD_SUPPORT.md and INSTALLED_SOFTWARE.md for those limits.


## Separate manual three-stage scenario

`start_manual.py` launches `manual_api.create_app()` on port 8766. It creates only an independent virtual `ManualController` and `ManualStore`; it never constructs the automated manager or PyLabLib gateway. The original port-8765 interface and experiment store are untouched.

Start recording → select coarse/intermediate/fine and axis → queue a relative move → background sampler interpolates that requested trajectory → acquire force/thermal/stage channels → apply sampled guards → commit raw batches. Browser GET polling only reads snapshots. Stop cancels the queued move; pause holds virtual time. Start-point capture fixes XY and groups raw samples; the user performs the approach, dwell and withdrawal. Save validates measured attachment, compression and release, calculates a height estimate and commits point boundaries. No grid or automatic force-volume loop runs.

The manual React entry uses total-Z displacement for the force curve and aligned force/Z/temperature time curves, with stage colors and event markers. Saved-point inspection, all-sample CSV and combined SVG operate independently of automated exports. See MANUAL_CONTROL.md for coordinates, persistence, script limitations and physical-backend scope.
