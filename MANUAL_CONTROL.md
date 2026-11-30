# Manual AFM control

This is a separate, simulation-only GUI for the **coarse motor, intermediate piezo and fine scanner** requested by the user. The original automated interface, API, launcher and experiment database are unchanged. No physical controller is opened and the supplied `PFM_measurement.py` is not modified or executed.

## Open it

Run `Start-Manual-AFM.ps1` in the application folder, or:

```powershell
.\.venv\Scripts\python.exe start_manual.py --open
```

The manual GUI is at **http://127.0.0.1:8766/**. The automated workspace stays at **http://127.0.0.1:8765/**. Both can run independently. Node is needed only when changing the frontend. `--port` selects an alternative manual-service port.

## Manually acquire a force-volume point

1. Press **Start recording**. Choose a **Motor**, **Axis** and **Step size**. Coarse steps are displayed in µm; intermediate and fine steps are in nm.
2. Position X/Y while detached at total Z ≤ −240 nm. The initial virtual fine Z is −320 nm; other stage coordinates are zero.
3. Press **Record point** at the desired X/Y position. Add an optional point name.
4. Make positive Z moves to approach the tip. Switch from coarse to intermediate and fine adjustments as required. Observe force and probe temperature. There is no automatic contact seek, force-setpoint loop, hold duration or grid traversal.
5. Leave the sample still for the desired contact dwell, then make negative Z moves until attachment ends. A completed point requires recorded approach into contact, positive-force contact and release during retraction.
6. Press **Save point**. Retract to the stated clearance before changing X/Y for the next point. Choose **View curve** to inspect any point saved in the current session.

**Stop movement** cancels the pending move and holds the current positions; sensors continue recording. It does not command a retraction. **Pause recording** stops the virtual clock and sampling after movement has stopped. **End point** ends point grouping while retaining all raw session samples. Creating a **New session** preserves earlier recordings.

A force-limit fault preserves the triggering sample, applies a simulation-only escape that resets the virtual Z stack to clearance, stops recording and rejects a valid point save. Start a new session after a fault. This virtual escape is not a physical emergency-stop implementation.

## Read the curves

The force–displacement graph uses **total Z = coarse Z + intermediate Z + fine Z**, in nm. Plotting only fine-scanner Z would hide coarse and intermediate movements. Dashed force–Z lines identify withdrawal where approach and retraction overlap. Its contact zoom retains colored snap-in, contact, adhesion and pull-off annotations when observed. They are transitions of the simulator attachment state bracketed by samples, not independently measured atomistic events.

The lower plots share one simulation-time axis: normal force, total Z and probe thermal response. Clicking a time sample aligns a cursor across the channels. Probe temperature is the sensor temperature, not an inferred sample temperature. The model advances in 10 ms steps; Windows/Python scheduling is not deterministic real-time acquisition. Pausing freezes simulated time.

A saved point's height estimate is the mean of `deflection_nm − total_z_nm` over up to the final ten stationary positive-contact samples. If no stationary contact samples exist, it uses the highest-force contact sample. Elastic indentation and noise therefore affect the estimate. Force, probe temperature, XY and peak force accompany each point. The model and calibration are synthetic; this does not establish atomic resolution or physical microscope accuracy.

All three stage families expose virtual X/Y/Z coordinates. Their displacements add in one sample frame. This is a configurable software model, not a verified mapping of the installed motors, racks, directions or calibration.

## Save and recover data

Manual recordings use **`data/manual/manual.sqlite3`**, independently of automated runs in `data/experiments.sqlite3`. Samples commit in batches of 100 and at pause/save/export/close boundaries. An abrupt process/power failure can lose the uncommitted batch; saved points and committed samples remain available. No acquisition resumes automatically after restarting the manual service.

**Export session CSV** includes every original sensor sample, stage-specific XYZ coordinates, total Z, session settings, point grouping/labels and saved height estimates. Samples outside a saved point have empty point fields. Simulation truth channels retain their `truth_` prefix. **Previous manual recordings** provides CSV access after creating another session or restarting. **Save plot** exports both graphs, all three time channels and the color legend as one SVG.

Long traces are reduced for display while preserving transition neighbors and channel extrema. CSV and database data retain all original samples. The current service holds saved-point summaries for its active session; older raw recordings are available through the recording-history CSV links. A one-hour sample-count limit pauses recording; start a new session to continue.

## Relation to the supplied script

The supplied script creates Thorlabs motor/piezo objects, reads a quadrant detector and starts an automatic scan. It contains placeholder device IDs and an unfinished PFM measurement section. The manual GUI instead exposes the three positioning levels discussed in the thesis, one requested move at a time, using the existing AFM/contact/thermal simulator.

The original application's PyLabLib gateway remains unchanged. This new manual interface currently sends **no physical motor, photodiode, PID or Zurich Instruments commands**. It does not invent PFM amplitude/phase measurements. Physical manual operation requires a verified three-stage serial/channel mapping, signed displacement calibration, limits and detector acquisition before a hardware adapter is enabled.

## Code flow

`start_manual.py` → `manual_api.create_app()` → separate `ManualStore` and `ManualController` → manual React entry (`manual.html`). Recording starts only on the user's command. A single sampler advances a queued move in bounded increments, acquires sensor data and checks force/optical limits. Read-only browser polling does not advance motion or time. Point capture groups the operator's samples; saving validates contact/release and commits the point.

| File | Purpose |
| --- | --- |
| `backend/afm/manual.py` | Three-stage commands, sampling, guards, manual point capture and display reduction |
| `backend/afm/manual_store.py` | Separate SQLite sessions, raw samples, saved points and CSV exports |
| `backend/afm/manual_api.py` | Standalone local routes and manual frontend hosting |
| `frontend/src/manual/main.tsx` | Simple motor controls, point workflow and recording history |
| `frontend/src/manual/ManualPlots.tsx` | Total-Z force curve, aligned channels, cursor and SVG export |
| `frontend/src/manual/manual.css` | Separate responsive styling |
| `start_manual.py`, `Start-Manual-AFM.ps1` | Independent launcher on port 8766 |

The shared build has separate `index.html` and `manual.html` entry points. The automated screen source and stylesheet are untouched. Vite development proxies `/api/manual` to 8766 and the existing `/api` routes to 8765.
