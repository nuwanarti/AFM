"""Local CLI and durable JSON mailbox for discovery, bounded moves and force volume.

No shell, network listener, raw APT writes or automatic profile generation exists.
The operator supplies physical mapping/calibration; the existing acquisition worker
owns all scan traffic. Repeated request IDs never repeat a hardware command.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Annotated, Literal
import hashlib
import json
import os
import platform
import sqlite3
import sys
import time
import uuid

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from .commissioning import probe
from .hardware_config import HardwareProfile
from .models import ScanConfig
from .thorlabs import ThorlabsCommunication


class RequestBase(BaseModel):
    """Reject unknown request fields and restrict IDs to safe mailbox filenames."""
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    id: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')


class EnvironmentRequest(RequestBase):
    operation: Literal['environment']


class ProbeRequest(RequestBase):
    operation: Literal['probe']
    serials: list[Annotated[str, Field(pattern=r'^[0-9]{8}$')]] | None = Field(default=None, max_length=32)
    timeout_s: float = Field(default=2, ge=0.2, le=10)


class ReadRequest(RequestBase):
    operation: Literal['read']
    samples: int = Field(default=1, ge=1, le=200)
    interval_s: float = Field(default=0.05, ge=0, le=5)


class MoveRequest(ReadRequest):
    operation: Literal['move_relative']
    axis: str
    distance_steps: int = Field(strict=True)
    expected_before_native: int = Field(strict=True)
    clearance_verified: Literal[True]


class VoltageRequest(ReadRequest):
    operation: Literal['set_voltage']
    axis: str
    voltage_v: float = Field(ge=0, le=150)
    expected_before_native: float
    clearance_verified: Literal[True]


class ScanRequest(RequestBase):
    operation: Literal['scan']
    config: ScanConfig
    timeout_s: float = Field(default=300, ge=1, le=86400)


REQUEST = TypeAdapter(Annotated[EnvironmentRequest | ProbeRequest | ReadRequest | MoveRequest | VoltageRequest | ScanRequest,
                                 Field(discriminator='operation')])


def utc_now():
    """Timestamp local command attempts and replies with an unambiguous UTC clock."""
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    """Flush a complete UTF-8 reply before atomically replacing its public filename."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def environment():
    """Report Python/package versions without importing PyLabLib or enumerating USB."""
    versions = {}
    for package in ('pylablib', 'pyft232', 'pydantic', 'numpy', 'h5py'):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return {'ok':True, 'python':sys.version, 'executable':sys.executable,
            'platform':platform.platform(), 'packages':versions, 'usb_accessed':False}


@contextmanager
def session_lock(directory):
    """Allow one CLI process per mailbox, releasing the OS file lock after a crash."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / 'session.lock').open('a+b') as handle:
        handle.seek(0)
        handle.write(b'0')
        handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class CommandRunner:
    """Validate file commands and persist an attempt before dispatching any device I/O."""
    def __init__(self, directory, *, enable_hardware=False, allow_motion=False, profile=None,
                 gateway_factory=ThorlabsCommunication, probe_function=probe):
        """Store explicit CLI permissions and injectable transports; open no devices."""
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.enable_hardware, self.allow_motion = enable_hardware, allow_motion
        self.profile, self.gateway_factory, self.probe_function = profile, gateway_factory, probe_function
        self.journal = self.directory / 'requests.sqlite3'
        with sqlite3.connect(self.journal) as db:
            db.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, digest TEXT NOT NULL, reply TEXT)')

    def execute_once(self, payload):
        """Return a cached identical reply; refuse changed or interrupted IDs without replay.

        A crash after the durable attempt but before the reply leaves an ambiguous
        request that must be inspected by the operator. Even a failed command is
        never automatically repeated. This is at-most-once attempt semantics.
        """
        request = REQUEST.validate_python(payload)
        digest = hashlib.sha256(json.dumps(request.model_dump(), sort_keys=True).encode()).hexdigest()
        with sqlite3.connect(self.journal) as db:
            db.execute('BEGIN IMMEDIATE')
            previous = db.execute('SELECT digest,reply FROM requests WHERE id=?', (request.id,)).fetchone()
            if previous:
                if previous[0] != digest:
                    raise ValueError('Request ID already belongs to different content; no command sent.')
                if previous[1] is None:
                    raise ValueError('Previous attempt was interrupted; outcome unknown. Inspect hardware before a new request.')
                return json.loads(previous[1])
            db.execute('INSERT INTO requests VALUES(?,?,NULL)', (request.id, digest))
        reply = {'id':request.id, 'operation':request.operation, 'started_at':utc_now(), 'ok':False}
        try:
            data = self.dispatch(request)
            reply.update(ok=data.get('ok', True), result=data)
        except (Exception, KeyboardInterrupt) as error:
            reply['error'] = f'{type(error).__name__}: {error}'
        reply['finished_at'] = utc_now()
        with sqlite3.connect(self.journal) as db:
            db.execute('UPDATE requests SET reply=? WHERE id=?', (json.dumps(reply, allow_nan=False), request.id))
        return reply

    def dispatch(self, request):
        """Route validated operations; reject missing permissions before opening a transport."""
        if request.operation == 'environment':
            return environment()
        hardware_scan = request.operation == 'scan' and request.config.backend == 'hardware'
        physical = request.operation != 'scan' or hardware_scan
        motion = request.operation in {'move_relative', 'set_voltage'} or hardware_scan
        if physical and not self.enable_hardware:
            raise ValueError('Physical commands require --enable-hardware.')
        if motion and not self.allow_motion:
            raise ValueError('Movement requires --allow-motion and a verified local hardware profile.')
        if physical and (self.directory / 'STOP').exists():
            raise ValueError('STOP file exists. Inspect the instrument and remove STOP explicitly before continuing.')
        if request.operation == 'probe':
            return self.probe_function(request.serials, timeout_s=request.timeout_s)
        if physical and self.profile is None:
            raise ValueError('A validated --profile is required; discovery never invents motor mappings.')
        if request.operation == 'scan' and not hardware_scan:
            return self.run_scan(request)
        gateway = self.gateway_factory(self.profile, enabled=True)
        try:
            before = gateway.connect()
            if request.operation == 'scan':
                return self.run_scan(request, gateway)
            started = time.monotonic()
            if motion:
                axis = next((item for item in before['axes'] if item['id'] == request.axis), None)
                tolerance = 0 if request.operation == 'move_relative' else 150 / 32767 * 2
                if axis is None or abs(axis['value'] - request.expected_before_native) > tolerance:
                    raise ValueError('Axis readback differs from expected_before_native; no movement sent.')
                if (self.directory / 'STOP').exists():
                    raise ValueError('STOP file exists; no movement sent.')
                if request.operation == 'move_relative':
                    gateway.move_relative(request.axis, request.distance_steps)
                else:
                    gateway.set_voltage(request.axis, request.voltage_v)
            samples = [{'elapsed_s':0, 'phase':'before', 'reading':before}]
            for _ in range(request.samples):
                if (self.directory / 'STOP').exists():
                    raise ValueError('STOP requested while recording. No further movement commands will be sent.')
                time.sleep(request.interval_s)
                reading = gateway.read()
                samples.append({'elapsed_s':time.monotonic()-started, 'phase':'after' if motion else 'read', 'reading':reading})
            return {'source':'pylablib_hardware', 'samples':samples, 'physical_displacement_verified':False}
        finally:
            closed = gateway.disconnect(stop_motors=motion)
            if closed.get('close_errors'):
                raise RuntimeError('Controller handle cleanup failed: ' + '; '.join(closed['close_errors']))

    def run_scan(self, request, gateway=None):
        """Run the existing acquisition worker and save curves/CSV locally; poll STOP.

        STOP, deadline or Ctrl+C requests cooperative cancellation and the worker's
        bounded fine-Z retraction. Wait for cleanup before closing its USB handles.
        This Python loop is not a real-time or independent hardware interlock.
        """
        from .engine import ExperimentManager
        from .hardware_microscope import HardwareMicroscope
        from .storage import RunStore
        if (self.directory / 'STOP').exists():
            raise ValueError('Remove the existing STOP file after inspecting the previous run.')
        store = RunStore(self.directory / 'runs')
        factory = (lambda config: HardwareMicroscope(gateway, config)) if gateway else None
        manager = ExperimentManager(store, hardware_factory=factory)
        run_id = manager.start(request.config)
        deadline = time.monotonic() + request.timeout_s
        cancelled = False
        try:
            while manager.worker.is_alive():
                if time.monotonic() >= deadline or (self.directory / 'STOP').exists():
                    manager.cancel.set()
                    manager.resume_event.set()
                    cancelled = True
                manager.worker.join(0.1)
        except KeyboardInterrupt:
            cancelled = True
            manager.cancel.set()
            manager.resume_event.set()
            while manager.worker.is_alive():
                manager.worker.join(0.1)
        record = store.get_run(run_id)
        content, _, filename = store.export(run_id, 'csv')
        export = self.directory / 'runs' / filename
        export.write_bytes(content)
        return {'ok':manager.state == 'completed', 'run_id':run_id, 'state':manager.state,
                'cancel_requested':cancelled, 'record':record, 'csv_zip':str(export.resolve()),
                'database':str(store.path.resolve())}


def process_file(runner, path, output=None):
    """Read a bounded UTF-8/BOM JSON request and atomically write its reply or validation error."""
    try:
        if path.stat().st_size > 1_000_000:
            raise ValueError('Request file exceeds 1 MB.')
        reply = runner.execute_once(json.loads(path.read_text(encoding='utf-8-sig')))
    except Exception as error:
        reply = {'ok':False, 'error':f'{type(error).__name__}: {error}', 'finished_at':utc_now()}
    if output is not None:
        write_json(output, reply)
    return reply


def main(argv=None):
    """Parse CLI flags, acquire the local lock, and run one command or a JSON mailbox."""
    parser = argparse.ArgumentParser(description='AFM commissioning and file command prototype')
    parser.add_argument('--workdir', type=Path, default=Path('.local/commissioning'))
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--enable-hardware', action='store_true')
    parser.add_argument('--allow-motion', action='store_true')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('environment')
    p = commands.add_parser('probe')
    p.add_argument('--serial', action='append')
    p.add_argument('--timeout-s', type=float, default=2)
    p.add_argument('--output', type=Path)
    p = commands.add_parser('request')
    p.add_argument('path', type=Path)
    p.add_argument('--output', type=Path)
    commands.add_parser('serve')
    args = parser.parse_args(argv)
    try:
        profile = HardwareProfile.model_validate_json(args.profile.read_text(encoding='utf-8-sig')) if args.profile else None
        with session_lock(args.workdir):
            runner = CommandRunner(args.workdir, enable_hardware=args.enable_hardware,
                                   allow_motion=args.allow_motion, profile=profile)
            if args.command == 'serve':
                inbox, outbox = args.workdir / 'inbox', args.workdir / 'outbox'
                inbox.mkdir(exist_ok=True)
                outbox.mkdir(exist_ok=True)
                print(f'Mailbox ready: {inbox.resolve()} -> {outbox.resolve()}', flush=True)
                try:
                    while True:
                        for path in sorted(inbox.glob('*.json')):
                            output = outbox / path.name
                            if not output.exists():
                                reply = process_file(runner, path, output)
                                print(json.dumps({'file':path.name, 'ok':reply['ok']}), flush=True)
                        time.sleep(0.25)
                except KeyboardInterrupt:
                    return 0
            if args.command == 'request':
                reply = process_file(runner, args.path, args.output)
            else:
                payload = {'id':uuid.uuid4().hex, 'operation':args.command}
                if args.command == 'probe':
                    payload.update(serials=args.serial, timeout_s=args.timeout_s)
                reply = runner.execute_once(payload)
                if getattr(args, 'output', None):
                    write_json(args.output, reply)
            print(json.dumps(reply, indent=2, allow_nan=False))
            return 0 if reply['ok'] else 1
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({'ok':False, 'error':f'{type(error).__name__}: {error}'}))
        return 1
