"""Standalone manual-control service; no automated manager or hardware gateway is created."""
from contextlib import asynccontextmanager
from pathlib import Path
import os
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import FileResponse,JSONResponse,Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .manual import ManualController,ManualSettings,ManualMove,ManualPoint,plot_samples
from .manual_store import ManualStore
from .instruments import InstrumentFault
from .web_access import external_origin as validate_external_origin

ROOT=Path(__file__).resolve().parents[2]


def create_app(data_dir=None,*,external_origin=None):
    """Build an independent simulation-only GUI, optionally admitting one private HTTPS origin."""
    trusted_origin,trusted_hostname=validate_external_origin(external_origin or os.environ.get('AFM_MANUAL_EXTERNAL_ORIGIN'))
    controller=ManualController(ManualStore(data_dir or os.environ.get('AFM_MANUAL_DATA_DIR',ROOT/'data'/'manual')))

    @asynccontextmanager
    async def lifespan(application):
        """Run and cleanly close only the manual sampler, leaving the automated service alone."""
        controller.start_worker()
        try:yield
        finally:controller.close()

    app=FastAPI(title='AFM Manual Control',version='0.1.0',lifespan=lifespan)
    app.state.manual=controller
    hosts=['127.0.0.1','localhost','testserver']
    if trusted_hostname:hosts.append(trusted_hostname)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=hosts)

    @app.middleware('http')
    async def local_origin(request:Request,call_next):
        """Accept local or explicitly configured private HTTPS writes and disable stale caching."""
        origin=request.headers.get('origin')
        allowed={f"http://{request.headers.get('host')}",'http://127.0.0.1:5173','http://localhost:5173'}
        if trusted_origin:allowed.add(trusted_origin)
        if request.method not in {'GET','HEAD','OPTIONS'} and origin and origin not in allowed:
            return JSONResponse({'detail':'Requests must originate from the local manual application.'},status_code=403)
        response=await call_next(request)
        if request.url.path.startswith('/api/'):response.headers['Cache-Control']='no-store'
        return response

    @app.exception_handler(ValueError)
    @app.exception_handler(InstrumentFault)
    async def conflict(request,error):
        """Explain invalid manual states or motion guards without applying a rejected command."""
        return JSONResponse({'detail':str(error)},status_code=409)

    @app.exception_handler(KeyError)
    async def missing(request,error):
        """Report missing manual recordings without exposing filesystem details."""
        return JSONResponse({'detail':'Manual session or point not found.'},status_code=404)

    @app.get('/api/manual/health')
    def health():
        """Confirm this is the independent simulation service; physical hardware is unavailable."""
        return {'status':'ok','backend':'simulation','hardware_enabled':False}

    @app.get('/api/manual/state')
    def state():
        """Read a manual snapshot without advancing motion or simulation time."""
        return controller.snapshot()

    @app.post('/api/manual/session')
    def new_session(settings:ManualSettings):
        """Create a fresh manual practice session while preserving earlier recordings."""
        return controller.new_session(settings)

    @app.post('/api/manual/recording/{action}')
    def recording(action:str):
        """Explicitly start/resume or pause the independent sensor recording."""
        if action not in {'start','pause'}:raise HTTPException(422,'Choose start or pause.')
        return controller.recording(action=='start')

    @app.post('/api/manual/move')
    def move(command:ManualMove):
        """Queue one selected-stage relative move in explicit nanometres."""
        return controller.move(command)

    @app.post('/api/manual/stop')
    def stop():
        """Cancel pending motion while preserving current coordinates and sensor recording."""
        return controller.stop_motion()

    @app.post('/api/manual/point/begin')
    def begin():
        """Begin a point capture without triggering an automated approach or retraction."""
        return controller.begin_point()

    @app.post('/api/manual/point/save')
    def save(point:ManualPoint):
        """Validate and save the operator's completed manual contact/retraction cycle."""
        return controller.finish_point(point.label)

    @app.post('/api/manual/point/cancel')
    def cancel():
        """End point grouping while retaining its original raw session samples."""
        return controller.cancel_point()

    @app.get('/api/manual/sessions')
    def sessions():
        """List durable manual sessions, independently of the automated run library."""
        with controller.lock:controller.flush();return controller.store.sessions()

    @app.get('/api/manual/sessions/{session}/points/{idx}')
    def point(session:str,idx:int):
        """Load a saved point with display-only reduction; exports retain every raw sample."""
        with controller.lock:
            controller.flush();data=controller.store.point(session,idx)
        data['raw_samples']=len(data['trace']);data['trace']=plot_samples(data['trace'])
        return data

    @app.get('/api/manual/sessions/{session}/export.csv')
    def export(session:str):
        """Download every original measured/synthetic channel and three-stage position as CSV."""
        content=controller.export(session)
        return Response(content,media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="manual-{session}.csv"'})

    @app.get('/')
    @app.get('/manual')
    def interface():
        """Serve the separate manual React entry point without changing the automated interface."""
        page=ROOT/'frontend'/'dist'/'manual.html'
        if not page.exists():raise HTTPException(503,'Build frontend/manual.html first.')
        return FileResponse(page)

    assets=ROOT/'frontend'/'dist'/'assets'
    if assets.exists():app.mount('/assets',StaticFiles(directory=assets),name='manual-assets')
    return app
