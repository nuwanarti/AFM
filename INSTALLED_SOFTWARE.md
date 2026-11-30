# Installed AFM software inspection

The user corrected the installation location to `C:\Program Files (x86)\National Instruments`. Read-only inspection found NI MAX, NI-DAQ, Shared, CompactRIO and PXI components there. These are NI runtime/driver utilities. The NI-DAQmx runtime DLL `nicaiu.dll` is present in both Windows System32 and SysWOW64, with file version **14.5.0f0**. This establishes an installed runtime, not a connected or verified DAQ device.

The Thorlabs application itself is installed at:

```text
C:\Program Files (x86)\Thorlabs\EDU-AFM\Bin\EDU-AFM.exe
```

Its configuration identifies EDU-AFM, reports an application-setting version of **1.3.0**, and targets .NET Framework 4.6.2. Windows executable file metadata reports **1.0.5.0**. These are different version fields; neither was treated as the uniquely authoritative product version.

The installation contains `AFM.Hardware.dll`, `AFM.Shared.dll`, `DAQReader.dll`, `LockIn.dll`, `APT_CMD_LIB.dll`, FTDI libraries and UI dependencies. The configuration includes piezo/photodiode/strain-gauge settings and NI acquisition-rate/range settings. Those settings are defaults, not measured calibration or evidence of the currently installed hardware mapping.

No documented external simulator API, SDK samples or simulator configuration was found in the inspected installation. A text/identifier search of the principal application assemblies also did not establish such an interface. This limited inspection does not prove that no internal simulation code exists. The application was not launched, controller constructors were not called, and no USB/DAQ enumeration or output changes were performed.

The installed binaries are not automatically treated as a callable public API. The app continues to use its local AFM physics model for simulation and PyLabLib for the explicitly enabled physical connector. NI DAQ streaming and the manufacturer's internal application interfaces require separate verification before integration. See [THORLABS.md](THORLABS.md) for the distinction between the Kinesis controller simulator and a complete AFM physics simulator.
