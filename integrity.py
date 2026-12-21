# ===== dari ayu_integrity_phase1.py =====
"""Ayu Agency Phase 1 primitives. Not wired to the live application.
SQLite durable outbox and crash-recoverable paired file replacement.
"""
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), default=str)


class DurableOutbox:
    def __init__(self, path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL DEFAULT "pending")')

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def enqueue(self, kind, payload, event_id=None):
        if not isinstance(payload, dict):
            raise TypeError('payload must be a dict')
        event_id = event_id or str(uuid.uuid4())
        with self._db() as db:
            db.execute('INSERT OR IGNORE INTO outbox(id,kind,payload) VALUES (?,?,?)', (event_id, kind, canonical(payload)))
        return event_id

    def pending(self):
        with self._db() as db:
            return [(row[0], row[1], json.loads(row[2])) for row in db.execute('SELECT id,kind,payload FROM outbox WHERE state="pending" ORDER BY rowid')]

    def acknowledge(self, event_id):
        with self._db() as db:
            db.execute('UPDATE outbox SET state="sent" WHERE id=?', (event_id,))

    def replay(self, apply):
        """Apply must be idempotent on event ID in the destination; acknowledge only on success."""
        count = 0
        for event_id, kind, payload in self.pending():
            apply(event_id, kind, payload)
            self.acknowledge(event_id)
            count += 1
        return count


def _atomic_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=str(path.parent), prefix='.ayu-stage-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        dir_fd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class PairedScheduleStore:
    """Crash recovery by roll-forward; call recover() before reading either file.
    Only one writer per application instance. External writers require a shared lock.
    """
    def __init__(self, journal):
        self.journal = Path(journal)
        self._lock = threading.RLock()

    def recover(self):
        with self._lock:
            if not self.journal.exists():
                return False
            record = json.loads(self.journal.read_text(encoding='utf-8'))
            for item in record['files']:
                data = bytes.fromhex(item['hex'])
                if hashlib.sha256(data).hexdigest() != item['sha256']:
                    raise ValueError('Journal checksum mismatch')
                _atomic_bytes(item['path'], data)
            self.journal.unlink()
            return True

    def replace(self, file_bytes):
        if len(file_bytes) != 2 or any(not isinstance(data, bytes) for data in file_bytes.values()):
            raise ValueError('Exactly two paths with byte contents required')
        with self._lock:
            self.recover()
            files = [{'path': str(Path(path).resolve()), 'hex': data.hex(), 'sha256': hashlib.sha256(data).hexdigest()} for path, data in file_bytes.items()]
            _atomic_bytes(self.journal, canonical({'files': files}).encode('utf-8'))
            self.recover()

# ===== dari ayu_transaction_integrity.py =====
"""Durable local transaction journal for Ayu Agency. No network access here.
SQLite is a write-ahead source for new SPG/Supervisi inserts. Keep it on persistent storage.
"""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path


class TransactionJournal:
    def __init__(self, filename='ayu_transaction_journal.sqlite3'):
        self.filename = str(filename)
        Path(self.filename).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('''CREATE TABLE IF NOT EXISTS transactions (
                id TEXT PRIMARY KEY, entry_type TEXT NOT NULL,
                payload TEXT NOT NULL, local_done INTEGER NOT NULL DEFAULT 0,
                remote_done INTEGER NOT NULL DEFAULT 0)''')

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.filename, timeout=30)
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def stage(self, entry_type, data):
        if entry_type not in {'spg_sale', 'supervisor_report'} or not isinstance(data, dict):
            raise ValueError('Invalid transaction')
        record = dict(data)
        record_id = str(record.get('Transaction_ID') or uuid.uuid4())
        record['Transaction_ID'] = record_id
        with self._db() as db:
            db.execute('INSERT OR IGNORE INTO transactions(id,entry_type,payload) VALUES (?,?,?)',
                       (record_id, entry_type, json.dumps(record, ensure_ascii=False, default=str)))
            row = db.execute('SELECT payload FROM transactions WHERE id=?', (record_id,)).fetchone()
            if json.loads(row[0]) != record:
                raise ValueError('Transaction ID already used for different data')
        return record

    def pending_local(self):
        with self._db() as db:
            return [(r[0], r[1], json.loads(r[2])) for r in db.execute(
                'SELECT id,entry_type,payload FROM transactions WHERE local_done=0 ORDER BY rowid')]

    def pending_remote(self):
        with self._db() as db:
            return [(r[0], r[1], json.loads(r[2])) for r in db.execute(
                'SELECT id,entry_type,payload FROM transactions WHERE remote_done=0 ORDER BY rowid')]

    def mark_local(self, record_id):
        with self._db() as db:
            db.execute('UPDATE transactions SET local_done=1 WHERE id=?', (record_id,))

    def mark_remote(self, record_id):
        with self._db() as db:
            db.execute('UPDATE transactions SET remote_done=1 WHERE id=?', (record_id,))

    def reset_local(self):
        """Call after a snapshot restore to reconcile journaled transactions."""
        with self._db() as db:
            db.execute('UPDATE transactions SET local_done=0')

    def reset_pending_local(self):
        """Reconcile only unsent records after a snapshot restore; avoid reviving deleted synced rows."""
        with self._db() as db:
            db.execute('UPDATE transactions SET local_done=0 WHERE remote_done=0')

# ===== dari restore_crash_recovery.py =====
"""Crash-safe multi-file replacement for local application backups.
Journal and old copies persist until the next successful transaction.
"""
import base64
import json
import os
import tempfile
import uuid
from pathlib import Path
import fcntl

JOURNAL = Path(os.environ.get('SPG_RESTORE_JOURNAL', 'restore_transaction_journal.json')).resolve()


def _atomic(path, content):
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.restore-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        directory = os.open(str(path.parent), os.O_RDONLY)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def _unlink(path):
    path = Path(path).resolve()
    try:
        path.unlink()
    except FileNotFoundError:
        return
    directory = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _read():
    if not JOURNAL.exists(): return None
    return json.loads(JOURNAL.read_text(encoding='utf-8'))


def _recover_locked():
    state = _read()
    if not state or state.get('status') in ('committed', 'rolled_back'): return {'recovered': 0}
    if state.get('status') != 'prepared':
        raise RuntimeError('Jurnal restore tidak dikenali; intervensi manual diperlukan')
    for filename, encoded in state['old'].items():
        path = Path(filename)
        if encoded is None:
            _unlink(path)
        else:
            _atomic(path, base64.b64decode(encoded, validate=True))
    state['status'] = 'rolled_back'
    _atomic(JOURNAL, json.dumps(state).encode())
    return {'recovered': len(state['old'])}


def _locked(callback):
    lock = JOURNAL.with_suffix(JOURNAL.suffix + '.lock')
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, 'a+b') as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try: return callback()
        finally: fcntl.flock(fd, fcntl.LOCK_UN)


def recover_pending_restores(*args, **kwargs):
    return _locked(_recover_locked)


def restore_files_durable(file_contents):
    if not isinstance(file_contents, dict) or not file_contents:
        raise ValueError('Restore membutuhkan file yang valid')
    def transaction():
        _recover_locked()
        old = {}
        for name, content in file_contents.items():
            path = Path(name).resolve()
            if content is not None and not isinstance(content, bytes):
                raise TypeError('Isi file restore harus bytes atau None untuk menghapus file')
            old[str(path)] = base64.b64encode(path.read_bytes()).decode() if path.exists() else None
        state = {'id': str(uuid.uuid4()), 'status': 'prepared', 'old': old}
        _atomic(JOURNAL, json.dumps(state).encode())
        try:
            for name, content in file_contents.items():
                if content is None:
                    _unlink(name)
                else:
                    _atomic(name, content)
            state['status'] = 'committed'
            _atomic(JOURNAL, json.dumps(state).encode())
        except BaseException:
            _recover_locked()
            raise
    return _locked(transaction)
