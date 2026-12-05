# Physical motor-control tab

Open **Physical control** in the automated application's sidebar. This tab uses the real `pylablib.devices.Thorlabs` gateway. The Experiment simulator and the independent manual-practice interface remain separate.

The tab offers explicit discovery, connection, signal reads, disconnect and best-effort motor-stop requests. Selecting a physical channel displays its USB controller, native readback and maximum increment. A writable motor accepts signed integer relative steps; a writable piezo accepts an absolute voltage. Every command is checked again by Python. The UI never homes, enables outputs, selects voltage ranges, switches input sources or changes feedback modes automatically.

## Voltage review

- The supplied EDU-AFM manual, MTN008707-D02 Revision G, section 6.6.1 (printed page 52, PDF page 59), specifies **75 V** as the default output range and says 100/150 V is unsuitable for the **MAX311D(/M)** stage.
- The installed platform was subsequently identified as **NanoMax 300**, with three **DRV208** screw actuators. The [manufacturer's MAX300 manual](https://thin01mstroc282prod.dxcloud.episerver.net/globalassets/items/m/md/mdt/mdt630b/10997-d02.pdf), 10997-D02 Rev. 29, section 6.1, specifies a **75 V nominal maximum piezo input**. Manual piezo control remains limited to **0–15 V**, with a **0.1 V maximum requested change per command**.
- DRV208 screw motors accept step commands through a separate stepper controller. Their actuator travel is not a safe stage envelope: the NanoMax limits travel to 4 mm total. The manual requires the correct NanoMax/DRV208 actuator profile and warns that these drives have no forward limit switch. Leave screw writes disabled until controller-channel routing, stage-specific limits and the position reference are established. Do not home automatically.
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

During initial connection validation, the installed profile was read-only while the stage model was unknown. No physical voltage change or motor movement was performed. Real motion and force feedback remain unvalidated. The H1600 Cam image is available locally in S-eye; it is not streamed by this application.

After the user identified the NanoMax 300 and confirmed that the cantilever is detached and the bed is lowered, the piezo profile can be commissioned for native voltage commands within the bounds above. This does not enable physical force-volume scans or establish displacement calibration. The DRV208 model identification does not establish its BSC203 channel-to-axis mapping.

**Setting a voltage:** connect, read signals and select a piezo channel. Enter an absolute target within 0.1 V of the latest readback, or use **Prepare +0.1 V / Prepare −0.1 V** to fill it. Press **Set voltage** to send one command. Prepare never sends a hardware command. Readbacks are quantized by the controller; use their actual value for the next increment. Python tolerates only floating-point arithmetic noise at the increment boundary and still rejects larger changes.

## Function flow

1. `start.py` validates the explicit profile and origin; `api.create_app` constructs a disconnected gateway.
2. `main.tsx` selects the independent `PhysicalControl` view. `HardwarePanel` requests passive gateway metadata.
3. Explicit connection opens configured PyLabLib drivers and reads native axes and detector signals. Each physical serial has one shared handle.
4. `PhysicalAxisCommands` validates form values against the displayed envelope and increment, then sends one API request.
5. `ThorlabsCommunication` serializes controller I/O, verifies write permission, source/mode/range and native limits, sends once and checks the final readback. It never retries a failed move or voltage command.
6. Successful commands refresh physical readings; failures show the returned reason and any latched communication fault. Simulation data is never substituted for a physical reply.

## Low-voltage commissioning on 5 December 2026

At the user's request, each of the three KPZ101 piezos was tested with native PyLabLib voltage commands up to 0.3 V, using small increments and a final 0 V request. Raw SET packets and both output-voltage reply types were recorded privately. No range, input source, enable state or detector mode was changed. Screw motors were not moved.

The returned voltage follows the targets but is not an exact digital echo. Immediate replies lag after a change. Later X/Y replies were typically about 0.02 V below the target, while Z was closer. This explains why an immediate comparison within two protocol counts can report a mismatch. The test establishes controller response, not independent electrical accuracy, force feedback or calibrated displacement.

The commissioned manual profile is restricted to **0–0.3 V targets**, **0.05 V maximum requested change**, **0.25 s settling**, and an explicit **±0.03 V controller-readback tolerance**. These values apply to the tested manual range only. Profiles without this explicit allowance retain the strict protocol-count check. Physical acquisition always retains its separate strict check and is still disabled on the lab deployment. Do not extrapolate this low-voltage test to the generic 15 V ceiling.

The interface retains the latest attempted target, reported value, difference and outcome across reconnects until another voltage attempt or a service restart. Diagnostic reads remain available during a fault and do not clear it or permit another write. A mismatch or uncertain transport failure sends no retry. A read-only axis can carry a specific `write_lock_reason`; the schema rejects that reason on a writable axis.

## Screw GUI commissioning on 5 December 2026

The user traced the BSC203 channels and observed physical motion on all three DRV208 motors. Each axis was separately homed using the installed NanoMax profile's 3 mm home offset, reduced speed and verified 0–4 mm profiled-stop software limits. Counter coordinates and nominal step scaling are not independently calibrated displacement measurements.

The private GUI profile adds three screw axes and permits at most **10 µm nominal per command** (8192 controller steps). The existing piezo profile retains its tested 0–0.3 V envelope. Select a coarse axis, read signals, enter a signed nominal distance or use a Prepare button, then press **Move motor**. Prepare only fills the field. Homing is a separate supervised procedure; the GUI never homes or repairs settings automatically.

Every writable `KinesisMotor` axis now requires a `motor_reference` in its profile. Before each move, Python verifies enabled/homed flags, home direction/switch/offset, maximum homing speed, hard-limit configuration, enabled profiled-stop software bounds, maximum velocity/acceleration and the recorded backlash. Reference-read errors latch a communication fault. Changed settings refuse motion. Targets retain the recorded backlash distance from each travel boundary, so an ordinary GUI move cannot return exactly to a boundary with nonzero backlash enabled.

`nominal_steps_per_um` enables micrometre input and display while the API continues to send integer native steps. The private NanoMax profile uses 819.2 nominal steps/µm and a 10 µm backlash margin. Turning a rear knob manually invalidates the reference even if the controller retains its homed flag; re-reference afterward. Vendor applications can reload different settings; the guard refuses such settings rather than treating an old counter as trustworthy. Global Kinesis profile associations are not modified by the app. Physical force-feedback scans remain disabled until separately calibrated and validated.

## KSG101 measured positions

The physical view now shows each configured KSG101's signed position in µm and nm, reported full scale, reference status (Z/N), mode and readout timestamp. The X/Y cards share **Read signals** and **Start live readout** with the KPA101 grid. Missing data stays unavailable; voltage/force mode is never interpreted as position, and unreferenced/zeroing data is labelled invalid. Position is a sensor reading relative to its zero, not a screw counter or independent absolute calibration.

Configure a controller with `driver: "KSG101"`, its verified `sensor_axis` and serial. The adapter opens PyLabLib `BasicKinesisDevice`, checks KSG101 model/serial identity, validates reply IDs/channel/length and reads APT requests 0x07DB (mode/routing), 0x0650 (travel in 100 nm units), 0x0660 (status), and 0x07DD (signed reading). It acknowledges status with 0x0662. Position conversion is signed count × reported full scale / 32767; the unsigned smoothed field is retained separately. A failed sensor reply latches the normal hardware fault.

Sensor zeroing is optional and disabled by default. A commissioned profile must explicitly set `sensor_zero_writes: true` and `paired_piezo_axis` to the verified piezo axis. The GUI requires a separate acknowledgement; Python rechecks that all mapped motors are stationary and all mapped piezos report within 0.01 V of zero, open loop, software-only input. It never changes an output or mode to satisfy those conditions. An already-zeroed sensor retains its reference unless the user acknowledges replacing it and selects **Re-zero**. That request supplies `{"re_reference": true}` to `POST /api/hardware/sensors/{controller_id}/zero`; absent or false preserves the existing reference. One 0x0658 command is sent to the position-mode reader, followed by bounded status verification. Re-zero must expose a new zeroing/unreferenced state before a valid zeroed state is accepted. Failure latches a fault without retry. Sensor zero is different from screw-motor homing. Deployment verification reads the existing reference without zeroing it.

## Lab camera preview

The physical-control page includes an optional **Lab camera · H1600 Cam** preview. The default helper opens exactly one DirectShow video device matching that friendly name through OpenCV/PyGrabber. Keep S-EYE closed during direct preview; stopping the preview releases the USB camera. Camera mode, exposure and stage outputs are left unchanged. **Float preview** keeps a small camera view visible while operating the controls; **Dock preview** returns it to the page.

Install `requirements-camera.txt` in the lab environment. Run `python start_camera.py --directory <private-directory>` through a dedicated background task. Set `AFM_CAMERA_DIRECTORY` on the main server to that same private directory. The server serves only the helper's frames; browser input cannot select a device or file path. Without the configuration, simulator launches show the preview as unavailable and do not capture anything. An optional `--source seye` helper mode captures only a verified `S-EYE.exe` window titled `S-EYE`; that mode requires an interactive desktop task and S-EYE open/restored. It never falls back to desktop-wide capture.

**Start camera preview** requests a 15-second lease, renewed while the browser fetches frames. The helper captures at up to 5 fps only during that lease; navigation or hidden pages stop renewal. JPEG/time/error data is atomically published locally, retaining only the latest frame. Frames older than three seconds are rejected, and the GUI labels an interrupted preview as stale. Stop expires the lease and releases direct USB capture on the helper's next loop. Access uses the existing private application origin; cross-site image embedding is refused. No video recordings are saved by this feature.

## Position-aligner grid

**Physical control → Position aligner** displays each configured KPA101 as a square voltage grid with a centre cross and a measured X/Y marker. The marker uses `signals_v.xdiff` and `signals_v.ydiff`; the controller's `xpos` and `ypos` position-demand outputs are separate signals. SUM is displayed numerically as the total light signal. The protocol definitions are in the supplied KPA manual, Quad_Readings (Issue 37, pages 331–332).

Select ±0.02, ±0.1, ±1 or ±10 V to change the display range only. Positive X points right and positive Y points up; the grid preserves the gateway's PyLabLib X convention. This is a detector-voltage display, not a calibrated beam or stage displacement. Small differences alone do not prove alignment, especially when SUM is low. No optical validity threshold is assumed.

**Read signals** updates the grid once. **Start live readout** requests the existing read-only hardware snapshot, then waits two seconds after each reply before the next request. It checks connection, fault and acquisition ownership before every read; polling pauses during explicit commands and when the page is hidden. Manual commands wait for an in-flight read before submitting. A failed read stops monitoring without retrying. Navigating away stops polling; returning requires explicitly starting it again. The gateway still serializes and checks all physical I/O.

The grid shows the reply timestamp and marks data older than six seconds as stale. Stopped, failed or disconnected monitoring retains a visibly muted last marker; missing or nonfinite X/Y signals draw no marker. Out-of-range values are clipped at the selected grid boundary with an explicit notice. Starting this view never changes controller output, mode, PID, voltage range or connection state. The live option reads all mapped axes and detectors through the existing endpoint and does not enable physical scanning.

## Fine scanner labels

The live profile's `piezo_x`, `piezo_y` and `piezo_z` channels use the KPZ101 voltage drivers for fine piezo positioning. The dropdown labels these **Fine scanner (piezo)**. They are the existing voltage channels, not three additional motors. NanoMax piezo motion is described in section 3.4 of the manufacturer's manual. USB discovery on 5 December found three KPZ101 drivers, the BSC203 screw controller, two KSG101 sensors and the KPA101 detector; it did not identify a separate Thorlabs piezo-motor controller. This inventory does not rule out additional equipment connected by another interface.

The independent manual simulator's coarse/intermediate/fine families are a configurable three-level model, not evidence that three separately controlled positioning levels are installed. Any additional physical scanner needs its own confirmed actuator/controller mapping before appearing as another live channel. Display-label changes leave physical axis IDs and command limits unchanged.
