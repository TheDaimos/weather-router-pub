"""Transactional, lossless move of WeatherRouter data out of backup paths.

Runs once per setup in the executor, before any pool/ring is opened, so no
writer is active. Per legacy location:

1. manifest (relative path, size, SHA256) of the old tree, journal written+fsync
2. atomic ``os.rename`` into a staging dir below the data root (same
   filesystem on HAOS); on EXDEV a verified copy instead
3. staging verified file by file against the manifest, then renamed to its
   final name; only in copy mode is the old tree deleted, and only now
4. a tiny marker file replaces the old path (rollback/restore safety)

Interrupted runs resume from the journal. Nothing is ever moved back to a
backup-relevant path. Data that cannot be verified stays where it is and the
condition is reported; nothing is deleted on doubt.
"""
from __future__ import annotations

import errno
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import shutil
import time
import uuid

from .storage_paths import CACHE_PARTS, LEGACY_LOCATIONS, data_root, legacy_path

_LOGGER = logging.getLogger(__name__)
MARKER_SCHEMA = 'weather_router.storage_moved.v1'
MARKER_MAX = 4096
IDENTITY = 'identity.json'


class MigrationError(ValueError):
    """Safe machine-readable migration failure; never contains paths."""


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    with open(tmp, 'wb') as handle:
        handle.write(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)


def _read_json(path: Path, limit=8 * 1024 * 1024):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > limit:
        return None
    try:
        return json.loads(path.read_bytes())
    except ValueError:
        return None


def _digest(path: Path):
    hasher = sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def manifest(tree: Path):
    """Every regular file and directory; symlinks/specials refuse migration."""
    files, dirs = {}, []
    for current, dirnames, filenames in os.walk(tree, followlinks=False):
        base = Path(current)
        for name in dirnames:
            item = base / name
            if item.is_symlink():
                raise MigrationError('unsafe_legacy_symlink')
            dirs.append(item.relative_to(tree).as_posix())
        for name in filenames:
            item = base / name
            if item.is_symlink() or not item.is_file():
                raise MigrationError('unsafe_legacy_entry')
            files[item.relative_to(tree).as_posix()] = [item.stat().st_size, _digest(item)]
    return {'files': files, 'dirs': sorted(dirs)}


def verify(tree: Path, expected) -> bool:
    try:
        return manifest(tree) == expected
    except (OSError, MigrationError):
        return False


def _copy_verified(src: Path, dst: Path):
    for current, dirnames, filenames in os.walk(src, followlinks=False):
        rel = Path(current).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in filenames:
            target = dst / rel / name
            shutil.copyfile(Path(current) / name, target, follow_symlinks=False)
            with open(target, 'rb') as handle:
                os.fsync(handle.fileno())
        _fsync_dir(dst / rel)


def is_marker(path: Path):
    value = _read_json(path, MARKER_MAX) if path.is_file() and not path.is_symlink() else None
    return isinstance(value, dict) and value.get('schema') == MARKER_SCHEMA


def write_marker(config_dir, name, pool_id):
    """Replace an (absent) legacy location by a marker file.

    Old WeatherRouter versions cannot create their data directory over a file;
    they fail safely instead of writing weather data into the backup.
    """
    path = legacy_path(config_dir, name)
    if path.exists() and not is_marker(path):
        return False
    if not path.parent.is_dir():
        return False  # never create backup-relevant folders just for a marker
    _write_json(path, {'schema': MARKER_SCHEMA, 'name': name, 'pool_id': pool_id,
                       'moved_to': '/'.join(('', 'config', *CACHE_PARTS, LEGACY_LOCATIONS[name][1])),
                       'note': 'WeatherRouter data lives outside HA backups; do not delete while a rollback may be needed.'})
    return True


def _marker_pool_id(path):
    value = _read_json(path, MARKER_MAX) if is_marker(path) else None
    return value.get('pool_id') if isinstance(value, dict) and isinstance(value.get('pool_id'), str) else None


def _merge_files(src: Path, dst: Path):
    """Restored pre-migration tree beside migrated data: move only missing files,
    drop byte-identical duplicates, keep differing files for review."""
    moved = identical = kept = 0
    for current, _dirs, filenames in os.walk(src, followlinks=False):
        for name in filenames:
            item = Path(current) / name
            rel = item.relative_to(src)
            target = dst / rel
            if item.is_symlink():
                kept += 1
                continue
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.rename(item, target)
                moved += 1
            elif target.is_file() and _digest(target) == _digest(item):
                item.unlink()
                identical += 1
            else:
                kept += 1
    return moved, identical, kept


def _remove_empty_tree(tree: Path):
    for current, _dirs, _files in sorted(os.walk(tree), key=lambda row: len(row[0]), reverse=True):
        try:
            Path(current).rmdir()
        except OSError:
            pass


def migrate_one(config_dir, name, *, now=time.time):
    root = data_root(config_dir)
    src = legacy_path(config_dir, name)
    dst = root / LEGACY_LOCATIONS[name][1]
    staging = root / f'.migrating-{name}'
    journal_path = root / '.migration' / f'{name}.json'
    journal = _read_json(journal_path)

    if src.is_symlink():
        return {'status': 'error', 'reason': 'unsafe_legacy_symlink'}
    if src.is_file():
        if is_marker(src):
            return {'status': 'moved_previously'}
        return {'status': 'error', 'reason': 'unexpected_legacy_file'}

    # --- resume an interrupted migration -------------------------------
    if staging.exists():
        if not isinstance(journal, dict) or 'manifest' not in journal:
            return {'status': 'error', 'reason': 'orphan_staging'}
        if journal.get('mode') == 'copy' or src.exists():
            # Copy never finished verification: old tree is authoritative.
            shutil.rmtree(staging)
            _fsync_dir(root)
        else:
            if not verify(staging, journal['manifest']):
                return {'status': 'error', 'reason': 'migration_integrity_error'}
            if dst.exists():
                return {'status': 'error', 'reason': 'migration_target_occupied'}
            os.rename(staging, dst)
            _fsync_dir(root)
            return _finish(root, name, journal, journal_path, now)

    if dst.exists() and src.is_dir():
        if (isinstance(journal, dict) and journal.get('phase') == 'verified'
                and journal.get('mode') == 'copy' and verify(src, journal['manifest'])):
            shutil.rmtree(src)  # copy was verified at the target before
            _fsync_dir(src.parent)
            return _finish(root, name, journal, journal_path, now)
        # Old tree re-appeared (e.g. restore of a pre-migration backup). Pool
        # generations are self-describing (record.json + SHA256), so only
        # missing files move in; identical ones are dropped; differing ones are
        # kept for review below the excluded root. Nothing returns to backups.
        moved, identical, kept = _merge_files(src, dst)
        _remove_empty_tree(src)
        result = {'status': 'merged_legacy', 'moved_files': moved, 'identical_removed': identical}
        if src.exists():
            quarantine = root / 'restored-legacy' / f'{name}-{int(now())}'
            quarantine.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.rename(src, quarantine)
            result.update(status='merged_with_conflicts', conflicting_files=kept)
        _fsync_dir(root)
        return result

    if not src.exists():
        return {'status': 'no_legacy'}
    if not src.is_dir():
        return {'status': 'error', 'reason': 'unexpected_legacy_entry'}

    # --- regular migration -----------------------------------------------
    expected = manifest(src)
    journal = {'phase': 'planned', 'mode': None, 'manifest': expected, 'started_at': now()}
    _write_json(journal_path, journal)
    try:
        os.rename(src, staging)
        journal['mode'] = 'rename'
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        journal['mode'] = 'copy'
        need = sum(size for size, _ in expected['files'].values())
        if shutil.disk_usage(root).free < need + need // 10 + 16 * 1024 * 1024:
            journal_path.unlink(missing_ok=True)
            raise MigrationError('insufficient_space_for_migration')  # old data untouched
        _write_json(journal_path, journal)
        _copy_verified(src, staging)
    _fsync_dir(root)
    _fsync_dir(src.parent)
    journal['phase'] = 'staged'
    _write_json(journal_path, journal)
    if not verify(staging, expected):
        if journal['mode'] == 'copy':
            shutil.rmtree(staging)
            journal_path.unlink(missing_ok=True)
            raise MigrationError('migration_integrity_error')
        # Renamed data is kept below the excluded root; never moved back.
        raise MigrationError('migration_integrity_error')
    os.rename(staging, dst)
    _fsync_dir(root)
    journal['phase'] = 'verified'
    _write_json(journal_path, journal)
    if journal['mode'] == 'copy':
        shutil.rmtree(src)
        _fsync_dir(src.parent)
    return _finish(root, name, journal, journal_path, now)


def _finish(root, name, journal, journal_path, now):
    files = journal['manifest']['files']
    record = {'status': 'migrated', 'mode': journal.get('mode'), 'files': len(files),
              'bytes': sum(size for size, _ in files.values()),
              'manifest_sha256': sha256(json.dumps(journal['manifest'], sort_keys=True).encode()).hexdigest(),
              'completed_at': now()}
    _write_json(root / '.migration' / f'{name}.done.json', record)
    journal_path.unlink(missing_ok=True)
    _fsync_dir(journal_path.parent)
    return record


def prepare_location(config_dir, *, now=time.time):
    """Executor job: migrate, establish identity, place markers. Returns report."""
    config_dir = Path(config_dir)
    root = data_root(config_dir)
    for part in (root.parent, root):
        if part.is_symlink():
            raise MigrationError('unsafe_data_root')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)

    marker_ids = {_marker_pool_id(legacy_path(config_dir, name)) for name in LEGACY_LOCATIONS} - {None}
    identity = _read_json(root / IDENTITY, MARKER_MAX)
    items = {}
    for name in LEGACY_LOCATIONS:
        try:
            items[name] = migrate_one(config_dir, name, now=now)
        except MigrationError as exc:
            items[name] = {'status': 'error', 'reason': str(exc)}
        except OSError:
            _LOGGER.exception('WeatherRouter storage migration failed for %s', name)
            items[name] = {'status': 'error', 'reason': 'migration_io_error'}
        if items[name].get('status') == 'error':
            _LOGGER.error('WeatherRouter storage migration %s: %s', name, items[name]['reason'])

    migrated = any(row.get('status') == 'migrated' for row in items.values())
    if isinstance(identity, dict) and isinstance(identity.get('pool_id'), str):
        pool_id = identity['pool_id']
        origin = 'existing'
        if marker_ids and pool_id not in marker_ids:
            origin = 'existing_after_restore'  # backup markers from another pool
    else:
        pool_id = uuid.uuid4().hex
        origin = ('initialized_after_restore' if marker_ids and not migrated
                  else 'migrated' if migrated else 'initialized_new')
        _write_json(root / IDENTITY, {'pool_id': pool_id, 'created_at': now(), 'origin': origin})

    for name in LEGACY_LOCATIONS:
        if items[name].get('status') != 'error':
            try:
                write_marker(config_dir, name, pool_id)
            except OSError:
                _LOGGER.exception('WeatherRouter storage marker for %s not written', name)
    return {'pool_id': pool_id, 'origin': origin, 'items': items}


def legacy_residue(config_dir):
    """Bytes still in backup-relevant legacy locations (should be 0)."""
    total = 0
    for name in LEGACY_LOCATIONS:
        path = legacy_path(config_dir, name)
        if path.is_dir() and not path.is_symlink():
            for current, _dirs, files in os.walk(path, followlinks=False):
                total += sum((Path(current) / f).stat().st_size for f in files
                             if not (Path(current) / f).is_symlink())
    return total


def prepare_legacy_rollback(config_dir, *, now=time.time):
    """Operator-initiated, lossless reverse move for a DRA rollback to <=1.0.5.2.

    Never automatic. Requires the pool/ring to be closed by the caller. Each
    data directory is moved back by atomic rename onto its old path (which
    holds only a marker file) and verified against its manifest. The next start
    of >=1.0.5.3 migrates it again; 1.0.5.2 finds its data where it expects it.
    """
    config_dir = Path(config_dir)
    root = data_root(config_dir)
    report = {}
    for name in LEGACY_LOCATIONS:
        src = root / LEGACY_LOCATIONS[name][1]
        dst = legacy_path(config_dir, name)
        if not src.is_dir() or src.is_symlink():
            report[name] = {'status': 'nothing_to_return'}
            continue
        if dst.exists() and not is_marker(dst):
            report[name] = {'status': 'error', 'reason': 'legacy_path_occupied'}
            continue
        if not dst.parent.is_dir():
            if name == 'dwd_validity':
                dst.parent.mkdir(parents=True, exist_ok=True)
            else:
                report[name] = {'status': 'error', 'reason': 'legacy_parent_missing'}
                continue
        expected = manifest(src)
        if dst.exists():
            dst.unlink()
        try:
            os.rename(src, dst)
        except OSError as exc:
            write_marker(config_dir, name, (_read_json(root / IDENTITY, MARKER_MAX) or {}).get('pool_id', 'unknown'))
            report[name] = {'status': 'error', 'reason': 'cross_device_rollback_unsupported'
                            if exc.errno == errno.EXDEV else 'rollback_io_error'}
            continue
        _fsync_dir(root)
        _fsync_dir(dst.parent)
        ok = verify(dst, expected)
        report[name] = {'status': 'returned' if ok else 'error', 'files': len(expected['files']),
                        'bytes': sum(size for size, _ in expected['files'].values())}
        if not ok:
            report[name]['reason'] = 'rollback_integrity_error'
    _write_json(root / '.migration' / 'rollback.json', {'prepared_at': now(), 'items': report})
    return report
