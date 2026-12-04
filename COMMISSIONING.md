# Command-line and file commissioning

This prototype uses `pylablib.devices.Thorlabs` for real USB communication. The existing browser interfaces are unchanged. Physical connection and movement still require testing on the lab computer; software tests use fake transports and the simulator.

## Deploy the connection check

The lab checkout is `C:\Users\labouser\Documents\noones files\AFM`. From that PowerShell prompt:

```powershell
git pull --ff-only
powershell -NoProfile -ExecutionPolicy Bypass -File .\Commission-AFM.ps1
```

The script creates an isolated `.venv` using installed 64-bit Python 3.12 or 3.11, installs `requirements-hardware.txt`, records the environment and queries connected controllers. It does not install manufacturer USB drivers. Compatible FTDI drivers must already be installed. If another application owns a controller, the check reports a connection error; it never terminates that application or changes its settings.

Results remain in the ignored local directory:

* `.local/commissioning/environment.json`: Python and package versions; no USB access.
* `.local/commissioning/probe.json`: complete discovery, identity, raw detector counts, voltage/mode/source readbacks and per-controller errors.
* `.local/commissioning/requests.sqlite3`: durable command-attempt journal.

`-SkipInstall` skips dependency installation on later checks. `-Mailbox` starts the read-only file listener after a successful check. Do not copy `.venv` from another computer. Real serial numbers, profiles and result files belong in `.local/` or `config/*.local.json`; do not commit them to the public repository.

## What discovery sends

Each controller is opened once using PyLabLib's `BasicKinesisDevice`. Its FTDI initialization cycles RTS and clears transport buffers. The probe then sends identity request `0x0005`, without using motor constructors. It verifies the returned serial and chooses further queries from the returned model name.

| Actual model | Additional read requests | Result |
| --- | --- | --- |
| KPZ101 | `0x0641`, `0x07D5`, `0x0644`, `0x0653`, `0x0660` | Position-control mode, voltage range, command-voltage count, input source and full status update |
| KPA101, TPA101, TQD001 | `0x0871`, subtypes 3 and 7 | Detector counts/voltages and operating mode |
| Other models | None | Identity only, with an explicit unsupported-readout note |

No discovery command sets a voltage, moves, homes, zeros, enables a channel, changes PID, or changes a control mode. A partial failure fails the overall check while preserving results from the remaining devices. If identity receives no reply at the standalone destination, the probe closes that handle and tries the documented rack motherboard address. Rack chassis serials can differ from USB serials; both are preserved and the mismatch is explicitly labeled. This fallback does not verify physical axis routing. Other read failures do not trigger retries or SET commands. KPZ status uses the full `0x0660` update supported by the installed firmware and PyLabLib; older standalone `0x065B` queries can time out.

The supplied APT issue 37 protocol excerpts describe SUM as unsigned 0..65535 = 0..10 V. PyLabLib 1.4.5's `get_readings()` uses a different SUM conversion. `commissioning.py` decodes the wire counts according to the supplied manual and preserves them. Compare those values with the vendor display during commissioning. The probe exposes protocol X/Y signs. The existing gateway preserves PyLabLib's inverted X convention for its calibrated XDIFF channel and labels that convention explicitly. Calibrate normal force against that gateway convention.

Voltage readback is a commanded controller value, not measured sample displacement. External analog inputs can also contribute to the high-voltage output. A closed-loop KPA may drive connected piezos through its analog outputs. The prototype reports these modes and refuses to change them implicitly.

## Direct CLI and JSON files

Flags precede the subcommand. These commands do not start a web server:

```powershell
.\.venv\Scripts\python.exe afm_cli.py environment
.\.venv\Scripts\python.exe afm_cli.py --enable-hardware probe --output .local\commissioning\probe.json
.\.venv\Scripts\python.exe afm_cli.py --enable-hardware request config\requests\probe.example.json --output .local\commissioning\probe-file.json
.\.venv\Scripts\python.exe afm_cli.py request config\requests\simulation-volume.example.json --output .local\commissioning\simulation-volume.json
```

The last command acquires a **simulated** 4 × 4 force volume through the same file dispatcher. It saves original point curves in a local SQLite run database and exports a CSV ZIP. Neither `environment` nor this simulation accesses USB.

Start a file listener with:

```powershell
.\.venv\Scripts\python.exe afm_cli.py --enable-hardware serve
```

Write each complete request to `.local/commissioning/inbox/<unique-name>.tmp`, then rename it to `<unique-name>.json`. The listener atomically writes `.local/commissioning/outbox/<unique-name>.json`. UTF-8 files with or without a BOM are supported. Use a new filename and ID for each intentional command. Read the reply's `ok`, `error` and `result`; file existence alone does not mean success.

Requests reject unknown fields and arbitrary commands. The journal stores an attempt **before device I/O**. Reusing the same ID and content returns the cached reply. Reusing an ID with different content fails. An interrupted attempt is marked ambiguous and cannot be replayed automatically; inspect the instrument before issuing a new ID. This is at-most-once attempt semantics, not proof that a timed-out controller executed or rejected a command. Keep the journal across restarts. A local OS file lock prevents two CLI processes from using the same mailbox simultaneously. Use one controller owner at a time; the lock does not coordinate independently launched vendor or browser software.

## Read mapped channels

After discovery, copy `config/hardware.example.json` to `config/hardware.local.json` and enter the actual controllers, serials, rack flags and physical channels. The supplied example is a schema illustration, not this microscope's measured configuration. Its placeholder serials intentionally fail validation. A KPZ101 is a voltage controller; KIM/TIM piezo motors are step-counter devices. Three separate cubes require three controller entries; a shared multichannel controller requires one entry and separate channel mappings.

Keep `writable` false for initial read tests. Use this file request:

```json
{"id":"read-001","operation":"read","samples":20,"interval_s":0.05}
```

Run with `--enable-hardware --profile config/hardware.local.json request <path>`, or add those flags to `serve`. The read opens the configured drivers, records native units and detector channels, and closes handles **without sending motor stop commands**. PyLabLib's full motor constructor may disable automatic status updates as part of communication initialization; discovery avoids that constructor. Neither read path changes motion, voltage or detector control settings.

## First bounded control test

Before a physical move, establish tip clearance and confirm the installed axis, direction, current native reading, travel limits, maximum increment and applicable stage voltage rating. Enter that envelope and set only the intended axis `writable` true in the local profile. No physical values can be inferred from the placeholder PFM script or controller voltage capacity.

Movement additionally requires `--allow-motion`. A move request contains:

| Operation | Required fields, in addition to `id` and `operation` |
| --- | --- |
| `move_relative` | `axis`, integer `distance_steps`, integer `expected_before_native`, `clearance_verified: true` |
| `set_voltage` | `axis`, `voltage_v`, `expected_before_native`, `clearance_verified: true` |

Both accept optional `samples` and `interval_s` for the post-command recording. Each reply includes the initial snapshot and timestamped subsequent native-axis/detector readings. The dispatcher compares the initial readback with `expected_before_native` before sending movement. The gateway checks configured bounds and increment, native status and readback after the command. A stale initial reading or mismatched final counter/voltage fails the operation. Failed movements are not retried. Voltage output requires an already enabled open-loop channel with software-only source. The tool never enables a piezo channel, switches the source or takes over an existing feedback loop.

## Physical force volume

Use the existing acquisition calibration schema described in `METHOD_SUPPORT.md`: signed XYZ conversions (`nm_per_unit`, `zero_native`), detector zero/sensitivity/sign, measured cantilever spring constant, optical SUM threshold, fine-Z clearance and verified software force-control configuration. Enable acquisition only after those checks. The gateway requires monitor mode for its sampled force loop; an installed KPA closed-loop/analog wiring arrangement needs a separate verified control strategy and must not be switched blindly.

A `scan` request contains a `config` object using the existing scan schema. Physical scans explicitly require `backend: "hardware"`, `mode: "force_volume"`, `speed: 1`, `thermal_mode: "passive"`, no injected fault, and a spring constant matching the local calibration. Start with `mode: "single_curve"` and inspect the saved curve before a small force volume. There is no automatic coarse approach. The selected fine scanner must already be within its verified acquisition envelope. The CLI uses the same bounded native moves, force/optical guards, approach, contact/hold, retraction, pixel traversal and durable storage as the existing scan worker. It never substitutes simulation after a physical connection failure.

Original force–Z/time curves, completed points, partial curves and events are retained in `.local/commissioning/runs/experiments.sqlite3`; the reply gives that path and the CSV ZIP. Physical thermal channels remain unavailable unless a real thermal acquisition adapter is added; no temperature values are synthesized for hardware runs.

Create `.local/commissioning/STOP` or press Ctrl+C to request scan cancellation. A scan's `timeout_s` also requests cancellation. The worker performs its bounded retraction cleanup before USB handles close. STOP remains on disk and blocks subsequent physical commands until explicitly removed after inspection. During a single native motor move, cancellation waits for the bounded controller operation; USB timeouts and Python scheduling prevent this mechanism from being an independent hardware emergency stop. Physical clearance still requires independent verification after a failed command.

## Code flow

1. `afm_cli.py` resolves the backend and calls `afm.cli.main`.
2. `main` validates flags/profile and takes the mailbox lock; import/help does no USB work.
3. `CommandRunner.execute_once` validates the request and durably reserves its ID.
4. `dispatch` checks permissions/STOP before loading transport. Probe uses `commissioning.py`; mapped reads/moves use `ThorlabsCommunication`; scans use `HardwareMicroscope` and `ExperimentManager`.
5. The selected task records replies or original curves, and closes its handles. The durable reply records success or failure, then `write_json` publishes a complete file atomically.
6. On restart, completed IDs return their stored replies; interrupted IDs stay blocked. Saved scans are retained and never automatically resumed.

Protocol references: supplied `APT_Communications_Protocol.pdf`, `KPZ_all.pdf` (PZ requests, protocol pp. 196–204, 224–225) and `KPA_all.pdf` (Quad_Readings/OperMode, protocol pp. 331–332, 336–337). Runtime transport reference: [PyLabLib Thorlabs documentation](https://pylablib.readthedocs.io/en/latest/.apidoc/pylablib.devices.Thorlabs.html).
