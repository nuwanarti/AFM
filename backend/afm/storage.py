"""Transactional run persistence and portable scientific exports."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import csv
import io
import json
import sqlite3
import uuid
import zipfile


def utc_now():
    """Return an ISO-8601 timezone-aware UTC timestamp for durable events and run creation.
    The frontend independently formats display dates in Europe/Brussels.
    """
    return datetime.now(timezone.utc).isoformat()


class RunStore:
    def __init__(self, directory: Path):
        """Create the data directory and SQLite tables, enable write-ahead logging, and
        mark previously active database runs interrupted. Restart recovery retains saved
        points but does not resume an interrupted acquisition.
        """
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "experiments.sqlite3"
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, config TEXT NOT NULL,
                    status TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS points (
                    run_id TEXT NOT NULL, idx INTEGER NOT NULL, result TEXT NOT NULL,
                    trace TEXT NOT NULL, label TEXT NOT NULL DEFAULT 'unreviewed',
                    note TEXT NOT NULL DEFAULT '', PRIMARY KEY(run_id, idx));
                CREATE TABLE IF NOT EXISTS events (
                    run_id TEXT NOT NULL, time TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL);
            """)
            db.execute("UPDATE runs SET status='interrupted' WHERE status IN ('running','paused','approaching','pausing')")

    @contextmanager
    def connection(self):
        """Yield a per-operation SQLite connection with row dictionaries and a 20 second
        lock timeout. Commit a successful transaction, roll it back on an exception, and
        always close the connection. Separate connections allow worker and API reads to
        coexist.
        """
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, config: dict):
        """Insert an approaching run with a generated 12-character ID, UTC creation time
        and JSON configuration. Return the ID used by the worker, browser and export
        routes.
        """
        run_id = uuid.uuid4().hex[:12]
        with self.connection() as db:
            db.execute("INSERT INTO runs(id,created_at,config,status) VALUES(?,?,?,?)",
                       (run_id, utc_now(), json.dumps(config), "approaching"))
        return run_id

    def finish(self, run_id, status, summary):
        """Update a run status and JSON summary transactionally. Despite the name, this
        also persists running and paused checkpoints, not only final outcomes.
        """
        with self.connection() as db:
            db.execute("UPDATE runs SET status=?,summary=? WHERE id=?", (status, json.dumps(summary), run_id))

    def save_point(self, run_id, idx, result, trace):
        """Write one map result and its complete raw trace atomically at (run_id, idx).
        Reject nonfinite JSON numbers. INSERT OR REPLACE makes that address
        authoritative; replacing a row also restores its default label/note, so normal
        acquisition writes each point before annotation.
        """
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO points(run_id,idx,result,trace) VALUES(?,?,?,?)",
                       (run_id, idx, json.dumps(result, allow_nan=False), json.dumps(trace, allow_nan=False)))

    def event(self, run_id, level, message):
        """Insert a durable UTC event for a run with severity and message. Called alongside
        the manager in-memory log so saved runs and exports retain acquisition history.
        """
        with self.connection() as db:
            db.execute("INSERT INTO events VALUES(?,?,?,?)", (run_id, utc_now(), level, message))

    def list_runs(self):
        """Return up to 100 newest runs with parsed configuration/summary JSON and the
        count of stored point rows, including incomplete points. This lightweight query
        populates the run library without loading raw traces.
        """
        with self.connection() as db:
            rows = db.execute("SELECT r.*, (SELECT count(*) FROM points p WHERE p.run_id=r.id) as recorded_points FROM runs r ORDER BY created_at DESC LIMIT 100").fetchall()
        return [{**dict(r), "config": json.loads(r["config"]), "summary": json.loads(r["summary"])} for r in rows]

    def get_run(self, run_id):
        """Load a run, its ordered map results with labels/notes, and chronological events.
        Parse stored JSON and raise KeyError when the run ID is absent. Raw traces are
        fetched separately to avoid loading every curve for map inspection.
        """
        with self.connection() as db:
            run = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if not run:
                raise KeyError(run_id)
            points = db.execute("SELECT idx,result,label,note FROM points WHERE run_id=? ORDER BY idx", (run_id,)).fetchall()
            events = db.execute("SELECT time,level,message FROM events WHERE run_id=? ORDER BY rowid", (run_id,)).fetchall()
        return {**dict(run), "config": json.loads(run["config"]), "summary": json.loads(run["summary"]),
                "points": [{**json.loads(p["result"]), "idx": p["idx"], "label": p["label"], "note": p["note"]} for p in points],
                "events": [dict(e) for e in events]}

    def get_curve(self, run_id, idx):
        """Load the raw trace, result, quality label and note for one saved pixel. Raise
        KeyError if that run/pixel pair does not exist; the API converts this into a 404
        response.
        """
        with self.connection() as db:
            row = db.execute("SELECT * FROM points WHERE run_id=? AND idx=?", (run_id, idx)).fetchone()
        if row is None:
            raise KeyError(f"{run_id}/{idx}")
        return {"idx": idx, "result": json.loads(row["result"]), "trace": json.loads(row["trace"]),
                "label": row["label"], "note": row["note"]}

    def label_curve(self, run_id, idx, label, note):
        """Verify that a saved pixel exists, then update its quality label and annotation
        transactionally. Preserve the acquired result and raw trace.
        """
        self.get_curve(run_id, idx)
        with self.connection() as db:
            db.execute("UPDATE points SET label=?,note=? WHERE run_id=? AND idx=?", (label, note, run_id, idx))

    def export(self, run_id, file_format):
        """Build an in-memory scientific export from saved run data. HDF5 separates
        measured signals from simulation_truth per curve; CSV ZIP contains metadata, a
        map and individual trace files. Include synthetic calibration, status and
        annotations, then return bytes, media type and filename. The API restricts
        file_format to hdf5 or csv.
        """
        run = self.get_run(run_id)
        with self.connection() as db:
            curves = [dict(p) for p in db.execute("SELECT idx,trace,label,note FROM points WHERE run_id=? ORDER BY idx", (run_id,))]
        backend = run["config"].get("backend", "simulation")
        metadata = {**run, "software_version": "0.2.0", "backend": backend,
                    "time_basis": "trace time_s is elapsed simulated time; event timestamps are UTC wall time",
                    "calibration": {"kind": "synthetic", "deflection_sensitivity_nm_v": 50,
                                    "thermal_sensitivity_v_k": 0.01, "ambient_c": 23,
                                    "sample_temperature_inferred": False},
                    "model": "Hertz + phenomenological adhesion; lumped thermal RC; diffusive spreading approximation"}
        if backend == "hardware":
            metadata["calibration"] = run["summary"].get("calibration", {"kind": "unavailable"})
            metadata["time_basis"] = "trace time_s is actual elapsed acquisition wall time; events are UTC"
            metadata["model"] = "Physical PyLabLib readbacks; no simulated sample or thermal sensor; bounded quasi-static software force control"
        metadata["acquisition_method"] = run["config"]["mode"]
        buffer = io.BytesIO()
        if file_format == "hdf5":
            import h5py
            import numpy as np
            with h5py.File(buffer, "w") as h5:
                h5.attrs["metadata_json"] = json.dumps(metadata)
                point_group = h5.create_group("points")
                point_group.attrs["summary_json"] = json.dumps(run["points"])
                group = h5.create_group("curves")
                for curve in curves:
                    trace = json.loads(curve["trace"])
                    cell = group.create_group(str(curve["idx"]))
                    cell.attrs["label"] = curve["label"]
                    cell.attrs["note"] = curve["note"]
                    measured = cell.create_group("measured")
                    truth = cell.create_group("simulation_truth") if backend == "simulation" else None
                    if trace:
                        for key in dict.fromkeys(k for row in trace for k in row):
                            values = [p.get(key) for p in trace]
                            target = truth if key.startswith("truth_") else measured
                            if any(isinstance(v, str) for v in values):
                                target.create_dataset(key, data=[v if v is not None else "" for v in values], dtype=h5py.string_dtype())
                            else:
                                data = np.array([np.nan if v is None else v for v in values])
                                target.create_dataset(key, data=data, compression="gzip")
            return buffer.getvalue(), "application/x-hdf5", f"sthjump-{run_id}.h5"
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("metadata.json", json.dumps(metadata, indent=2))
            if run["points"]:
                stream = io.StringIO(newline="")
                fields = list(dict.fromkeys(k for p in run["points"] for k in p))
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(run["points"])
                archive.writestr("map.csv", stream.getvalue())
            for curve in curves:
                trace = json.loads(curve["trace"])
                if trace:
                    stream = io.StringIO(newline="")
                    writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for row in trace for k in row)))
                    writer.writeheader()
                    writer.writerows(trace)
                    archive.writestr(f"curves/{curve['idx']:05d}.csv", stream.getvalue())
        return buffer.getvalue(), "application/zip", f"sthjump-{run_id}.zip"
