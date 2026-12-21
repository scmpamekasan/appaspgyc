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
