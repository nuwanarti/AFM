# SThJump Studio

A local AFM / scanning thermal microscopy application with a Python backend and React/TypeScript interface. Acquisition defaults to the AFM physics simulator. A **PyLabLib Thorlabs connector** provides controller commands, replies and calibrated scan strategies when explicitly enabled. See [METHOD_SUPPORT.md](METHOD_SUPPORT.md) for the method comparison and interaction plots, and [INSTALLED_SOFTWARE.md](INSTALLED_SOFTWARE.md) for the installed EDU-AFM/NI software inspection. Normal startup never imports the driver, searches USB devices, or connects hardware.

## Understand the code

For deployment to the connected lab computer, start with [COMMISSIONING.md](COMMISSIONING.md). `Commission-AFM.ps1` installs an isolated Python environment and performs a read-only real-controller check. `afm_cli.py` supports JSON file requests, recorded readbacks, explicitly bounded moves and the existing calibrated force-volume worker. No GUI change is required.

Read [CODE_FLOW.md](CODE_FLOW.md) for startup, all scan strategies, pause/resume/stop, faults, storage, restart and PyLabLib communication. Python functions and named frontend functions have purpose/behavior comments. [MANUAL_NOTES.md](MANUAL_NOTES.md) compares the implementation with the supplied Revision G AFM manual.

## Run the application

The compiled React application is included in `frontend/dist`. From this folder:

```powershell
python -m pip install -r requirements.txt
python start.py --open
```

Open **http://127.0.0.1:8765**. On Windows, `Start-AFM.ps1` also starts the application using the project virtual environment or an available Python installation. Keep its terminal running. Stop the application with Ctrl+C. Python 3.11 or later is recommended. A virtual environment is recommended for reproducible installations.

The service binds to loopback only. The browser and Python service run on the same computer. Runtime operation needs no internet connection. An optional port can be selected with `python start.py --port 8766`. The background instance started during setup can be stopped with `Stop-AFM.ps1`. Displayed dates use Europe/Brussels; exported event timestamps retain UTC.

For a private HTTPS reverse proxy such as Tailscale Serve, explicitly allow its exact origin:

```powershell
python start.py --external-origin https://lab-computer.example-tailnet.ts.net
tailscale serve --bg 8765
```

The configured hostname and HTTPS browser/WebSocket origin are admitted alongside localhost. Normal launch still accepts only local hostnames. This setting adds no login system; keep access within the trusted private network. Public Funnel deployment needs an authentication layer. The service remains bound to loopback and hardware stays disabled unless separately enabled with its validated profile.

## Separate manual-control GUI

Run `Start-Manual-AFM.ps1` or `python start_manual.py --open`, then open **http://127.0.0.1:8766/**. Select coarse motor, intermediate piezo or fine scanner, choose X/Y/Z and make relative moves. Record each point by manually approaching, holding and retracting, then save it. Force, total Z and probe temperature plot together; CSV and SVG exports are included. This independent simulation does not change the existing interface or connect hardware. See [MANUAL_CONTROL.md](MANUAL_CONTROL.md) for the workflow and code flow.

If the default port is occupied by other instrument software, select a free port, for example `python start_manual.py --port 8767`. For a separate private HTTPS proxy, also pass its exact origin, such as `--external-origin https://lab-computer.example-tailnet.ts.net:8443`. This setting is independent of the automated application and adds no public authentication system.

## Physical motor control

The main application's **Physical control** tab provides real PyLabLib connection, readbacks and bounded native motor/piezo commands for configured channels. Manual voltage commands default to a 15 V software ceiling and also obey axis increments, output mode/source and a controller-range check. This ceiling is distinct from the controller's ±15 V power supply and the documented MAX311D stage's 75 V maximum. Unverified channels remain read-only. See [PHYSICAL_CONTROL.md](PHYSICAL_CONTROL.md) for the documentation review, configuration and command flow.

## First experiment

1. Choose a virtual sample and acquisition method. A single curve is the quickest check.
2. Set the scan dimensions, resolution, force setpoint, force limit and contact dwell.
3. Start acquisition. The simulator performs coarse and intermediate approach before fine Z owns the contact.
4. Inspect reconstructed height, raw thermal voltage, probe temperature, force error or explicitly labeled simulation truth. Before acquisition, the map is a labeled ground-truth preview.
5. Select an acquired pixel in the 2D view to inspect its saved raw curve. Add an accepted/suspect/rejected label and an annotation.
6. Export HDF5 from the workspace, or a CSV ZIP from the run library. Runs are also saved automatically in `data/experiments.sqlite3`.

**Constant force** adjusts Z to hold normal force. **Constant height** locks one measurement plane and maps bending/force; contact loss leaves height unavailable. **Lateral force** adds torsion and optional forward/retrace friction estimates to either method. **Force–distance** records a position-controlled approach/retraction ramp. **Force volume** measures a separate interaction at every pixel. **Force-controlled curve** keeps the original setpoint/hold/retract behavior.

The **Contact & retraction** panel labels **snap-in (purple), contact (green), adhesion (magenta) and pull-off (red)** on a zoomed force–Z graph. Aligned normal-force, fine-Z and probe-temperature timelines remain below it, with one time axis and a shared sample cursor. Stage buttons show sample details and transition brackets; unobserved stages show a dash. Save both plots and their legend as SVG. Continuous-contact methods lift between lines, so intermediate pixels contain only their actual acquired phases.

Pause waits for the current acquisition boundary, retracts, then waits. Resume approaches again as needed. Stop requests immediate worker cancellation and virtual retraction. Completed points and available partial curves are preserved. A browser disconnect does not stop the autonomous acquisition worker; reopen the application to regain control.

Six reproducible example plots are in [the method gallery](examples/index.html), with downloadable SVG/PNG files and settings. These came from isolated simulations, not microscope measurements.

## Simulator and scientific limits

The mechanical model solves elastic Hertz contact for a spherical tip, coupled to cantilever deflection, and adds a phenomenological adhesive withdrawal branch. It is not a quantitative JKR/DMT fit. Virtual coarse/intermediate offsets contribute to separation; the fine stage has finite travel, settling, noise and drift. Fixture topography is bounded below a declared 200 nm envelope. Grating edges are rounded to avoid an unphysical discontinuous infinite slope. XY position uses ideal commanded coordinates; hysteresis and a fully dynamic lateral servo are not modeled.

The thermal model is a lumped RC sensor with parallel conductances to a 23 °C probe base, an air gap and the sample. Sample coupling includes a synthetic contact resistance and diffusive semi-infinite spreading resistance `1/(4 k a)`. Sensor voltage and deflection sensitivity are **synthetic calibration constants**, saved in export metadata. It is not a spatially distributed palladium heater model. Water-meniscus evolution, ballistic transport, detailed tip convolution, laser heating and atomic-resolution interactions are not quantitatively modeled.

Probe temperature is the sensor's own temperature. The application **does not infer actual sample temperature or intrinsic conductivity** from this signal. Sample-temperature and topography truth channels are separate. HDF5 places truth in separate groups. Height is reconstructed from fine-Z and calibrated cantilever deflection; indentation and drift therefore produce a measurable reconstruction error. Pixel pitch is a sampling interval, not a claim of microscope spatial resolution.

Model choices were informed by the supplied Gomes (2015) review, Spiece (2019) Chapter 3 and Gucmann (2021) thermal response study. The acquisition and labeling workflow was informed by Thomas-Chemin (2024). Their reported hardware parameters and validation results are not assumed to characterize this simulator or the user's microscope.

Simulation speed changes wall-time pacing only. All sensor dynamics use simulated time, and the seed makes noise reproducible. Active mode heats the probe; passive mode uses zero heating power. Optional contact excitation sweeps record 25%, 50% and 100% of the configured power after the initial dwell. The default dwell is a simulator setting, not a validated laboratory protocol.

## Fault validation

The Simulator page can arm a fault at a selected fraction of the next scan: excessive force, low photodiode sum, fine-Z limit or communication timeout. Guards stop acquisition and request retraction. Communication failure explicitly reports **unverified retraction**; the application never claims a physical emergency stop. Reset constructs a fresh virtual instrument. Settings can intentionally produce other failures, such as a force setpoint too close to its limit or a feedback/travel timeout.

## Code organization

```text
backend/afm/
  models.py        Configuration validation and units
  physics.py       Analytical sample, contact and thermal response
  instruments.py   Virtual stage/sensor adapter and adapter protocol
  hardware_config.py  Controller/channel mapping, units and command limits
  thorlabs.py      PyLabLib Thorlabs command/reply adapter
  engine.py        Worker ownership, engagement, guards and cleanup
  acquisition_methods.py  Shared constant-force/height and distance-ramp strategies
  hardware_microscope.py  Calibrated physical acquisition using PyLabLib
  interaction.py   Observed interaction-state classification
  storage.py       SQLite transactions, annotations, HDF5/CSV export
  api.py           Local API, live WebSocket and compiled frontend hosting
frontend/src/
  types.ts         Scientific channel and configuration types
  api.ts           API client and reconnecting live feed
  plots.tsx        2D/3D maps and null-safe raw curve plots
  interactionData.ts  Sampled contact-event brackets and latest-cycle zoom
  InteractionView.tsx  Contact-detail graph, full timeline and qualitative diagram
  MethodSettings.tsx   Acquisition source and method controls
  main.tsx         Workspace, library, simulator and guide
  styles.css       Responsive instrument interface
```

API documentation is available at `/docs`. `AFM_DATA_DIR` can select a different writable run directory. Incomplete active runs are marked `interrupted` after service restart; raw completed points remain accessible. Exports include the run configuration, final status, events, software version, model assumptions, synthetic calibration, curve labels, and both elapsed simulated time and UTC event time. They preserve partial-run status.

## Development and tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest backend/tests -q
cd frontend
npm install
npm test
npm run build
```

For interface development, run `npm run dev` alongside the Python service. Vite proxies `/api` and the live WebSocket to port 8765. The compiled interface is served directly by Python for normal use.

Tests cover coordinate generation, Hertz/adhesion behavior, thermal settling, deterministic sampling, all scan modes, height reconstruction, force bounds, pause/resume/stop, injected faults, unverified communication failure, recovery, durable storage, curve annotation, interrupted runs, exports, API validation and the live feed. See `VALIDATION.md` for the recorded checks and `requirements-tested.txt` for the tested direct dependencies.

## Thorlabs communication

The communication adapter uses `from pylablib.devices import Thorlabs`, matching the original PFM script. It supports `KinesisMotor`, `KinesisPiezoMotor`, `KinesisPiezoController` and `KinesisQuadDetector`. The Simulator page shows connection status and exposes explicit connection, readout and manual commands when enabled. See [THORLABS.md](THORLABS.md) for installation, the profile format, API examples and the simulation compatibility investigation.

Physical communication remains disabled for this phase. Hardware acquisition is not connected to the simulated scan worker: real force feedback, calibrated XYZ motion, coarse approach and thermal DAQ need validation on the installed system before physical scanning. Controller steps, open-loop piezo step counters and commanded voltage are labeled separately; none is presented as calibrated nanometres.
