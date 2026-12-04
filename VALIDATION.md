# Validation record

## Lab deployment and private HTTPS — 4 December 2026

All **97 backend tests passed** on the lab Windows computer in 44.09 seconds. The earlier 96-test suite also passed locally; all 21 focused manual/access checks passed locally after the manual HTTPS addition. Starlette reported one TestClient/httpx deprecation warning. All 12 frontend checks, TypeScript validation and the production build passed. The automated React source and compiled assets are unchanged; the manual interface's workspace link now follows the instrument hostname when viewed through HTTPS.

A fresh project virtual environment was installed from the public Git repository. The automated and manual applications run as independent Windows startup tasks, bound to loopback, behind separate private Tailscale Serve HTTPS ports. Each admits only its configured exact HTTPS origin alongside localhost. The automated service also supports encrypted live WebSocket connections. Both services remained available after their deployment SSH commands finished. Tailscale unattended mode is configured. A reboot or Windows sign-out was not performed. The manual service uses a verified free port because its default port belongs to another instrument application.

A 4 × 4 simulated force-volume run completed through the deployed HTTP API: all 16 curves were stored, the first curve retained 204 samples, and CSV ZIP plus HDF5 exports succeeded. A separate single curve was started and completed through the deployed browser interface over HTTPS. Its saved run and two consecutive live WebSocket frames were then verified through the private HTTPS address. The browser displayed the force, Z and thermal plots with contact-stage annotations. Fresh-install testing exposed the missing optional WebSocket transport; `requirements.txt` now requests `uvicorn[standard]` so new installations include it.

A separate manual simulation cycle used coarse Z +200 nm, intermediate Z +100 nm, fine Z +40 nm, a contact hold and fine Z −400 nm. The private HTTPS API saved one point with 500 original samples; session CSV retained 506 samples. Recording was paused afterward. The deployed manual browser interface showed the saved point, contact-stage force curve and aligned force, total-Z and thermal responses. These were virtual moves only.

The explicit read-only PyLabLib/APT probe successfully queried all seven detected controllers: three KPZ101 piezo controllers, one KPA101 quadrant detector, two KSG101 strain-gauge controllers and one BSC203 stepper controller. KSG101 checks were identity-only. The KPZ status request uses the full status-update command `0x0660`. The BSC203 responded at rack motherboard destination `0x11`; its reported chassis serial differs from its USB serial, and both are retained in the private probe result without asserting an axis identity.

The deployed web application remains simulation-only. No physical movement, piezo output change, automatic approach or material scan was performed. These results establish USB communication and software deployment, not axis mapping, force/displacement calibration, closed-loop timing or thermal measurement accuracy. Device serials, local configuration, deployment logs and SSH credentials are excluded from the public repository.

## CLI and file commissioning — 1 December 2026

All **85 backend tests passed** on Windows/Python 3.12.3, including 11 new CLI/protocol checks and two additional final-readback failure checks. The command tests cover the supplied KPA SUM scaling endpoints, per-model read-only query allowlists, cleanup after timeout, hardware/motion/STOP gates, malformed and BOM JSON files, stale initial position rejection, bounded step/voltage commands, cached replies and interrupted-ID rejection. A 4 × 4 simulated force volume completed through the file dispatcher with SQLite and CSV ZIP output. An explicit hardware single curve completed through the real acquisition adapter against fake USB drivers, with no simulation fallback. Wrong motor-counter and voltage readbacks latch faults without retrying commands.

A separately launched mailbox process accepted an atomically renamed UTF-8/BOM request and wrote a complete environment reply; that round trip did not access USB. PowerShell syntax validation passed for `Commission-AFM.ps1`, and Git whitespace checks passed. The existing frontend source and compiled interfaces were not modified.

The supplied APT/KPZ/KPA protocol PDFs were read and the detector conversion table was visually checked. Local PyLabLib 1.4.5 constructor/query source was audited. These checks do **not** establish a real connection, verified axis wiring, stage/cantilever calibration, physical motion or a real material scan. The lab computer must run the deployed probe and supply its local results before those commissioning steps can be verified. No local USB enumeration or physical command was performed during this implementation.

Validated on 11 November 2026 using Python 3.12.3 on Windows. Direct dependency versions are in `requirements-tested.txt`; the React build has a committed npm lockfile.

## Automated checks

**40 tests passed** on the final backend source, including 18 PyLabLib communication checks. The installed PyLabLib 1.4.5 driver signatures were checked without constructing or enumerating USB devices. Tests exercise grid coordinates, contact and thermal response, all acquisition modes, reconstruction error, force bounds, pause/resume/stop, all four injected fault classes, reset, passive operation, excitation sweeps, reproducibility, annotation persistence, restart recovery, HDF5/CSV export, API validation and live WebSocket delivery. HTTP tests use isolated temporary stores. Importing the API module does not initialize or modify the user's data store.

**TypeScript validation and production frontend build passed.** The compiled application is included and does not fetch a framework or fonts from the internet at runtime.

## Browser workflow

- Inspected the desktop workspace and narrow in-app-browser layout.
- Started a 24 × 24 force-volume scan through the interface.
- Paused during acquisition; the interface reported a retracted tip and retained 180 acquired points.
- Resumed and completed all 576 points. The displayed height reconstruction RMSE was approximately 0.19 nm against this synthetic surface.
- Selected an acquired pixel, labeled it accepted, and saved an annotation.
- Downloaded the HDF5 export through the browser. Reopening that downloaded file confirmed 576 curves, the saved label, synthetic calibration metadata, and separate measured/truth groups.
- Verified that the saved run appeared in the run library.

These checks validate software behavior on synthetic data. They do not establish physical instrument accuracy, real-time controller timing, probe safety, or quantitative sample-temperature calibration. Physical hardware remains disabled.

## Function documentation update

Documented 163 Python function definitions and 30 named frontend functions. Python executable ASTs were compared before and after documentation insertion; frontend emitted JavaScript tokens were compared before and after JSDoc insertion. All 40 existing tests passed again, and TypeScript plus Vite production build passed. The compiled frontend asset hashes remained unchanged. CODE_FLOW.md describes all execution scenarios; MANUAL_NOTES.md records the supplied Revision G manual review. No physical hardware was opened or configured.

## Contact methods and phase plots — 12 November 2026

**62 backend tests passed** after adding the shared constant-force/height/distance strategies, optional LFM/retrace, calibrated physical adapter and observed-state labels. Tests cover fixed measurement Z, contact-loss null heights, constant-force regulation, direction/material friction contrast, invalid turnaround pairing, attraction/snap-in/adhesive pull-off, ramp-axis exports and recorded phase examples for every method. Physical paths use fake PyLabLib-shaped devices that respond to received commands, not connected microscope hardware.

Connector tests cover all five strategy IDs, exclusive command ownership, raw lateral voltage without invented nN calibration, absent thermal/truth channels, HDF5 missing-channel handling, rejection without calibration, and reservation release after a pre-worker storage failure. Existing scan/fault/storage/API/driver-contract checks continue to pass. An AST check found no undocumented function definitions in backend/afm.

TypeScript validation and the Vite production build passed. In the local browser, a position-controlled force–distance run completed, the separation axis and adhesive-state inspector worked, and Save plot downloaded a valid SVG containing 1,205 plotted line elements. A constant-force LFM run completed all 128 forward/retrace records, and the paired friction map plus pass controls were checked. A constant-height run completed all 64 points; saved-curve inspection, adhesive-state selection and the final built interface were verified after reload/reconnection. The source includes six separate synthetic PNG/SVG example figures, generated in isolated temporary stores and visually inspected for layout and labels. The examples did not modify the user's experiment database.

Read-only installed-software inspection located EDU-AFM and NI-DAQmx runtime components; see INSTALLED_SOFTWARE.md. No vendor application was launched, no device enumeration was requested and no physical output was changed. These checks verify software behavior; physical transport, KPC101 compatibility, independent displacement/clearance, force-loop timing and thermal calibration remain unverified.

## Lateral-channel selector correction — 12 November 2026

TypeScript validation and the production frontend build passed. Browser regression checks selected lateral torsion (V), lateral force (nN), friction half-difference (V) and friction half-difference (nN) on a run without lateral recording; all remained selectable and displayed acquisition guidance rather than fabricated maps. The setup button enabled compatible contact mode, lateral recording and forward/retrace for the next scan without starting it or altering existing data. All four recorded maps were then verified using the saved UI check lateral-force dataset. Units distinguish the two friction entries. No backend, acquisition strategy or physical connection was changed.

## Explicit contact stages and zoom — 12 November 2026

Eight focused frontend checks passed for contact-onset/release brackets, compressive and tensile classification, detached attraction, missing adhesion, lateral contact loss, invalid/reference/reversed-time samples, latest complete/partial cycle selection, unchanged raw readings and contact/full-range bounds. Run with `npm test` in `frontend`; the checks use Node's built-in test runner and the existing TypeScript compiler.

TypeScript validation and the production Vite build passed. Browser inspection used the existing completed force-volume run `d93f0ad8ac57`, saved pixel 575. All four stage callouts appeared with distinct colors; selecting adhesion and the transition stages displayed recorded values/brackets. Contact detail and Whole interaction switched the Z range while retaining the full available time sequence. The plot uses the entire card width to keep labels readable. The rendered standalone SVG includes both plots, annotations and all eight legend entries.

No backend, physics model, acquisition settings, saved experiment, or hardware connection was changed. Snap-in and pull-off labels identify sampled contact transitions; the first post-transition sample is marked and the preceding coordinate brackets the event. The interface explains that hardware threshold transitions do not independently establish a mechanical snap-in. Unobserved or unresolved stages remain explicit rather than being synthesized.


## Aligned probe thermal response — 12 November 2026

The recorded-sequence overview now stacks normal force, fine Z and probe thermal response on identical original timestamps. Contact transitions and the selected-sample cursor span all three panels. The selected readout includes probe temperature in °C; all channels are retained in the standalone SVG. Temperature tick precision adapts to small changes, with finite padding for constant-temperature traces. Missing thermal samples break the curve; a completely absent channel displays “No probe temperature recorded”.

All **12 frontend checks passed**, including four additional checks for original-timestamp alignment, thermal gaps/NaN/absent channels and constant-temperature scaling. TypeScript and the production build passed. Browser verification on the same saved force-volume pixel showed all three curves, aligned snap-in/pull-off markers and a temperature readout after clicking the thermal panel. The saved preview demonstrates the simulated thermal drop during contact and recovery after release. No new scan or physical connection was started for these checks.


## Separate manual-control GUI — 12 November 2026

All **72 backend tests passed**, including ten new deterministic/API checks for all three motion stages, total-Z composition, manually completed contact/adhesion/release, lateral clearance and capture restrictions, stop/hold behavior, force-fault preservation, rejected/incomplete saves, pause/new-session persistence, atomic command rejection, display reduction and separation from the original automated manager. The ten manual checks passed again after adding CSV point labels and saved simulation configuration. All **12 existing frontend checks** passed. TypeScript validation and the dual-entry production build passed.

A complete browser workflow used manual session `bf1553d5fd1b`: coarse X, intermediate Y and fine X positioning reached (0.250, 0.100) µm. A recorded point then used +200 nm coarse Z, +100 nm intermediate Z and +40 nm fine Z, held positive contact, withdrew fine Z by 400 nm, saved “Manual GUI point” and inspected its curve. The saved result showed approximately 4.16 nN normal force and 0.78 nm estimated height on the synthetic tilted plane. It is a model estimate affected by indentation, not independent displacement metrology.

The UI Stop button interrupted a separate requested 500 nm fine-X move after approximately 26 nm; recording was then paused. The downloaded SVG parsed successfully with all four contact-stage labels, independent text styling, force/total-Z/thermal panels and the complete legend. The downloaded CSV contained 4,738 original session samples, including 1,738 point samples with stage coordinates, labels and height estimates; total Z equaled the sum of the recorded three-stage Z displacements.

Hash comparisons confirmed the original automated `main.tsx`, `styles.css`, `api.py` and `start.py` files are unchanged. The rebuilt original scan workspace loaded normally in a separate check tab. Health checks confirmed both local services are healthy with physical hardware disabled. No existing automatic acquisition was stopped or changed, and the supplied PFM script was only read.
