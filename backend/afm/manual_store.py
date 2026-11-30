"""Independent durable storage for manually positioned simulation sessions."""
from contextlib import contextmanager
import csv
import io
import json
from pathlib import Path
import sqlite3
from uuid import uuid4
from .storage import utc_now


class ManualStore:
    def __init__(self, directory):
        """Create a separate manual SQLite database without opening the automated run store."""
        self.path=Path(directory)/"manual.sqlite3"
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, created TEXT, settings TEXT, status TEXT);
            CREATE TABLE IF NOT EXISTS samples(session TEXT, seq INTEGER, payload TEXT, PRIMARY KEY(session,seq));
            CREATE TABLE IF NOT EXISTS points(session TEXT, idx INTEGER, start_seq INTEGER, end_seq INTEGER, result TEXT, PRIMARY KEY(session,idx));""")

    @contextmanager
    def connection(self):
        """Open, commit/roll back and close a short independent SQLite transaction."""
        db=sqlite3.connect(self.path,timeout=10)
        try:
            with db:yield db
        finally:db.close()

    def create(self, settings):
        """Persist a new session and return its unique ID without altering older recordings."""
        session=uuid4().hex[:12]
        with self.connection() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)",(session,utc_now(),json.dumps(settings),"ready"))
        return session

    def status(self, session, status):
        """Persist the current manual session status at a control boundary."""
        with self.connection() as db:
            db.execute("UPDATE sessions SET status=? WHERE id=?",(status,session))

    def append(self, session, samples):
        """Commit a batch of original timestamped samples; never resample stored data."""
        if not samples:return
        with self.connection() as db:
            db.executemany("INSERT INTO samples VALUES(?,?,?)",[(session,r['seq'],json.dumps(r,allow_nan=False)) for r in samples])

    def trace(self, session, start=0, end=2147483647):
        """Load an inclusive original sample interval for point inspection or export."""
        with self.connection() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT payload FROM samples WHERE session=? AND seq BETWEEN ? AND ? ORDER BY seq",(session,start,end))]

    def save_point(self, session, result, start, end):
        """Store one manual point and its immutable sample boundaries in a transaction."""
        with self.connection() as db:
            db.execute("INSERT INTO points VALUES(?,?,?,?,?)",(session,result['idx'],start,end,json.dumps(result)))

    def point(self, session, idx):
        """Return one saved manual point and its original complete force-cycle samples."""
        with self.connection() as db:
            row=db.execute("SELECT start_seq,end_seq,result FROM points WHERE session=? AND idx=?",(session,idx)).fetchone()
        if row is None:raise KeyError('Manual point not found.')
        return {"result":json.loads(row[2]),"trace":self.trace(session,row[0],row[1])}

    def sessions(self):
        """List manual sessions with durable sample/point counts, newest first."""
        with self.connection() as db:
            rows=db.execute("SELECT s.id,s.created,s.settings,s.status,(SELECT COUNT(*) FROM samples t WHERE t.session=s.id),(SELECT COUNT(*) FROM points p WHERE p.session=s.id) FROM sessions s ORDER BY s.created DESC LIMIT 100").fetchall()
        return [dict(id=r[0],created=r[1],settings=json.loads(r[2]),status=r[3],samples=r[4],points=r[5]) for r in rows]

    def export_csv(self, session):
        """Export every raw sample, including all three stage positions and measured channels."""
        with self.connection() as db:
            exists=db.execute("SELECT settings FROM sessions WHERE id=?",(session,)).fetchone()
            points=db.execute("SELECT start_seq,end_seq,result FROM points WHERE session=? ORDER BY start_seq",(session,)).fetchall()
        if exists is None:raise KeyError('Manual session not found.')
        rows=self.trace(session)
        settings=json.loads(exists[0])
        pointer=0
        for row in rows:
            row.update(session_id=session,session_name=settings['name'],sample_surface=settings['surface'],thermal_mode=settings['thermal_mode'],max_force_nn=settings['max_force_nn'],point_idx=None,point_label=None,point_height_estimate_nm=None)
            while pointer<len(points) and row['seq']>points[pointer][1]:pointer+=1
            if pointer<len(points) and points[pointer][0]<=row['seq']<=points[pointer][1]:
                result=json.loads(points[pointer][2])
                row.update(point_idx=result['idx'],point_label=result['label'],point_height_estimate_nm=result['height_nm'])
        stream=io.StringIO(newline='')
        if rows:
            fields=list(dict.fromkeys(k for row in rows for k in row))
            writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader();writer.writerows(rows)
        return stream.getvalue().encode('utf-8-sig')
