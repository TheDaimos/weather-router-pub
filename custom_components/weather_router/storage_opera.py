"""OPERA adapter: existing reader/ODIM semantics, shared persistent byte budget."""
from contextlib import contextmanager
from datetime import datetime, timezone,timedelta
from hashlib import sha256
import json
import re

from .opera_ring_buffer import OperaRingBuffer, MAX_ORIGINAL, HDF5_MAGIC, _utc
from .opera_odim_metadata import inspect_odim_hdf5
from .storage_pool import ProductPolicy, MIB, StorageError, _sync_dir

RATE = 'opera/rate'


def rate_valid(path):
    inspect_odim_hdf5(path, expected_product='RATE')
    return True


def json_valid(path):
    return isinstance(json.loads(path.read_bytes()), (dict, list))


def rate_record_valid(path,metadata):
    observed=_utc(metadata.get('stamp'))
    inspected=inspect_odim_hdf5(path,expected_product='RATE')
    return (datetime.fromisoformat(inspected.valid_at)==observed
            and metadata.get('observation_timestamp')==observed.timestamp())


def register_opera(pool, *, validator=rate_valid):
    pool.register(ProductPolicy('opera', 'rate', 'OPERA · RATE-Originale', validator,
        MAX_ORIGINAL, recommended_min_bytes=256*MIB, retention_hours=6,
        retention_allowed_hours=tuple(range(1,49)), protected_generations=2,supports_refresh=True,freshness_seconds=1650,
        history_time_field='observation_timestamp',freshness_time_field='observation_timestamp',time_axis_label='Radar-Gültigkeitszeit',
        record_validator=rate_record_valid if validator is rate_valid else None,
        # Supported feed and monitor work on UTC quarter hours (opera_monitor.expected_slots).
        # 1.0.5.3 and earlier used 300 s and reported every regular 15-min step as a gap.
        expected_interval_seconds=900,
        controls=('retention','priority','clear','reload'),
        info={'kind':'Messdaten (Radar-Komposit)',
              'meaning':'Originale OPERA-RATE-Komposite (ODIM-HDF5) des europäischen Niederschlagsradars.',
              'stores':'Unveränderte Originaldateien, je UTC-Viertelstunde ein Frame, mit Prüfsumme und Gültigkeitszeit.',
              'why':'Radarhistorie und Grundlage der Radarbereitstellung an Consumer wie GewitterRadar.',
              'retention_note':'Aufbewahrung frei wählbar; die zwei neuesten Frames sind geschützt. Fehlende Viertelstunden werden als Lücke gemeldet, nie ergänzt.'}))
    for product, label, info in [
            ('observations','Erfassungsdiagnose',{'kind':'Diagnose (Journal)',
                'meaning':'Laufendes Journal der Radarerfassung.',
                'stores':'Empfangene Frames, Erstsichtung, Downloadzeitpunkt, Dateigröße und Verzögerung.',
                'why':'Nachvollziehbarkeit von Verzögerungen und Ausfällen der Erfassung.',
                'retention_note':'Wird fortlaufend als aktueller Journalstand ersetzt; keine eigene Aufbewahrung nötig. Leeren setzt nur das Journal zurück.'}),
            ('source_history','Quellendiagnose',{'kind':'Diagnose (Journal)',
                'meaning':'Laufendes Journal der Quellenprüfungen.',
                'stores':'Ergebnis der S3-Listen- und Abrufprüfungen, Erreichbarkeit und Fehlercodes.',
                'why':'Unterscheidung zwischen Quellenausfall, Netzfehler und fehlender Publikation.',
                'retention_note':'Wird fortlaufend als aktueller Journalstand ersetzt; keine eigene Aufbewahrung nötig. Leeren setzt nur das Journal zurück.'})]:
        pool.register(ProductPolicy('opera', product, label, json_valid, 128*1024,
            retention_hours=6, retention_allowed_hours=tuple(range(1,49)), protected_generations=1,
            source_kind='derived', history_kind='replaced_journal', controls=('clear',), info=info))


class PooledOperaRing(OperaRingBuffer):
    """Keep old API and validated inventory; migrate one verified original at a time.

    Old originals stay in the charged legacy namespace until their checksum and
    commit are verified. Interrupted import resumes by stamp+hash, never blindly
    clears a directory. Insufficient temporary headroom is a reported failure;
    no valid old file is dropped to make an import appear successful.
    """

    def __init__(self, root, pool):
        super().__init__(root)
        self.pool = pool
        self.write_epoch = 0
        self.pool.account_legacy(self.root,RATE)
        self.limit_bytes = pool.max_bytes
        self.hours = pool._policy_options(RATE)['retention_hours']

    def _pooled(self):
        return {r['metadata']['stamp']: r for r in self.pool.generations(RATE)}

    def _items(self):
        old = dict(super()._items())
        for stamp, record in self._pooled().items():
            old[_utc(stamp)] = self.pool._path(record['generation'])/'original'
        return sorted(old.items())

    @contextmanager
    def read_frame(self, stamp):
        _utc(stamp)
        with self._lock:
            row = self._pooled().get(stamp)
            if row is not None:
                with self.pool.read(row['generation']) as path:
                    yield path
            else:
                with super().read_frame(stamp) as path:
                    yield path

    def recover(self):
        with self._lock, self.pool.preserve_during_import():
            imported = 0
            removed_temporary = 0
            for path in self.root.glob('.opera-*.tmp'):
                if (re.fullmatch(r'\.opera-[0-9a-f]{32}\.tmp',path.name)
                        and path.is_file()and not path.is_symlink()):
                    path.unlink();removed_temporary+=1
            if removed_temporary:_sync_dir(self.root)
            for dt, path in super()._items():
                stamp = dt.strftime('%Y%m%dT%H%M%SZ')
                row = self._pooled().get(stamp)
                digest = sha256(path.read_bytes()).hexdigest()
                if row is None:
                    row = self.pool.put(RATE, path.read_bytes(), expected_sha256=digest,
                        metadata={'stamp':stamp,'observation_at':stamp,'observation_timestamp':dt.timestamp(),'ingested_at':self.pool._clock()})
                    imported += 1
                if row['sha256'] != digest:
                    raise StorageError('migration_checksum_conflict')
                with self.pool.read(row['generation']) as stored:
                    if sha256(stored.read_bytes()).hexdigest() != digest:
                        raise StorageError('migration_checksum_mismatch')
                path.unlink()
                _sync_dir(self.root)
            for name in ('observations','source_history'):
                path = self.root/(name+'.json')
                if path.exists():
                    if path.is_symlink() or path.stat().st_size > 128*1024:
                        raise StorageError('unsafe_legacy_journal')
                    raw = path.read_bytes()
                    if not self.pool.generations('opera/'+name):
                        self.pool.put('opera/'+name, raw)
                    path.unlink()
                    _sync_dir(self.root)
            return {'originals':[{'stamp':s,'sha256':r['sha256'],'bytes':r['bytes']}
                    for s,r in self._pooled().items()], 'imported':imported,
                    'removed_temporary':removed_temporary,'scientific_status':'UNVERIFIED'}

    def store(self, *, stamp, original, expected_sha256, now=None, validate_original=None, write_epoch=None):
        with self._lock:
            if write_epoch is not None and write_epoch != self.write_epoch:
                raise StorageError("write_cancelled_by_clear")
            instant = _utc(stamp)
            now = now or datetime.now(timezone.utc)
            if now.tzinfo is None or instant > now:
                raise StorageError('invalid_frame_time')
            if not isinstance(original, bytes) or not original.startswith(HDF5_MAGIC):
                raise StorageError('invalid_hdf5_original')
            if not callable(validate_original):
                raise StorageError('odim_validation_required')
            digest = sha256(original).hexdigest()
            if digest != expected_sha256:
                raise StorageError('digest_mismatch')
            row = self._pooled().get(stamp)
            if row:
                if row['sha256'] != digest:
                    raise StorageError('conflicting_frame')
                return {'status':'duplicate', 'sha256':digest}
            # Validator must include caller's stamp/product provenance check.
            token = self.pool.begin(RATE,len(original))
            def validated_chunks():
                yield original
            row = self.pool.commit(token, validated_chunks(), expected_sha256=digest,
                 metadata={'stamp':stamp,'observation_at':stamp,'observation_timestamp':instant.timestamp(),'ingested_at':self.pool._clock()}, validate=validate_original)
            self.pool.cleanup()
            return {'status':'stored','sha256':digest}

    def _trim(self, now, *, expire=True):
        before = len(self.pool.generations(RATE))
        if expire:
            self.pool.cleanup()
        return before-len(self.pool.generations(RATE))

    def snapshot(self):
        self.limit_bytes = self.pool.max_bytes
        self.hours = self.pool._policy_options(RATE)['retention_hours']
        return super().snapshot()

    def verified_frame_catalog(self):
        # Pin/hash one original at a time; never hold the global coordination
        # lock across a multi-hour OPERA catalog scan.
        with self._lock:
            self.hours=self.pool._policy_options(RATE)['retention_hours']
            now=datetime.now(timezone.utc);cutoff=now-timedelta(hours=self.hours);catalog={}
            for instant,path in super()._items():
                if not cutoff<=instant<=now:continue
                size=self._size(path)
                if not 8<=size<=MAX_ORIGINAL:continue
                digest=sha256()
                with path.open('rb')as stream:
                    if stream.read(8)!=HDF5_MAGIC:continue
                    digest.update(HDF5_MAGIC)
                    for chunk in iter(lambda:stream.read(65536),b''):digest.update(chunk)
                stamp=instant.strftime('%Y%m%dT%H%M%SZ')
                catalog[stamp]=(instant,size,digest.hexdigest())
            for stamp,row in self._pooled().items():
                instant=_utc(stamp)
                if not cutoff<=instant<=now:continue
                try:
                    with self.pool.read(row['generation']):
                        catalog[stamp]=(instant,row['bytes'],row['sha256'])
                except (StorageError,OSError):
                    # A quota-expired optional historical generation is not a
                    # new current frame or a reason to block other providers.
                    continue
            return [{'stamp':stamp,'valid_at':instant.isoformat().replace('+00:00','Z'),
                'bytes':size,'sha256':digest,'scientific_status':'UNVERIFIED','tile_authorized':False,
                'historical':(now-instant).total_seconds()>900}
                for stamp,(instant,size,digest) in sorted(catalog.items())]

    def clear(self, *, confirmed=False):
        with self._lock,self.pool._lock:
            if confirmed is not True:raise StorageError('confirmation_required')
            if any(self.pool.pins.get(r['generation'],0)for r in self.pool.generations(RATE)) or any(
                    r['product']==RATE for r in self.pool.reservations.values()):
                raise StorageError('busy')
            self.write_epoch += 1
            legacy=list(super()._items())
            for _,path in legacy:path.unlink()
            _sync_dir(self.root)
            return len(legacy)+self.pool.clear(RATE,confirmed=True)['cleared_files']

    def load_aux(self, name):
        rows = self.pool.generations('opera/'+name)
        if not rows:
            return None
        with self.pool.read(rows[-1]['generation']) as path:
            return path.read_bytes()

    def save_aux(self, name, value):
        self.pool.put('opera/'+name, json.dumps(value,separators=(',',':')).encode('utf-8'))
        # Journals are not meteorological history; retain current only.
        rows = self.pool.generations('opera/'+name)
        with self.pool._lock:
            for r in rows[:-1]:
                if not self.pool._protected(r):
                    self.pool._remove(r,'journal_replaced')
