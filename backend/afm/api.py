"""Local API with simulated acquisition and an explicitly enabled PyLabLib gateway."""
from contextlib import asynccontextmanager, suppress
from pathlib import Path
import asyncio
import os

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .engine import ExperimentManager
from .instruments import InstrumentFault
from .models import CurveLabel, JogCommand, ScanConfig
from .hardware_config import DetectorMode, DetectorPID, HardwareProfile, RelativeMove, VoltageCommand, SensorZeroCommand
from .thorlabs import ThorlabsCommunication
from .hardware_microscope import HardwareMicroscope
from .physics import surface_at
from .storage import RunStore
from .web_access import external_origin as validate_external_origin
from .camera import configured_camera


ROOT = Path(__file__).resolve().parents[2]


def create_app(data_dir=None, *, hardware_profile=None, hardware_enabled=False, hardware=None, external_origin=None):
    """Construct the FastAPI application, store, virtual acquisition manager and separately
    gated PyLabLib gateway. Optionally validate a hardware profile from the explicit
    launch environment. Register HTTP/WebSocket routes, error handling and the compiled
    React frontend; constructing the gateway never opens controllers.
    """
    if hardware_profile is None and os.environ.get("AFM_ENABLE_HARDWARE") == "1":
        profile_path = os.environ.get("AFM_HARDWARE_PROFILE")
        if not profile_path:
            raise ValueError("AFM_HARDWARE_PROFILE is required when physical communication is enabled.")
        hardware_profile = HardwareProfile.model_validate_json(Path(profile_path).read_text(encoding="utf-8-sig"))
        hardware_enabled = True
    communication = hardware or ThorlabsCommunication(hardware_profile, enabled=hardware_enabled)
    camera = configured_camera()

    @asynccontextmanager
    async def lifespan(application):
        """Keep shared services alive while FastAPI is running. On graceful shutdown,
        cancel/join the virtual acquisition worker, then disconnect any separate
        PyLabLib session. An idle simulation launch has no physical devices to close.
        """
        yield
        application.state.manager.shutdown()
        with suppress(OSError):
            camera.stop()
        communication.disconnect()

    trusted_origin, trusted_hostname = validate_external_origin(external_origin or os.environ.get('AFM_EXTERNAL_ORIGIN'))
    application = FastAPI(title="SThJump Studio", version="0.2.0", lifespan=lifespan)
    hosts = ["127.0.0.1", "localhost", "testserver"]
    if trusted_hostname:
        hosts.append(trusted_hostname)
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    store = RunStore(Path(data_dir or os.environ.get("AFM_DATA_DIR", ROOT / "data")))
    manager = ExperimentManager(store, hardware_factory=lambda config: HardwareMicroscope(communication, config))
    application.state.manager = manager
    application.state.store = store
    application.state.hardware = communication

    @application.middleware("http")
    async def local_origin(request: Request, call_next):
        """For HTTP writes carrying an Origin header, require the local app or allowed Vite
        development origin. Reject other origins with 403, forward allowed requests, and
        disable caching for API responses so live state is not stale.
        """
        origin = request.headers.get("origin")
        if request.url.path == '/api/camera/frame.jpg' and request.headers.get('sec-fetch-site') == 'cross-site':
            return JSONResponse({'detail': 'Camera preview must be viewed within the application.'}, status_code=403)
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
            allowed = {f"http://{request.headers.get('host')}", "http://127.0.0.1:5173", "http://localhost:5173"}
            if trusted_origin:
                allowed.add(trusted_origin)
            if origin not in allowed:
                return JSONResponse({"detail": "Requests must originate from the local application."}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.exception_handler(ValueError)
    async def invalid_request(request, error):
        """Convert an application ValueError, such as an invalid state transition, into a
        JSON 409 conflict response. Pydantic request-schema failures use FastAPI
        validation handling instead.
        """
        return JSONResponse({"detail": str(error)}, status_code=409)

    @application.exception_handler(InstrumentFault)
    async def instrument_error(request, error):
        """Convert an InstrumentFault from virtual motion or the PyLabLib gateway into a
        JSON 409 response containing the failure reason.
        """
        return JSONResponse({"detail": str(error)}, status_code=409)

    @application.exception_handler(KeyError)
    async def missing_record(request, error):
        """Convert a missing stored run or curve KeyError into a JSON 404 without exposing
        internal database details.
        """
        return JSONResponse({"detail": "The requested run or curve does not exist."}, status_code=404)

    @application.get("/api/health")
    def health():
        """Report service availability, simulated scan backend, hardware-communication
        enable flag and version. This endpoint does not poll hardware.
        """
        return {"status": "ok", "backend": manager.instrument.backend, "hardware_enabled": communication.enabled, "version": "0.2.0"}

    @application.get("/api/hardware/status")
    def hardware_status():
        """Return PyLabLib gateway metadata and session state without importing drivers,
        searching USB or moving an axis.
        """
        return communication.status()

    @application.get('/api/camera/status')
    def camera_status():
        """Expose S-EYE preview configuration and freshness without starting capture."""
        return camera.status()

    @application.post('/api/camera/start')
    def camera_start():
        """Request the configured lab window preview; camera and stage settings remain unchanged."""
        return camera.start()

    @application.post('/api/camera/stop')
    def camera_stop():
        """Stop renewing the preview without closing S-EYE or the physical camera."""
        return camera.stop()

    @application.get('/api/camera/frame.jpg')
    def camera_frame():
        """Return a recent S-EYE JPEG; stale or unavailable images produce an explicit error."""
        jpeg, captured = camera.frame()
        return Response(jpeg, media_type='image/jpeg', headers={'Cache-Control': 'no-store', 'X-Capture-Time': str(captured)})

    @application.post("/api/hardware/discover")
    def hardware_discover():
        """Explicitly request enabled Windows Kinesis USB enumeration and return
        serial/description pairs.
        """
        return {"devices": communication.discover()}

    @application.post("/api/hardware/connect")
    def hardware_connect():
        """Open the validated physical controller mapping through PyLabLib and return
        initial readbacks. Normal simulation mode rejects this request.
        """
        return communication.connect()

    @application.post("/api/hardware/disconnect")
    def hardware_disconnect():
        """Request best-effort motor stops and close the separate PyLabLib session; do not
        claim physical retraction.
        """
        return communication.disconnect()

    @application.post("/api/hardware/readings")
    def hardware_readings():
        """Explicitly poll connected physical axes and quadrant detectors through the
        shared gateway lock, including diagnostic reads that preserve a fault latch.
        These readings do not replace simulated scan data or clear a write fault.
        """
        return communication.read(allow_fault=True)

    @application.post("/api/hardware/stop")
    def hardware_stop():
        """Request best-effort stops for mapped physical motor channels. Voltage outputs
        are held and physical stopping is not verified.
        """
        if manager.instrument.backend == "hardware" and manager.state in {"approaching", "running", "pausing", "paused"}:
            manager.control("stop")
        return communication.stop()

    @application.post("/api/hardware/axes/{axis_id}/move")
    def hardware_move(axis_id: str, command: RelativeMove):
        """Forward a validated integer relative-step command to a writable mapped hardware
        axis. Native-unit travel/status guards remain inside the PyLabLib adapter.
        """
        return communication.move_relative(axis_id, command.distance_steps)

    @application.post("/api/hardware/axes/{axis_id}/voltage")
    def hardware_voltage(axis_id: str, command: VoltageCommand):
        """Forward a validated absolute voltage command to a writable piezo-controller
        axis. Do not treat the voltage as measured nanometres.
        """
        return communication.set_voltage(axis_id, command.voltage_v)

    @application.post("/api/hardware/detectors/{controller_id}/pid")
    def hardware_pid(controller_id: str, command: DetectorPID):
        """Forward validated normalized p/i/d gains to a quadrant detector only when the
        hardware profile permits detector writes.
        """
        return communication.configure_detector(controller_id, pid=command.model_dump())

    @application.post('/api/hardware/sensors/{controller_id}/zero')
    def hardware_sensor_zero(controller_id: str, command: SensorZeroCommand | None = None):
        """Explicitly zero one commissioned sensor; the gateway verifies stationary zero-drive conditions."""
        return communication.zero_strain_gauge(controller_id, re_reference=command.re_reference if command else False)

    @application.post("/api/hardware/detectors/{controller_id}/mode")
    def hardware_mode(controller_id: str, command: DetectorMode):
        """Forward an explicitly chosen detector operation mode through the permission-
        checked PyLabLib gateway.
        """
        return communication.configure_detector(controller_id, mode=command.mode)

    @application.get("/api/methods")
    def methods():
        """Describe implemented contact methods and the gated physical acquisition path."""
        return {"source": "Thorlabs EDU-AFM AFM Basics", "dynamic_modes_available": False,
                "methods": [
                    {"id":"constant_force", "simulator":True, "connector":True, "normal_feedback":True},
                    {"id":"constant_height", "simulator":True, "connector":True, "normal_feedback":False},
                    {"id":"lateral_force", "simulator":True, "connector":True, "kind":"optional channel on either contact raster"},
                    {"id":"force_distance", "simulator":True, "connector":True, "normal_feedback":"reference approach only; ramp is position controlled"}],
                "hardware_ready": communication.status()["hardware_scanning_available"],
                "hardware_feedback": "bounded sampled Python control; not vendor DSP",
                "hardware_thermal_available":False}

    @application.get("/api/defaults")
    def defaults():
        """Return the validated default ScanConfig as JSON so the frontend starts with
        backend-supported values.
        """
        return ScanConfig().model_dump()

    @application.get("/api/live")
    def live():
        """Return one locked, deep-copied virtual acquisition snapshot for initial loading
        or HTTP fallback polling.
        """
        return manager.snapshot()

    @application.websocket("/api/live/ws")
    async def live_socket(socket: WebSocket):
        """Validate the browser origin, accept a live WebSocket and push virtual
        acquisition snapshots about every 180 ms. A client disconnect ends this stream
        without cancelling the autonomous worker.
        """
        origin = socket.headers.get("origin")
        allowed = {f"http://{socket.headers.get('host')}", "http://127.0.0.1:5173", "http://localhost:5173"}
        if trusted_origin:
            allowed.add(trusted_origin)
        if origin and origin not in allowed:
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            while True:
                await socket.send_json(manager.snapshot())
                await asyncio.sleep(0.18)
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass

    @application.post("/api/runs", status_code=201)
    def start_run(config: ScanConfig):
        """Accept a Pydantic-validated ScanConfig, start the virtual acquisition worker and
        immediately return its new run ID with HTTP 201. Physical scanning is not
        selected by this route.
        """
        return {"id": manager.start(config)}

    @application.get("/api/runs")
    def runs():
        """Return the newest saved-run summaries and stored-point counts for the run
        library.
        """
        return store.list_runs()

    @application.get("/api/runs/{run_id}")
    def run(run_id: str):
        """Return one saved configuration, map and event history by run ID; raw curves are
        obtained separately.
        """
        return store.get_run(run_id)

    @application.get("/api/runs/{run_id}/curves/{idx}")
    def curve(run_id: str, idx: int):
        """Return a saved pixel result, raw trace, quality label and annotation for
        inspection.
        """
        return store.get_curve(run_id, idx)

    @application.patch("/api/runs/{run_id}/curves/{idx}")
    def label_curve(run_id: str, idx: int, label: CurveLabel):
        """Persist a validated quality label and note on an existing saved curve, then
        acknowledge success.
        """
        store.label_curve(run_id, idx, label.label, label.note)
        return {"saved": True}

    @application.get("/api/runs/{run_id}/export")
    def export_run(run_id: str, format: str = "hdf5"):
        """Validate the requested HDF5 or CSV ZIP format, build the export from SQLite, and
        return downloadable bytes with the proper filename and media type.
        """
        if format not in {"hdf5", "csv"}:
            raise HTTPException(422, "Export format must be hdf5 or csv.")
        content, media, filename = store.export(run_id, format)
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @application.post("/api/control/{action}")
    def control(action: str):
        """Dispatch a virtual pause/resume/stop/reset/retract request to the acquisition
        manager and return its resulting or pending state.
        """
        manager.control(action)
        return {"state": manager.state}

    @application.post("/api/simulator/jog")
    def jog(command: JogCommand):
        """Apply an idle-only virtual relative XYZ jog and return updated live state. This
        simulator route never calls PyLabLib.
        """
        manager.jog(command.axis, command.delta)
        return manager.snapshot()

    @application.get("/api/preview")
    def preview(surface: str = "grating", width_um: float = 2, height_um: float = 2,
                origin_x_um: float = 0, origin_y_um: float = 0):
        """Generate a labeled 32 by 32 analytical ground-truth surface preview for the
        chosen dimensions and origin. Validate supported surface/size values without
        creating a run, moving an instrument or recording acquired data.
        """
        if surface not in {"grating", "particles", "terrace", "plane"} or not (0.1 <= width_um <= 20 and 0.1 <= height_um <= 20):
            raise HTTPException(422, "Invalid preview surface or dimensions.")
        points = []
        for row in range(32):
            for col in range(32):
                x, y = origin_x_um + col * width_um / 31, origin_y_um + row * height_um / 31
                sample = surface_at(surface, x, y)
                points.append({"idx": row * 32 + col, "row": row, "col": col, "x_um": x, "y_um": y,
                               "height_nm": sample.height_nm, "truth_height_nm": sample.height_nm,
                               "truth_temperature_c": sample.temperature_c, "valid": True})
        return {"points": points, "nx": 32, "ny": 32, "source": "simulation_truth_preview"}

    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        application.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    else:
        @application.get("/")
        def missing_frontend():
            """Return a build instruction when frontend/dist is absent. API routes remain
            usable for development and testing.
            """
            return {"message": "Build the React interface in frontend/ first. The API is ready at /docs."}
    return application
