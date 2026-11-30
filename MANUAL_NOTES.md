# Supplied AFM manual: implications for this application

Source: [Thorlabs EDU-AFM1 / EDU-AFM1/M User Guide, MTN008707-D02](<C:/Users/attygalle/Downloads/mtn008707-d02.pdf>), **Revision G, 3 November 2025**, 160 PDF pages. References below use the printed page numbers; printed page 1 is PDF page 8. Component/wiring tables and figures were checked visually as well as through extracted text.

This revision is newer than the Revision D manual reviewed earlier. Its component list describes the stock kit, not proof that the thesis instrument has the same controllers or wiring. The original PFM script may describe modifications to that kit. The manual is reference material, not authorization to operate connected hardware.

## Documented hardware

| Item | Manual location | Meaning for the software |
| --- | --- | --- |
| MAX311D(/M), three-axis NanoMax stage with differential drives and closed-loop piezos | Section 4.4, printed p. 10 | The stock coarse/fine mechanical approach uses adjustment screws; separate motorized coarse/intermediate stages are not established by this component list. |
| Three KPC101 piezo and strain-gauge controllers | Section 4.4, p. 10; wiring pp. 26-28 | The current kit uses separate X, Y and Z controller units. Do not substitute an assumed three-channel inertial piezo motor or infer a shared serial. |
| PDQ80A quadrant photodiode and KPA101 controller/DSP | Section 4.2, p. 8 | Deflection signals and total optical intensity come from the detector. The KPA101 DSP owns the kit's constant-force feedback loop. |
| KEH6 controller hub | Section 4.4, p. 10 | The hub carries USB/power and controller-to-controller signals. Being on this hub does not by itself establish PyLabLib's `is_rack_system=True` protocol setting. |
| National Instruments 6002 AFM USB DAQ | Section 4.5, p. 11 | Real scan acquisition needs an NI acquisition path; the original script's Zurich Instruments connection is a different device/interface. |
| Older kit arrangement: three KPZ101 and two KSG101 controllers | Section 6.8, pp. 62-63 | Driver mappings, strain-gauge acquisition and hub routing depend on the kit generation. The manufacturer's application supports mixed generations; this custom application has not established equivalent compatibility. |

The generic `config/hardware.example.json` remains a **schema illustration**, with deliberately invalid zero serials and disabled writes. It is not a preset for the Revision G kit. The implemented PyLabLib classes do not by themselves verify KPC101 operation or strain-gauge feedback support; those commands and readbacks still need controller-specific verification before a real acquisition adapter is enabled.

## Documented signal path

Sections 5.1.10 and 6.1, printed pp. 29-30 and 42, assign the standard analog inputs as follows:

| DAQ input | Source | Meaning |
| --- | --- | --- |
| AI0 | Z controller monitor output | Electrical monitor of Z drive; convert to height only with the applicable monitor/stage calibration. |
| AI1 | KPA101 XDIFF output | Normal bending-related beam deflection for the documented detector orientation. |
| AI2 | KPA101 YDIFF output | Orthogonal/lateral bending-related deflection. |

The photodiode SUM signal is proportional to received light intensity, not height or temperature. Detector orientation determines how XDIFF/YDIFF correspond to normal and lateral deflection. Section 6.2, printed pp. 43-44, explains the normalized signals and the dependence on orientation.

The manufacturer's physical constant-force loop is:

```text
Tip/sample force -> cantilever bending -> reflected laser spot
  -> photodiode XDIFF -> KPA101 DSP feedback
  -> Z controller -> stage motion -> changed tip/sample force
```

The acquisition computer records the Z monitor and other channels. Configuring a controller's PID is different from executing a Python feedback iteration at every tick. The current simulator's `_feedback()` is an analytical software approximation; it is not a reproduction or replacement of the KPA101 DSP implementation.

## Two different feedback loops

The manual distinguishes **strain-gauge position feedback** from **cantilever-force feedback**:

- X/Y strain gauges measure piezo displacement so the controller can regulate position. A strain gauge is a sensor whose electrical response changes when the stage deforms.
- Normal-force feedback uses the optical beam position on the photodiode to adjust Z and hold cantilever bending near its setpoint.
- For Z force feedback, the documented input-source arrangement changes between software-only control and combined controller/software input; it is not the same as manually setting a voltage with a software-only output.

See Sections 6.2, 6.6.1-6.6.3 and 6.8, printed pp. 43-44, 52-56 and 62-63. The app's manual voltage gateway intentionally accepts software-only, open-loop outputs; it does not configure the manufacturer's external force-feedback wiring.

## Acquisition modes: manual versus application

| Manual mode | Principle | Current application |
| --- | --- | --- |
| Constant force | Keep cantilever bending constant by adjusting Z; use the calibrated Z response as topography. | `constant_force` (and legacy `contact_raster`) implements this principle with line lifts and optional retrace. The calibrated connector uses sampled software feedback, not the manufacturer's DSP loop. |
| Constant height | Keep stage Z fixed while scanning laterally and record changing cantilever deflection; normal Z feedback is off. | `constant_height` now holds one Z measurement plane across the scan, with force guards and explicit loss-of-contact records. Shared by simulation and the calibrated connector. |
| Force-distance curve | Ramp Z toward and away from the surface while recording deflection; the manual specifies disabling normal Z feedback. | `force_distance` now acquires a position ramp after a guarded contact-reference seek. `single_curve` retains the separate force-setpoint/hold behavior. The ramp does not run normal-force feedback. |
| Repeated independent force-distance interactions across a map | Not identified as the manual's constant-height mode. | `force_volume` is the requested per-pixel approach/measure/retract strategy, with an optional thermal dwell/sweep. |

See Sections 6.3-6.5, 7.4 and 8.5-8.6. The manual also describes acquiring forward/backward images and a default fast-axis orientation; the simulator currently uses X as its fast coordinate. Neither axis convention nor detector-force sign should be copied to physical hardware without checking the installed orientation.

The phrase "two ways of scanning" in the thesis conversation refers to **force volume versus contact raster with line lifts**. The manual's **constant height versus constant force** distinction describes whether normal-force Z feedback is enabled. These are related but different choices.

## Mechanical approach and displacement

Section 7.3, printed pp. 66-69, describes a **manual** approach with coarse and fine adjustment screws while monitoring the feedback response. The Z piezo backs away as contact occurs. It does not establish a stock motorized coarse-approach controller or a separate intermediate piezo motor.

The app's simulated coarse/intermediate/fine sequence represents the intended thesis architecture. The original PFM script's motor declarations are placeholders; the manual does not validate their model or serial mapping.

The manual associates the stage's full piezo range with approximately 20 micrometres over 75 V (p. 69). It also requires calibration because stage/controller combinations differ (Section 6.6.4, pp. 57-59). This nominal ratio must not be treated as an exact nanometre conversion for measured data.

Section 6.6.1, printed p. 52, states that controller ranges of **100 V and 150 V are unsuitable for MAX311D(/M)**. The adapter's generic commissioning schema ceiling of 150 V describes possible controller API values; acquisition profiles impose a separate ceiling of at most 75 V; it is not an allowed voltage for this stage. A profile for the documented kit must impose the stage's applicable limit of 75 V or a stricter verified envelope, with suitable increment limits.

The simulator's -900 to 500 nm fine-Z envelope, fixed -850 nm emergency retraction, synthetic deflection sensitivity, force setpoints and thermal parameters are independent model choices. They are not settings taken from this manual.

## Remaining hardware work

The supplied manual establishes how the stock AFM is organized; it does not provide a complete Python API specification for every controller. Physical scanning still needs:

1. Verified installed-controller generation and driver commands, especially KPC101 and any KSG101 strain-gauge readbacks.
2. Verified XYZ units, direction signs, travel envelopes and position/voltage calibration.
3. The intended ownership of normal-force feedback, including controller signal routing and detector setpoint calibration.
4. NI DAQ channel configuration and synchronized acquisition appropriate to scan speed.
5. A deliberate approach/retract procedure for the actual mechanical or motorized stages.
6. Separate thermal-probe electronics, excitation and calibration for the thesis SThM extension. The stock manual's photodiode is not a sample-temperature sensor.

No physical settings, outputs or device connections were changed during this manual review. See `CODE_FLOW.md` for what the current code actually executes in each scenario.

The webpage comparison, lateral-force channel, snap-in/pull-off model and recorded phase plots are documented in [METHOD_SUPPORT.md](METHOD_SUPPORT.md). Installed software was subsequently inspected read-only; see [INSTALLED_SOFTWARE.md](INSTALLED_SOFTWARE.md).
