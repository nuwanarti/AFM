# Physical motor-control tab

Open **Physical control** in the automated application's sidebar. This tab uses the real `pylablib.devices.Thorlabs` gateway. The Experiment simulator and the independent manual-practice interface remain separate.

The tab offers explicit discovery, connection, signal reads, disconnect and best-effort motor-stop requests. Selecting a physical channel displays its USB controller, native readback and maximum increment. A writable motor accepts signed integer relative steps; a writable piezo accepts an absolute voltage. Every command is checked again by Python. The UI never homes, enables outputs, selects voltage ranges, switches input sources or changes feedback modes automatically.

## Voltage review

- The supplied EDU-AFM manual, MTN008707-D02 Revision G, section 6.6.1 (printed page 52, PDF page 59), specifies **75 V** as the default output range and says 100/150 V is unsuitable for the **MAX311D(/M)** stage.
- The KPZ101's **±15 V supply rails** are different from its high-voltage piezo output. The [manufacturer's KPZ101 specifications](https://www.thorlabs.com/catalogpages/Obsolete/2024/KPZ101.pdf) list output capability up to 150 V and the separate power-supply requirements. Controller capacity does not establish an attached stage's rating.
- `HardwareProfile.manual_voltage_limit_v` defaults to **15 V**, accepts a positive finite ceiling no greater than 75 V, and limits manual voltage commands even when an axis has a wider envelope. Supply the actual verified stage envelope for every axis. A lower applicable actuator limit takes precedence.
- Manual output requests additionally require a controller range no greater than 75 V, an enabled open-loop channel, software-only input source, the axis's absolute bounds and its maximum per-command increment. The software refuses incompatible settings instead of changing them.
- This manual ceiling governs commands outside a claimed acquisition session. A separately verified physical acquisition retains its own calibrated, at-most-75-V stage envelope and axis limits; opening this tab does not enable that acquisition.

Readbacks include the selected controller range and input sources. A commanded voltage is not independently measured high voltage or calibrated displacement. Software bounds do not verify probe clearance. Stop holds piezo voltage; it is not automatic retraction or an independent hardware emergency stop.

## Installed-module mapping

The reported older EDU-AFM arrangement has three KPZ101 piezo drivers, two KSG101 strain-gauge readers and one KPA101 optical detector controller. Sensors are not positioning motors. Their positions on a hub and their USB enumeration order do not establish which piezo is X, Y or Z. The stage/actuator model, serial-to-axis mapping and mechanical direction must be checked before enabling writes. A separately discovered stepper controller must not be assigned to the screw motor without confirming its attached actuator and channel.

For inspection, a local profile can map confirmed piezo controllers with `writable: false` and detector writes disabled. Such channels still appear in the selector and can be read. The app cannot enable them through the browser. Enable a channel in the local profile only after recording verified actuator limits, increments, axis direction and tip clearance. Never commit device serials or a local profile to the public repository.

Launch physical communication explicitly, preserving the private HTTPS origin:

```powershell
python start.py --enable-hardware --hardware-profile config/hardware.local.json --external-origin https://lab-computer.example-tailnet.ts.net
```

Profiles saved with or without a UTF-8 BOM are accepted. Startup loads the profile but leaves USB controllers disconnected. Opening a tab requests metadata only. Use **Connect controllers**, then **Read signals** for physical replies. Closing an entirely read-only profile sends no motor stop or output-change commands.

## Validation on 4 December 2026

The Python suite passed all 102 tests locally and on the lab computer. TypeScript validation, the production build and all 12 frontend data checks passed. The lab browser connected to the three KPZ101 channels and the KPA101 detector through PyLabLib. Readbacks reported zero commanded piezo voltage, with the controller range and software input source exposed in the interface.

The installed profile remains read-only because the mechanical stage model, actuator limits and probe clearance have not been established. No physical voltage change or motor movement was performed. Real motion and force feedback remain unvalidated. The H1600 Cam image is available locally in S-eye; it is not streamed by this application.

## Function flow

1. `start.py` validates the explicit profile and origin; `api.create_app` constructs a disconnected gateway.
2. `main.tsx` selects the independent `PhysicalControl` view. `HardwarePanel` requests passive gateway metadata.
3. Explicit connection opens configured PyLabLib drivers and reads native axes and detector signals. Each physical serial has one shared handle.
4. `PhysicalAxisCommands` validates form values against the displayed envelope and increment, then sends one API request.
5. `ThorlabsCommunication` serializes controller I/O, verifies write permission, source/mode/range and native limits, sends once and checks the final readback. It never retries a failed move or voltage command.
6. Successful commands refresh physical readings; failures show the returned reason and any latched communication fault. Simulation data is never substituted for a physical reply.
