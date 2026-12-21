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
