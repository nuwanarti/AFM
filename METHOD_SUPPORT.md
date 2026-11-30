# AFM methods and interaction plots

Compared with the user-supplied text of [Thorlabs AFM Basics](https://www.thorlabs.com/educational-atomic-force-microscope-afm?tabName=AFM%20Basics) and the supplied Revision G manual. Physics terms below describe the measurement, not a claim of atomic spatial resolution.

| Technique | Earlier application | Simulator now | Calibrated PyLabLib connector now |
| --- | --- | --- | --- |
| Constant force | Partial implementation as contact raster | Adjusts Z to maintain normal force; records deflection and Z-derived height; lifts between lines | Same strategy using controller replies and supplied calibration; sampled Python force control |
| Constant height | Missing | Locks one Z plane for all measurement pixels; records changing force/deflection; records contact loss without inventing height | Same fixed-plane commands, detector acquisition and force/travel guards |
| Lateral-force microscopy (LFM) | Missing | Optional torsion channel on either raster mode; synthetic friction and slope crosstalk; separate forward/retrace records | Reads actual detector YDIFF; retains volts, converts to nN only if a lateral calibration is supplied |
| Force–distance curve | Existing curve stopped at a force setpoint | Guarded contact-reference seek followed by a position ramp toward/away from the surface; no force feedback during the ramp | Same displacement strategy with measured optical force and sensor-estimated contact transitions |
| Force volume | Already available | Complete setpoint/hold/retract cycle at each pixel | Shared strategy through the hardware adapter |
| Force-controlled single curve | Already available | Setpoint, dwell and retraction at the scan-area center | Shared strategy through the hardware adapter |

The previous `contact_raster` identifier remains an alias for constant force. `single_curve` keeps its original force-controlled meaning; `force_distance` is the separate position-controlled method. LFM is an additional channel, not a separate normal-force control loop. Dynamic/tapping AFM is outside the contact-method implementation; Thorlabs states that dynamic mode is not supported by this educational kit.

[Open the six-technique example gallery](examples/index.html) for separate PNG/SVG plots and their simulation settings.

## Reading the plots

Every technique has a **Contact & retraction** panel. A full-width force-versus-fine-Z graph defaults to a contact zoom so short events remain visible. **Whole interaction** restores the full Z range. Below it, normal force, fine Z and probe thermal response retain the complete available sequence on one original time axis. Common event lines and the selected-sample cursor span all three panels. Temperature uses its own readable °C scale; absent samples remain gaps and an absent channel is labeled unavailable. Select a stage or click a recorded sample to inspect it. **Save plot** downloads both graphs, their colored stage legend and event labels in one SVG.

| Stage | Color | Meaning |
| --- | --- | --- |
| Approach | Slate | Moving toward the surface. Van der Waals attraction can occur before attachment. |
| Snap-in | Purple | Contact onset bracketed by the last detached and first attached approach samples. |
| Contact | Green | Compressive contact bends the cantilever under positive normal force. |
| Retraction | Amber | Z withdraws and unloads the cantilever. The detail curve is dashed during withdrawal. |
| Adhesion | Magenta | Negative tensile force while the tip remains attached. |
| Pull-off | Red | Release bracketed by the last attached and first detached withdrawal samples. |
| Fully retracted | Blue | Declared clearance has been reached without contact indicated. |
| Contact lost | Brown | A measurement loses contact; reconstructed height is absent. |

**Adhesion** is attraction that keeps two contacting surfaces attached. **Snap-in** is the transition into contact as attraction destabilizes the tip. **Pull-off** is detachment during withdrawal. The two can occur at different displacements, producing **hysteresis**: the response depends on the direction/history of motion. The simulator uses sphere-plane van der Waals attraction and a phenomenological adhesive contact branch, not a fitted JKR/DMT contact model.

All stage buttons remain visible. A dash marks a stage that was not observed or resolved in the displayed interaction; selecting it explains the missing observation. Diamonds mark the first sample after a contact transition, with the preceding Z coordinate available as its sampling bracket. An event is not extended into an artificial hold. Zero adhesion or coarse sampling can leave no resolved tensile branch.

The contact zoom focuses the latest contact cycle; the lower live timeline retains up to 600 recent samples. Select a saved pixel to inspect its own complete raw sequence. Summary samples are used only when raw data are unavailable, without mixing a different cycle into the current contact graph. Continuous-contact scans retract at line boundaries; interior pixels have only their actual phases. On hardware these are detector-threshold contact-onset/release estimates, not independent proof of a mechanical snap-in. Raw measurements, backend state IDs and acquisition settings are unchanged by the visualization.

Force–distance plots offer fine Z, displacement relative to a contact reference, and estimated tip–sample separation. The reference is estimated from a preliminary seek; it is not an independent distance measurement. Reference-seek samples and the final clearance lift remain in raw exports but are excluded when the chosen ramp axis is unavailable. Missing physical sensors plot as unavailable, never as zero.

**Torsion** is twisting of the cantilever, detected by sideways motion of the reflected laser spot. Friction reverses sign when sliding direction reverses. With the documented sign convention, `(retrace − forward)/2` estimates friction while suppressing contributions that keep their sign, such as ideal slope crosstalk. It assumes comparable load, alignment and motion in both passes; it is not a universal correction for all artifacts. Initial and turnaround columns lack a valid pair of sliding measurements and have no friction estimate. Raw lateral signals remain available there. Uncalibrated physical torsion stays in volts.

## Implementation and limits

`acquisition_methods.py` implements the shared strategies; `instruments.py` supplies synthetic channels; `hardware_microscope.py` sends/receives PyLabLib controller commands. `interaction.py` assigns labels from sampled motion/contact/force. `interactionData.ts` derives conservative event brackets and contact-zoom bounds from these records; `InteractionView.tsx` renders the plots, and `plots.tsx` renders raw force, torsion and thermal curves. CSV/HDF5 retain interaction labels and the additional ramp/lateral axes.

The physical adapter requires explicit launch permission, a connected mapping, measured signed XYZ conversions, calibrated detector sensitivity/spring constant, and an explicitly verified fine-scan clearance/software-control setup. It performs no automatic coarse approach. The current loop is bounded, sampled Python control over sequential USB reads; it is not the manufacturer's KPA101 DSP loop or synchronized NI DAQ acquisition. Contact events are threshold estimates on hardware; a detector signal does not independently prove geometric separation.

The strategies and command routing are tested with synthetic data and fake PyLabLib-shaped controllers. Real transport, KPC101 compatibility, physical accuracy and feedback timing remain unverified. Thermal electronics and sample-temperature inversion are not implemented in the physical connector. Default startup remains simulation-only and performs no USB discovery.

## Selecting lateral and friction channels

All four lateral channels remain selectable in the map menu, with units shown explicitly. A run without lateral recording displays an explanation instead of an empty or fabricated map. Choose **Set up lateral-force scan** to configure Constant force (or retain Constant height), lateral recording and forward/retrace for the next run. This button does not start acquisition or change existing measurements. Start a new scan to acquire these channels, or inspect a saved lateral-force run.

Friction requires paired forward/retrace sliding measurements; initial/turnaround columns remain excluded. Physical channels in nN require measured lateral calibration. If that calibration is absent, the interface offers the corresponding voltage channel. Editing next-run settings does not add channels to an earlier run.
