# Thorlabs communication and simulator compatibility

## Implemented communication

The CLI/file prototype and first real connection workflow are documented in [COMMISSIONING.md](COMMISSIONING.md). Its generic `BasicKinesisDevice` probe avoids motor initialization commands. Detector replies now retain raw counts and use the supplied protocol's unsigned SUM conversion (0..65535 = 0..10 V), while calibrated acquisition preserves PyLabLib's X sign convention.

`backend/afm/thorlabs.py` uses **PyLabLib 1.4.5**, imported lazily as `from pylablib.devices import Thorlabs`. The scan engine defaults to the local physics model. A separate calibrated `HardwareMicroscope` adapter now executes the same scan strategies through the gateway when a physical source is explicitly selected. See [METHOD_SUPPORT.md](METHOD_SUPPORT.md) for capabilities and verification limits.

| Controller class | Sending commands | Reading replies |
| --- | --- | --- |
| `KinesisMotor` | Relative `move_by(..., scale=False)`, bounded `wait_move`, `stop(sync=False)` | Raw controller steps and status |
| `KinesisPiezoMotor` | Relative `move_by(..., auto_enable=False)`, bounded `wait_move`, `stop(sync=False)` | Open-loop step counter and status |
| `KinesisPiezoController` | `set_output_voltage(..., units="V")` | Commanded output voltage, selected range/source and status |
| `KinesisQuadDetector` | `set_pid_parameters`, `set_operation_mode` when profile permits | Named `xdiff`, `ydiff`, `sum`, `xpos`, `ypos` signals, PID and mode |

One connection is opened per physical serial. Several logical axes can share its channels. A single lock serializes all gateway traffic. Connections roll back if any controller fails to open. A failed motion requests stop on the correct controller/channel and latches the fault; it never retries the move automatically. A communication timeout leaves physical position unverified. Disconnect requests motor stops and closes each connection; it does not automatically change voltage, loop modes or retract the probe.

Connection itself does not home, enable channels, change PID gains, change detector mode, set voltage sources, or move. A manual step command requires a writable axis, integer steps, bounded increments, a travel envelope and acceptable controller status. Inertial piezo channels must already be enabled. Voltage commands require a writable axis, bounds, increment limits, an enabled open-loop output and software-only voltage source. Controller readbacks remain controller units. No calibration is inferred from the placeholder PFM script.

This is a synchronous commissioning gateway: a motor stop API request waits for the current serial operation's lock; a move wait is bounded by `motion_timeout_s`. It is not a hardware emergency stop or a real-time force guard. Use the installed controllers' protection during later hardware commissioning.

## Installation and current default

Install the additional dependency in the same Python environment as the server:

```powershell
python -m pip install -r requirements-hardware.txt
```

The project `.venv` created during development includes PyLabLib. `Start-AFM.ps1` prefers this environment. Windows USB communication also needs compatible FTDI/APT drivers. Installing the Python package does not install those manufacturer drivers.

Normal startup remains entirely virtual:

```powershell
python start.py --open
```

Even discovery is disabled by default. Reading `/api/hardware/status` checks package metadata only and does not import PyLabLib or enumerate devices.

## Later hardware commissioning

Copy `config/hardware.example.json` to `config/hardware.local.json`. The example is a **schema illustration**, not a verified mapping of this microscope. Its zero serials deliberately fail validation. Replace the entries with the actual controller classes, eight-digit serial numbers, rack flags and channel mapping. Separate piezo motor drivers (KIM/TIM step counters) from voltage piezo controllers (KPZ/TPZ). For multiple controllers, use separate entries; for several channels on one controller, share one entry. All axis writes and detector writes are disabled in the example.

Record the correct native-unit limits and increment size before setting an axis `writable` to true. Enabling `detector_writes` allows detector PID/mode commands. The example's tiny limits are placeholders and carry no physical calibration.

Only when ready to use physical controllers, launch explicitly:

```powershell
python start.py --enable-hardware --hardware-profile config/hardware.local.json --open
```

The CLI clears inherited hardware-enable environment settings; both flags are required. This makes communication available but leaves controllers disconnected. In the Simulator page, use **Find controllers**, **Connect controllers**, then **Read signals**. Manual controls appear for writable profile axes. Acquisition stays virtual unless `backend="hardware"` is explicitly selected and an acquisition calibration is ready. Physical scans claim the gateway for the worker, blocking competing manual commands, reads, discovery and disconnect until cleanup releases ownership.

## API

All commands are local API requests. Writes retain the application's same-origin checks. `/docs` describes and validates command bodies.

| Method | Route | Body / result |
| --- | --- | --- |
| GET | `/api/hardware/status` | Dependency, enable/configure/connect state, mapping, fault and recent events; no device I/O |
| POST | `/api/hardware/discover` | Enumerate PyLabLib Kinesis USB devices on Windows |
| POST | `/api/hardware/connect` | Open mapped controllers and obtain readbacks |
| POST | `/api/hardware/readings` | Axis states and named photodiode signals |
| POST | `/api/hardware/axes/{id}/move` | `{"distance_steps": 1}`; integer relative controller steps |
| POST | `/api/hardware/axes/{id}/voltage` | `{"voltage_v": 0.1}`; absolute voltage, not nm |
| POST | `/api/hardware/detectors/{id}/pid` | `{"p": 0.1, "i": 0.1, "d": 0.0}` |
| POST | `/api/hardware/detectors/{id}/mode` | `{"mode": "monitor"}` or an explicitly selected loop mode |
| POST | `/api/hardware/stop` | Stop requests for motor axes; piezo voltage is held; stop is unverified |
| POST | `/api/hardware/disconnect` | Stop requests and connection cleanup; tip clearance remains unverified |

The original script's `KinesisQuadDetector(..., is_rack_system=True)` is incompatible with this version's detector constructor; this adapter omits that keyword. PyLabLib detector PID values are normalized to 0–1, so the script's `P=6`, `D=7` values are rejected instead of silently saturating. Photodiode output parameters are not used as Z height. Detector `sum` is its optical signal, not a sample temperature. The Zurich Instruments `ziDAQServer` is separate from PyLabLib; real thermal acquisition has not been implemented here.

## Thorlabs simulator investigation — 11 November 2026

No public, programmable **complete EDU-AFM simulator** was verified from the EDU-AFM download page, product/manual material and Thorlabs' motion-control examples. The official software pages expose little machine-readable content, so this is a verification limit, not a claim that Thorlabs cannot supply other software. A subsequent read-only inspection located the installed EDU-AFM application under `C:\Program Files (x86)\Thorlabs\EDU-AFM` and NI drivers in the corrected National Instruments path. See [INSTALLED_SOFTWARE.md](INSTALLED_SOFTWARE.md). No documented simulator interface was established from those installed files.

Thorlabs does provide a **Kinesis controller simulator**. Its official Python example uses the Kinesis .NET SDK and `SimulationManager.Instance.InitializeSimulations()`. That simulates supported controller behavior, not the AFM cantilever, tip/sample forces, photodiode optics or thermal response of this project.

PyLabLib's documentation explicitly states that its FTDI/APT transport bypasses the software layer containing the simulated devices and cannot work with those devices. Consequently this app does **not** pretend the Kinesis simulator is a PyLabLib device. No SDK simulator is silently substituted for real USB communication.

The local AFM physics simulator remains the default backend. The PyLabLib communication layer is tested with injected fake controller objects that exercise command routing and replies. Those test doubles are not the official Thorlabs simulator. Integrating the Kinesis simulator would need a separate SDK transport and an installed Kinesis package; it would complement rather than replace the AFM physics model.

Sources:

- [PyLabLib Thorlabs connection, classes, units and simulator restriction](https://pylablib.readthedocs.io/en/latest/devices/Thorlabs_kinesis.html)
- [PyLabLib driver implementation and signatures](https://pylablib.readthedocs.io/en/latest/_modules/pylablib/devices/Thorlabs/kinesis.html)
- [Official Thorlabs Python KDC101 simulator example](https://github.com/Thorlabs/Motion_Control_Examples/blob/main/Python/Kinesis/KCube/KDC101/kdc101_pythonnet.py)
- [Official EDU-AFM software download page](https://www.thorlabs.com/software-pages/EDU-AFM)

## Validation

`backend/tests/test_thorlabs.py` verifies disabled-mode isolation, shared channel routing, constructor keywords, native units, bounded moves, controller status checks, detector signal naming, normalized PID, read-only axes, partial-open cleanup, timeout stop requests, fault latching and API validation. A contract test imports the installed PyLabLib and binds the actual driver signatures **without constructing or enumerating hardware**. Physical transport, accuracy and force control remain untested on this microscope.

## Supplied Revision G manual

The supplied 3 November 2025 manual documents three KPC101 controllers, KPA101 optical feedback, manual mechanical approach and an NI USB-6002 acquisition path; older kits use KPZ101/KSG101 combinations. This is more specific than the generic schema example. See [MANUAL_NOTES.md](MANUAL_NOTES.md) for verified page references, the 75 V stage limit, signal mapping and unverified driver/DAQ capabilities. No physical hardware was connected during the documentation review.

## Physical acquisition calibration

The optional profile `acquisition` object maps calibrated coordinates to native units:

```text
native = zero_native + coordinate_nm / nm_per_unit
normal_force_nN = (XDIFF - normal_zero_v) * normal_sign * normal_nm_per_v * spring_constant_N_per_m
lateral_force_nN = (YDIFF - lateral_zero_v) * lateral_sign * lateral_nn_per_v
```

`nm_per_unit` is signed. Record the actual installed detector orientation. Missing lateral force calibration leaves only raw volts; thermal channels remain absent. These are calibration conversions, not independent displacement measurements. `config/hardware.schema.json` documents the complete JSON schema. The existing example has invalid serials and all writes disabled; it is deliberately not ready for acquisition.

An acquisition profile requires distinct writable X/Y/Z mappings, a detector ID, measured normal sensitivity and spring constant, a bounded retraction coordinate, signal/contact thresholds, and settling time. `enabled`, `manual_clearance_verified` and `software_force_control_verified` must all be explicitly true before the UI permits physical selection. Those flags record operator verification; they do not perform it. Stage voltage envelopes for acquisition cannot exceed the configured stage limit, which is at most 75 V. Supply a stricter actual envelope where appropriate.

The adapter requires detector monitor mode and software-only, open-loop voltage outputs; it rejects a competing detector loop instead of changing modes automatically. It does not configure the manual's combined-input DSP wiring. Physical engagement only requests fine-Z clearance; coarse positioning remains manual. Every native sub-move respects the configured increment/envelope and polls force/optical guards. Force control is sequential, sampled Python logic, not a real-time DSP/DAQ loop.

POST `/api/runs` with `backend="hardware"` uses this adapter; a missing or unready calibration is an error, with no fallback to simulated data. `/api/methods` reports supported strategies and current readiness. Stop is cooperative and best-effort; the motor-stop route also cancels an active physical worker. Cleanup requests fine-Z clearance, saves available data and releases ownership. A reset returns the workspace to a virtual instrument; it does not clear a latched hardware fault or verify physical clearance. Real microscope operation remains untested.
