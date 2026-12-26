"""Executor-only persistent original store; no source-specific or network policy.

Lock order: adapter lock -> transaction lock -> brief pool RLock. Admission
validators and checksum reads run outside the pool lock; startup recovery is
exclusive and validates before the host publishes this instance.
Each transaction is a directory (original + bounded metadata), atomically renamed
after fsync. Recovery validates both before publication. No mutable global index
can discard valid originals. Filesystem allocated blocks/RSS are not byte quotas.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
from threading import RLock
import time
from typing import Callable
from uuid import uuid4
import logging

_LOGGER = logging.getLogger(__name__)

MIB = 1024 * 1024
META_MAX = 8192
STATE_MAX = 65536
INDEX_MAX = 4*MIB  # Serialized generation headers, not a process-RSS promise.
ID = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
GEN = re.compile(r"[0-9a-f]{32}\Z")


class StorageError(ValueError):
    """Safe machine-readable failure; never interpolate paths or data."""


@dataclass(frozen=True)
class ProductPolicy:
    provider_id: str
    product_id: str
    label: str
    validator: Callable[[Path], bool]
    max_original_bytes: int
    recommended_min_bytes: int = 0
    retention_hours: int | None = 12
    retention_allowed_hours: tuple[int, ...] = (6, 12, 24, 48, 72)
    protected_generations: int = 2
    weight: int = 2
    available: bool = True
    supports_refresh: bool = False
    enabled: Callable[[], bool] = lambda: True
    freshness_seconds: int = 300
    protection_group_field: str | None = None
    history_time_field: str | None = None
    freshness_time_field: str | None = None
    time_axis_label: str = 'Erfassungszeit'
    refresh_allowed: Callable[[], bool] = lambda: True
    record_validator: Callable[[Path, dict], bool] | None = None
    source_health_reader: Callable[[], dict] | None = None
    expected_interval_seconds: int | None = None
    protected_generation_reader: Callable[[], set] | None = None
    # 1.0.5.4: registry-driven UI/diagnostics. Defaults keep existing semantics.
    info: dict | None = None                    # meaning/stores/why/kind/retention_note
    controls: tuple | None = None               # subset of USER_CONTROLS; None = derived
    source_kind: str = 'external'               # 'external' source or 'derived' internal journal/copy
    history_kind: str = 'discrete_snapshots'    # or 'replaced_journal' / 'working_copies'
    freshness_mode: str = 'data_time'           # or 'latest_available' (checked newest run)
    max_data_age_seconds: int | None = None     # hard ceiling for 'latest_available'

    @property
    def key(self):
        return f"{self.provider_id}/{self.product_id}"


USER_CONTROLS = ('retention', 'priority', 'clear', 'reload')
SOURCE_STATES = ('ready','loading','stale','source_error','temporarily_unavailable','not_checked','disabled')


def _encoded(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _digest(path):
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sync_dir(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _validate_metadata(policy,metadata):
    if not isinstance(metadata,dict):
        raise StorageError('invalid_metadata')
    if policy.protection_group_field:
        group=metadata.get(policy.protection_group_field)
        if not isinstance(group,str) or not 1<=len(group)<=80:
            raise StorageError('protection_group_required')
    for field in (policy.history_time_field,policy.freshness_time_field):
        if field:
            value=metadata.get(field)
            if type(value) not in (int,float) or not math.isfinite(value):
                raise StorageError('source_time_metadata_required')


class StoragePool:
    """One host-owned instance. All public file operations belong in executor.

    Reservation includes max metadata overhead; reservation-to-used conversion
    occurs under the same lock as rename. A crash before rename leaves only an
    owned txn directory; after rename a self-describing valid generation survives.
    Unknown/suspect files are retained, charged, and cause degraded recovery.
    """

    def __init__(self, root: Path, *, max_mib: int = 256, clock=time.time,
                 disk_free=None, fault=None):
        if type(max_mib) is not int or not 256 <= max_mib <= 2048:
            raise StorageError("invalid_capacity")
        self.root = Path(root)
        if any(p.is_symlink() for p in (self.root, *self.root.parents)):
            raise StorageError("unsafe_root")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = RLock()
        self._clock = clock
        self._disk_free = disk_free or (lambda: shutil.disk_usage(self.root).free)
        self._fault = fault or (lambda stage: None)
        self.max_bytes = max_mib * MIB
        self.policies = {}
        self.records = {}
        self.reservations = {}
        self.pins = {}
        self.closed = False
        self.degraded = set()
        self.evictions = {}
        self.eviction_audit = []
        self.source_health = {}
        self.invalid_generations = set()
        # Trusted host-supplied migration namespaces, never API/user paths.
        self.external_roots = []
        self.external_owners = {}
        self._eviction_paused = 0
        self._record_sizes = {}
        self._index_bytes = 0
        self._committed_bytes = self._tree_bytes()
        self._sequence = 0
        self.state = {"schema": 1, "products": {}, "checks": {}, "history_gaps": {}}
        state = self.root / "settings.json"
        if state.exists():
            if state.is_symlink() or not state.is_file() or state.stat().st_size > STATE_MAX:
                raise StorageError("unsafe_settings")
            try:
                value = json.loads(state.read_bytes())
                if value.get("schema") != 1 or not all(isinstance(value.get(k), dict)
                        for k in ("products", "checks")):
                    raise ValueError()
                if not isinstance(value.get('history_gaps',{}),dict):raise ValueError()
                if not all(isinstance(row,dict)for row in value['products'].values()):raise ValueError()
                for markers in value['checks'].values():
                    if not isinstance(markers,list)or len(markers)>900:raise ValueError()
                    if any(not isinstance(marker,list)or len(marker)!=2
                           or type(marker[0])not in(int,float)or not math.isfinite(marker[0])
                           or not isinstance(marker[1],str)or not GEN.fullmatch(marker[1])for marker in markers):
                        raise ValueError()
                self.state = value
                self.state.setdefault('history_gaps', {})
                self.evictions = {k:v for k,v in value.get('evictions',{}).items()
                                  if isinstance(k,str) and type(v)is int and 0<=v<=10**12}
                self.eviction_audit = self._safe_audit(value.get('eviction_audit',[]))
                saved=value.get('source_health',{})
                for key,row in (saved.items() if isinstance(saved,dict) else ()):
                    if (isinstance(key,str) and isinstance(row,dict) and row.get('status') in SOURCE_STATES
                            and isinstance(row.get('reason'),str) and re.fullmatch(r'[a-z_]{1,80}',row['reason'])
                            and type(row.get('at')) in (int,float) and math.isfinite(row['at'])):
                        self.source_health[key]={'status':row['status'],'reason':row['reason'],'at':row['at']}
                        if type(row.get('success_at')) in (int,float) and math.isfinite(row['success_at']):
                            self.source_health[key]['success_at']=row['success_at']
            except (ValueError, TypeError, AttributeError):
                raise StorageError("invalid_settings") from None

    def register(self, policy: ProductPolicy):
        with self._lock:
            if (not ID.fullmatch(policy.provider_id) or not ID.fullmatch(policy.product_id)
                    or policy.key in self.policies or not callable(policy.validator)
                    or type(policy.max_original_bytes) is not int or policy.max_original_bytes <= 0
                    or policy.protected_generations < 1
                    or (policy.retention_hours not in policy.retention_allowed_hours
                        and not (not policy.available and policy.retention_hours is None))):
                raise StorageError("invalid_registration")
            saved=self.state['products'].get(policy.key,{})
            if (set(saved)-{'retention_hours','weight','priority_mode'}
                    or ('retention_hours'in saved and (type(saved['retention_hours'])is not int
                        or saved['retention_hours']not in policy.retention_allowed_hours))
                    or ('weight'in saved and (type(saved['weight'])is not int or saved['weight']not in(1,2,4,8)))
                    or ('priority_mode'in saved and saved['priority_mode']not in('auto','manual'))):
                raise StorageError('invalid_product_options')
            self.policies[policy.key] = policy
            return policy.key

    @staticmethod
    def _safe_audit(rows):
        if not isinstance(rows,list):return []
        return [r for r in rows[-16:] if isinstance(r,dict)
            and isinstance(r.get('product'),str) and re.fullmatch(r'[a-z][a-z0-9_]{0,63}/[a-z][a-z0-9_]{0,63}',r['product'])
            and r.get('reason') in ('expired','self_pressure','global_pressure','manual_clear','journal_replaced','source_release')
            and type(r.get('freed_bytes'))is int and 0<=r['freed_bytes']<=2048*MIB
            and type(r.get('at'))in(int,float) and math.isfinite(r['at'])]

    def _tree_bytes(self, path=None):
        total = 0
        for item in (path or self.root).rglob("*"):
            if item.is_symlink():
                raise StorageError("unsafe_file")
            if item.is_file():
                total += item.stat().st_size
        return total

    def _usage(self):
        # Committed immutable files have exact sizes rebuilt at recovery and
        # updated atomically by their sole writer. Do not rescan multi-day
        # history on each admission. Only a bounded number of spools are live.
        if any(p.is_symlink() for p in (self.root,*self.root.parents)):
            raise StorageError('unsafe_root')
        committed=self._committed_bytes+sum(self._tree_bytes(p) for p in self.external_roots)
        spooled=sum(self._tree_bytes(r['path']) for r in self.reservations.values())
        reserved=sum(r['bytes'] for r in self.reservations.values())
        if spooled>reserved:
            raise StorageError('reservation_accounting_corrupt')
        return committed+spooled,reserved-spooled

    def account_legacy(self, path, owner=None):
        """Charge an existing owned cache until safe import; no implicit deletion."""
        with self._lock:
            path = Path(path)
            if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_dir():
                raise StorageError("unsafe_legacy_root")
            if path == self.root or self.root in path.parents or path in self.root.parents:
                raise StorageError("overlapping_legacy_root")
            if path not in self.external_roots:
                self.external_roots.append(path)
            if owner is not None:
                if owner not in self.policies:raise StorageError('unknown_product')
                self.external_owners[path]=owner

    def _path(self, generation):
        if not isinstance(generation, str) or not GEN.fullmatch(generation):
            raise StorageError("invalid_generation")
        path = self.root / generation
        if any(p.is_symlink() for p in (path, self.root, *self.root.parents)):
            raise StorageError('unsafe_file')
        return path

    def recover(self):
        with self._lock:
            if self.reservations:
                raise StorageError('busy')
            self.records = {}
            self._record_sizes = {}
            self._index_bytes = 0
            removed = 0
            for item in self.root.iterdir():
                if item.is_symlink():
                    raise StorageError("unsafe_file")
                if re.fullmatch(r"\.txn-[0-9a-f]{32}", item.name) and item.is_dir():
                    # Exact owned name, no symlinks even inside abandoned writes.
                    self._tree_bytes(item)
                    if any(p.name not in ('original','record.json')or not p.is_file()for p in item.iterdir()):
                        self.degraded.add('unrecognized_temporary_files')
                        continue
                    shutil.rmtree(item)
                    removed += 1
                    continue
                if item.name == ".settings.tmp" and item.is_file():
                    item.unlink()
                    continue
                if not GEN.fullmatch(item.name) or not item.is_dir():
                    continue
                try:
                    meta, original = item / "record.json", item / "original"
                    if (meta.is_symlink() or original.is_symlink() or not meta.is_file() or not original.is_file()
                            or {p.name for p in item.iterdir()}!={'original','record.json'} or meta.stat().st_size > META_MAX):
                        raise ValueError()
                    r = json.loads(meta.read_bytes())
                    if not isinstance(r,dict):
                        raise ValueError()
                    sequence=r.get('sequence',0)
                    if type(sequence) is not int or sequence<0:
                        raise ValueError()
                    if not isinstance(r.get('metadata'),dict):
                        raise ValueError()
                    if not isinstance(r.get('eviction_counts',{}),dict)or not isinstance(r.get('eviction_audit',[]),list):
                        raise ValueError()
                    p = self.policies[r["product"]]
                    _validate_metadata(p,r['metadata'])
                    if (type(r['schema']) is not int or r["schema"] != 1 or r["generation"] != item.name
                            or type(r["bytes"]) is not int
                            or type(r['captured_at']) not in (int,float)
                            or type(r.get('protected')) is not bool
                            or not 0 < r["bytes"] <= p.max_original_bytes
                            or original.stat().st_size != r["bytes"]
                            or _digest(original) != r["sha256"]
                            or not math.isfinite(r["captured_at"])
                            or p.validator(original) is not True
                            or (p.record_validator is not None and p.record_validator(original,r['metadata']) is not True)):
                        raise ValueError()
                    meta_size=meta.stat().st_size
                    if self._index_bytes+meta_size>INDEX_MAX:
                        raise StorageError('metadata_capacity_exhausted')
                    self.records[item.name] = r
                    self._index_bytes+=meta_size
                    self._record_sizes[item.name] = self._tree_bytes(item)
                    self._sequence=max(self._sequence,sequence)
                    audit=self._safe_audit(r.get('eviction_audit',[]))
                    self.eviction_audit=self._safe_audit(sorted(
                        {json.dumps(x,sort_keys=True):x for x in self.eviction_audit+audit}.values(),key=lambda x:x['at']))
                    for event in audit:self.state['history_gaps'][event['product']]=True
                    for key,count in r.get('eviction_counts',{}).items():
                        if key in self.policies and type(count)is int and 0<=count<=10**12:
                            self.evictions[key]=max(self.evictions.get(key,0),count)
                    if r.get('history_incomplete') is True:
                        self.state['history_gaps'][r['product']] = True
                except StorageError as exc:
                    if str(exc)=='metadata_capacity_exhausted':raise
                    self.invalid_generations.add(item.name)
                    self.degraded.add('recovery_invalid_record')
                except Exception:
                    self.invalid_generations.add(item.name)
                    self.degraded.add("recovery_invalid_record")
            self.reservations.clear()
            self._committed_bytes = self._tree_bytes()
            return {"validated_generations": len(self.records), "removed_temporary": removed,
                    "used_bytes": self._tree_bytes(), "health": self._health()}

    def _policy_options(self, key):
        p = self.policies[key]
        saved = self.state["products"].get(key, {})
        return {"retention_hours": saved.get("retention_hours", p.retention_hours),
                "weight": saved.get("weight", p.weight),
                "priority_mode": saved.get("priority_mode", "auto")}

    def generations(self, key):
        with self._lock:
            if key not in self.policies:
                raise StorageError("unknown_product")
            return [dict(r) for r in sorted(self.records.values(),
                    key=lambda r: (self._history_time(r),r["captured_at"],r.get('sequence',0),r["generation"])) if r["product"] == key]

    def _history_time(self,r):
        field=self.policies[r['product']].history_time_field
        return r['metadata'].get(field,r['captured_at']) if field else r['captured_at']

    def _enabled(self,policy):
        try:return policy.enabled() is True
        except Exception:
            self.source_health[policy.key]={'status':'source_error','reason':'source_gate_error'}
            return False

    def _source_status(self,policy):
        if self.source_health.get(policy.key,{}).get('reason')=='integrity_error':
            return self.source_health[policy.key]
        if policy.source_health_reader is not None:
            try:
                value=policy.source_health_reader()
                status=value.get('status')
                reason=value.get('reason')or'none'
                if status not in ('ready','source_error','temporarily_unavailable','not_checked','disabled','stale'):
                    raise ValueError()
                if not isinstance(reason,str)or not re.fullmatch(r'[a-z_]{1,80}',reason):raise ValueError()
                return {'status':status,'reason':reason}
            except Exception:return {'status':'source_error','reason':'source_status_error'}
        return self.source_health.get(policy.key,{'status':'not_checked'})

    def _protected_ids(self):
        protected={r['generation'] for r in self.records.values()
                   if r.get('protected') is True or self.pins.get(r['generation'],0)}
        protected.update(self._reader_protected_ids())
        groups={}
        for r in self.records.values():
            policy=self.policies[r['product']]
            if not policy.available or policy.retention_hours is None:
                protected.add(r['generation'])
            group=r['metadata'].get(policy.protection_group_field) if policy.protection_group_field else None
            groups.setdefault((r['product'],group),[]).append(r)
        for (key,_),rows in groups.items():
            rows.sort(key=lambda r:(self._history_time(r),r['captured_at'],r.get('sequence',0),r['generation']))
            protected.update(r['generation'] for r in rows[-self.policies[key].protected_generations:])
        return protected

    def _reader_protected_ids(self):
        protected=set()
        for key,policy in self.policies.items():
            if policy.protected_generation_reader is None:continue
            try:protected.update(policy.protected_generation_reader())
            except Exception:
                # Losing a reader reference must never authorize its deletion.
                protected.update(r['generation']for r in self.records.values()if r['product']==key)
        return protected

    def _protected(self,r):
        return r['generation'] in self._protected_ids()

    def _remove(self, r, reason):
        if self.pins.get(r['generation'],0):
            raise StorageError('busy')
        directory = self._path(r["generation"])
        self._tree_bytes(directory)
        if {p.name for p in directory.iterdir()}!={'original','record.json'}:
            raise StorageError('unexpected_generation_files')
        self._fault('cleanup_started')
        size=self._record_sizes.get(r['generation'],self._tree_bytes(directory))
        # A source adapter may publish its private working copy read-only. Only
        # an already-authorized deletion restores write permission (Windows).
        (directory/'original').chmod(0o600)
        shutil.rmtree(directory)
        self._committed_bytes-=size
        self._index_bytes-=size-r['bytes']
        self._record_sizes.pop(r['generation'],None)
        self.records.pop(r["generation"], None)
        _sync_dir(self.root)
        self._fault('cleanup_removed')
        self.evictions[r["product"]] = self.evictions.get(r["product"], 0) + 1
        self.eviction_audit.append({'product':r['product'],'reason':reason,'freed_bytes':size,'at':self._clock()})
        del self.eviction_audit[:-16]
        self.state['evictions']=dict(self.evictions)
        self.state['eviction_audit']=list(self.eviction_audit)
        if reason not in ('journal_replaced','source_release'):
            self.degraded.add("history_incomplete")
            self.state['history_gaps'][r['product']] = True

    def _make_room(self, needed, owner=None, index_needed=0):
        used, inflight = self._usage()
        def index_fits():
            return self._index_bytes+sum(META_MAX for _ in self.reservations)+index_needed<=INDEX_MAX
        if used + inflight + needed <= self.max_bytes and self._disk_free()>=inflight+needed+MIB and index_fits():
            return
        if self._eviction_paused:
            raise StorageError('migration_headroom_required')
        protected=self._protected_ids()
        eligible = [r for r in self.records.values() if r['generation'] not in protected]
        # Own history first; foreign history weighted by age/priority, never pins.
        eligible.sort(key=lambda r: (r["product"] != owner,
                      r['product'].split('/')[0]!=(owner or'').split('/')[0],
                      self._history_time(r)>=self._clock()-self._policy_options(r['product'])['retention_hours']*3600,
                      self._policy_options(r["product"])["weight"],self._history_time(r)))
        for r in eligible:
            if used + inflight + needed <= self.max_bytes and self._disk_free()>=inflight+needed+MIB and index_fits():
                break
            size = self._tree_bytes(self._path(r["generation"]))
            self._remove(r, "self_pressure" if r["product"] == owner else "global_pressure")
            used -= size
        if used + inflight + needed > self.max_bytes:
            raise StorageError("capacity_exhausted")
        if self._disk_free()<inflight+needed+MIB:
            raise StorageError('disk_space_exhausted')
        if not index_fits():raise StorageError('metadata_capacity_exhausted')

    @contextmanager
    def preserve_during_import(self):
        """No history eviction to manufacture successful legacy migration."""
        with self._lock:
            self._eviction_paused += 1
            try:
                yield
            finally:
                self._eviction_paused -= 1
    def begin(self, key, size):
        with self._lock:
            if self.closed:
                raise StorageError("closed")
            p = self.policies.get(key)
            if p is None or not p.available or not self._enabled(p):
                raise StorageError("product_unavailable")
            if type(size) is not int or not 0 < size <= p.max_original_bytes:
                raise StorageError("invalid_size")
            needed = size + META_MAX
            self._make_room(needed, key, META_MAX)
            token = uuid4().hex
            path = self.root / (".txn-" + token)
            path.mkdir(mode=0o700)
            self._sequence+=1
            self.reservations[token] = {"path": path, "bytes": needed, "size": size, "product": key, "lock": RLock(),
                'sequence':self._sequence,'written':0}
            self._fault("reserved")
            return token

    def abort(self, token):
        with self._lock:
            r=self.reservations.get(token)
        if r is None:
            return
        # Transaction lock precedes global lock; never wait for a validator
        # while owning the global lock.
        with r['lock'], self._lock:
            if token in self.reservations:
                self._tree_bytes(r['path'])
                if any(p.name not in ('original','record.json')or not p.is_file()for p in r['path'].iterdir()):
                    raise StorageError('unrecognized_temporary_files')
                shutil.rmtree(r['path'],ignore_errors=False)
                self.reservations.pop(token,None)

    def shrink_reservation(self, token, size):
        with self._lock:
            r = self.reservations.get(token)
        if r is None:
            raise StorageError('invalid_reservation')
        with r['lock'], self._lock:
            if r is None or type(size) is not int or not r['written']<=size<=r['size'] or size<=0:
                raise StorageError('invalid_size')
            r['size'] = size
            r['bytes'] = size + META_MAX

    def append(self,token,chunk):
        """One bounded HTTP chunk, called by an executor. Never buffer a full ZIP."""
        with self._lock:r=self.reservations.get(token)
        if r is None:raise StorageError('invalid_reservation')
        with r['lock']:
            with self._lock:
                if self.closed or self.reservations.get(token)is not r:raise StorageError('closed')
            if not isinstance(chunk,bytes)or len(chunk)>65536 or r['written']+len(chunk)>r['size']:
                raise StorageError('size_exceeded')
            path=r['path']/'original'
            if r['written']:
                if path.is_symlink()or not path.is_file()or path.stat().st_size!=r['written']:
                    raise StorageError('unsafe_file')
                mode='ab'
            else:mode='xb'
            with path.open(mode)as stream:
                if mode=='xb':os.chmod(path,0o600)
                stream.write(chunk)
            r['written']+=len(chunk)
            self._fault('writing')
            return r['written']

    def commit(self, token, chunks, *, expected_sha256=None, captured_at=None,
               metadata=None, protected=False, authorized=lambda: True, validate=None):
        """chunks is an iterator bounded by reservation, never a free file path.

        Synchronous iterable allows streaming downloads through an adapter spool;
        adapters reserve before fetching and must abort on cancellation/errors.
        """
        with self._lock:
            r=self.reservations.get(token)
        if r is None:
            raise StorageError('invalid_reservation')
        with r['lock']:
            with self._lock:
                if self.reservations.get(token) is not r or self.closed:
                    raise StorageError('invalid_reservation')
            path = r["path"]
            try:
                original = path / "original"
                size = 0
                if chunks is None:
                    if original.is_symlink()or not original.is_file():raise StorageError('unsafe_file')
                    size=original.stat().st_size
                    if size!=r['written']:raise StorageError('truncated_original')
                    with original.open('r+b')as stream:os.fsync(stream.fileno())
                else:
                    with original.open("xb") as stream:
                        os.chmod(original, 0o600)
                        for chunk in chunks:
                            if not isinstance(chunk, bytes) or size + len(chunk) > r["size"]:
                                raise StorageError("size_exceeded")
                            stream.write(chunk)
                            size += len(chunk)
                            self._fault("writing")
                        stream.flush()
                        os.fsync(stream.fileno())
                self._fault("original_synced")
                if size != r["size"]:
                    raise StorageError("truncated_original")
                digest = _digest(original)
                if expected_sha256 is not None and digest != expected_sha256:
                    raise StorageError("checksum_mismatch")
                p = self.policies[r["product"]]
                _validate_metadata(p,metadata or {})
                if p.validator(original) is not True:
                    raise StorageError("validation_failed")
                if p.record_validator is not None and p.record_validator(original,metadata or {}) is not True:
                    raise StorageError('source_metadata_mismatch')
                if validate is not None and validate(original) is not True:
                    raise StorageError("validation_failed")
                captured = self._clock() if captured_at is None else captured_at
                if type(captured) not in (int, float) or not math.isfinite(captured):
                    raise StorageError("invalid_time")
                record = {"schema": 1, "generation": token, "product": r["product"],
                          "sequence":r['sequence'],
                          "bytes": size, "sha256": digest, "captured_at": captured,
                          "history_incomplete": self.state['history_gaps'].get(r['product'],False),
                          "eviction_audit":list(self.eviction_audit),
                          "eviction_counts":dict(self.evictions),
                          "metadata": metadata or {}, "protected": protected is True}
                raw = _encoded(record)
                if len(raw) > META_MAX:
                    raise StorageError("metadata_size_exceeded")
                with (path / "record.json").open("xb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                _sync_dir(path)
                self._fault("metadata_synced")
                with self._lock:
                    if self.closed or not self._enabled(p) or authorized() is not True:
                        raise StorageError("permission_revoked")
                    os.replace(path, self._path(token))
                    _sync_dir(self.root)
                    self.records[token] = record
                    self._record_sizes[token] = size+len(raw)
                    self._index_bytes+=len(raw)
                    self._committed_bytes += size+len(raw)
                    self.reservations.pop(token)
                    self._fault("renamed")
                    return dict(record)
            except BaseException:
                if path.exists():
                    self.abort(token)
                else:
                    with self._lock:
                        if token not in self._record_sizes and self._path(token).exists():
                            self._committed_bytes += self._tree_bytes(self._path(token))
                        self.reservations.pop(token, None)
                raise

    def put(self, key, raw, **kwargs):
        token = self.begin(key, len(raw))
        return self.commit(token, (raw,), **kwargs)

    @contextmanager
    def read(self, generation):
        with self._lock:
            record=self.records.get(generation)
            if record is None:raise StorageError('generation_unavailable')
            path=self._path(generation)/'original'
            self.pins[generation]=self.pins.get(generation,0)+1
        try:
            try:
                if path.is_symlink()or not path.is_file()or _digest(path)!=record['sha256']:
                    raise StorageError('checksum_mismatch')
            except (StorageError,OSError):
                self._mark_invalid(generation)
                raise StorageError('checksum_mismatch')from None
            yield path
        finally:
            with self._lock:self.pins[generation]-=1

    def _mark_invalid(self,generation):
        with self._lock:
            record=self.records.pop(generation,None)
            if record is not None:
                size=self._record_sizes.pop(generation)
                self._index_bytes-=size-record['bytes']
                self.state['history_gaps'][record['product']]=True
                self.source_health[record['product']]={'status':'source_error','reason':'integrity_error'}
            self.invalid_generations.add(generation)
            self.degraded.add('integrity_recovery_required')
            active={r['path'].name for r in self.reservations.values()}
            self._committed_bytes=sum(self._tree_bytes(p)if p.is_dir()else p.stat().st_size
                for p in self.root.iterdir()if p.name not in active)

    def verify_generation(self,generation):
        try:
            with self.read(generation):return True
        except (StorageError,OSError):return False

    def clear(self, key, *, confirmed=False):
        with self._lock:
            if confirmed is not True:
                raise StorageError("confirmation_required")
            rows = self.generations(key)
            reader_protected=self._reader_protected_ids()
            if any(self.pins.get(r["generation"], 0)or r['generation']in reader_protected for r in rows) or any(
                    r["product"] == key for r in self.reservations.values()):
                raise StorageError("busy")
            before = self._tree_bytes()
            for r in rows:
                self._remove(r, "manual_clear")
            self.state["checks"].pop(key, None)
            self._save_state()
            return {"cleared_files": len(rows), "freed_bytes": max(0,before - self._tree_bytes())}

    def discard_generation(self,key,generation):
        """Source-owned lifecycle removal; refuses live readers, no free path."""
        with self._lock:
            row=self.records.get(generation)
            if row is None:return
            if row['product']!=key:raise StorageError('generation_owner_mismatch')
            if self.pins.get(generation,0)or generation in self._reader_protected_ids():
                raise StorageError('busy')
            self._remove(row,'source_release')

    def _save_state(self):
        # Charge the actual atomic temporary file, not a fictitious 64 KiB
        # allocation. Eviction can grow its audit; reconcile before opening it.
        while True:
            raw=_encoded(self.state)
            if len(raw)>STATE_MAX:raise StorageError('settings_size_exceeded')
            self._make_room(len(raw))
            updated=_encoded(self.state)
            if len(updated)<=len(raw):
                raw=updated
                break
        temp = self.root / ".settings.tmp"
        settings_path=self.root/'settings.json'
        if temp.is_symlink() or settings_path.is_symlink():
            raise StorageError('unsafe_settings')
        if temp.exists():
            raise StorageError('pending_settings_recovery')
        old_size=settings_path.stat().st_size if settings_path.exists() else 0
        try:
            with temp.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, settings_path)
            self._committed_bytes += len(raw)-old_size
            _sync_dir(self.root)
        except BaseException:
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    self._committed_bytes += temp.stat().st_size
                    self.degraded.add('settings_write_failed')
            raise

    def checked(self, key, generation, timestamp=None, *, marker_limit=900):
        with self._lock:
            if type(marker_limit) is not int or not 1 <= marker_limit <= 900:
                raise StorageError('invalid_marker_limit')
            if generation not in self.records or self.records[generation]["product"] != key:
                raise StorageError("generation_unavailable")
            checks = self.state["checks"].setdefault(key, [])
            checks.append([self._clock() if timestamp is None else timestamp, generation])
            del checks[:-marker_limit]
            # CAP needs 864 five-minute markers for 72 h; SWSMOS adds 72
            # hourly markers. Bound the total, not 900 independently per source,
            # so long-running sources cannot overflow the 64 KiB state file.
            while sum(map(len,self.state['checks'].values()))>1000:
                oldest=min((rows[0][0],name)for name,rows in self.state['checks'].items()if rows)[1]
                self.state['checks'][oldest].pop(0)
            self._save_state()

    def source_observation(self,key,status,reason):
        with self._lock:
            if key not in self.policies or status not in SOURCE_STATES:
                raise StorageError('invalid_source_status')
            if not isinstance(reason,str) or not re.fullmatch(r'[a-z_]{1,80}',reason):
                raise StorageError('invalid_source_reason')
            now=self._clock()
            previous=self.source_health.get(key,{})
            row={'status':status,'reason':reason,'at':now}
            if status=='ready':
                row['success_at']=now
            elif 'success_at' in previous and status!='not_checked':
                row['success_at']=previous['success_at']   # keep last success across errors
            self.source_health[key]=row
            # In-memory only here (may run in the event loop); flush_state() persists.
            self.state['source_health']={k:dict(v) for k,v in self.source_health.items()
                                         if k in self.policies and v.get('reason')!='integrity_error'}
            self._source_dirty=True

    def flush_state(self):
        """Executor-only: persist pending source observations across restarts."""
        with self._lock:
            if getattr(self,'_source_dirty',False) and not self.closed:
                self._save_state()
                self._source_dirty=False

    def configure(self, *, max_mib=None, product=None, retention_hours=None,
                  weight=None, priority_mode=None):
        with self._lock:
            # Validate the entire patch before mutating any option.
            if product is not None:
                candidate = self.policies.get(product)
                if candidate is None:
                    raise StorageError('unknown_product')
                if not candidate.available:
                    raise StorageError('product_unavailable')
                if retention_hours is not None and (type(retention_hours) is not int or retention_hours not in candidate.retention_allowed_hours):
                    raise StorageError('invalid_retention')
                if weight is not None and (type(weight) is not int or weight not in (1,2,4,8)):
                    raise StorageError('invalid_weight')
                if priority_mode is not None and priority_mode not in ('auto','manual'):
                    raise StorageError('invalid_priority_mode')
            elif any(x is not None for x in (retention_hours,weight,priority_mode)):
                raise StorageError('product_required')
            if max_mib is not None:
                if type(max_mib) is not int or not 256 <= max_mib <= 2048:
                    raise StorageError("invalid_capacity")
                self.max_bytes = max_mib * MIB
            if product is not None:
                p = self.policies.get(product)
                if p is None:
                    raise StorageError("unknown_product")
                opts = self._policy_options(product)
                if retention_hours is not None:
                    if type(retention_hours) is not int or retention_hours not in p.retention_allowed_hours:
                        raise StorageError("invalid_retention")
                    opts["retention_hours"] = retention_hours
                if weight is not None:
                    if type(weight) is not int or weight not in (1, 2, 4, 8):
                        raise StorageError("invalid_weight")
                    opts["weight"] = weight
                if priority_mode is not None:
                    if priority_mode not in ("auto", "manual"):
                        raise StorageError("invalid_priority_mode")
                    opts["priority_mode"] = priority_mode
                    if priority_mode == "auto":
                        opts["weight"] = p.weight
                self.state["products"][product] = opts
            try:
                self._make_room(0)
                self._save_state()
            except StorageError:
                self.degraded.add("pending_resize")
                return self.snapshot()
            self.degraded.discard('pending_resize')
            self.cleanup()
            return self.snapshot()

    def cleanup(self):
        with self._lock:
            protected=self._protected_ids()
            for r in list(self.records.values()):
                if self._policy_options(r['product'])['retention_hours'] is None:continue
                cutoff = self._clock() - self._policy_options(r["product"])["retention_hours"] * 3600
                if self._history_time(r) < cutoff and r['generation'] not in protected:
                    self._remove(r, "expired")

    def _health(self):
        return "degraded" if self.degraded else "ready"

    def _history_incomplete(self,key,rows,checks):
        policy=self.policies[key]
        if (self.state['history_gaps'].get(key,False)or not rows
                or policy.protection_group_field is not None or not policy.expected_interval_seconds):
            return True
        interval=policy.expected_interval_seconds
        start=self._clock()-(self._policy_options(key)['retention_hours']or 0)*3600
        points=sorted(marker[0]for marker in checks if marker[1]in self.records
                      and start-interval*1.5<=marker[0]<=self._clock())if checks else [self._history_time(r)for r in rows]
        return (not points or points[0]>start+interval*1.5
                or self._clock()-points[-1]>interval*1.5
                or any(b-a>interval*1.5 for a,b in zip(points,points[1:])))

    def snapshot(self):
        with self._lock:
            used, inflight = self._usage()
            temporary=sum(r['bytes']for r in self.reservations.values())-inflight
            products = []
            protected_ids=self._protected_ids()
            legacy={}
            for path,owner in self.external_owners.items():
                legacy[owner]=legacy.get(owner,0)+self._tree_bytes(path)
            for key, policy in self.policies.items():
                try:
                    products.append(self._product_snapshot(key,policy,protected_ids,legacy))
                except Exception:  # noqa: BLE001 - one product must not hide all others
                    _LOGGER.exception('WeatherRouter storage status failed for product %s', key)
                    products.append(self._product_error_row(key,policy))
            recommended = sum(p.recommended_min_bytes for p in self.policies.values() if p.available and self._enabled(p))
            failed=[p['id'] for p in products if p.get('status_error')]
            reasons=sorted(self.degraded|({'product_status_error'} if failed else set()))
            return {"schema": "weather_router.storage.v1", "max_bytes": self.max_bytes,
                    "used_bytes": used, "reserved_inflight_bytes": inflight,
                    "temporary_bytes":temporary,"inflight_total_bytes":inflight+temporary,
                    "metadata_index_bytes":self._index_bytes,"metadata_index_limit_bytes":INDEX_MAX,
                    "unresolved_generations":len(self.invalid_generations),
                    "available_to_max_bytes": max(0, self.max_bytes-used-inflight),
                    "filesystem_free_bytes": self._disk_free(),
                    "recommended_min_bytes": recommended,
                    "minimum_shortfall_bytes": max(0, recommended-self.max_bytes),
                    "metadata_and_unindexed_bytes": used-sum(p["actual_bytes"] or 0 for p in products)-temporary,
                    "recent_evictions":list(self.eviction_audit),
                    "failed_products": failed,
                    "health": "degraded" if failed else self._health(), "reasons": reasons, "products": products}

    @staticmethod
    def _controls(policy, enabled):
        """Only controls this product really supports and that help the user."""
        if not policy.available:
            return []
        if policy.controls is not None:
            wanted = [c for c in policy.controls if c in USER_CONTROLS]
        else:
            wanted = []
            if len(policy.retention_allowed_hours) > 1:
                wanted.append('retention')
            if policy.history_kind == 'discrete_snapshots':
                wanted.append('priority')
            wanted.append('clear')
            if policy.supports_refresh:
                wanted.append('reload')
        if 'reload' in wanted and not policy.supports_refresh:
            wanted.remove('reload')
        return wanted

    def _product_error_row(self,key,policy):
        """Honest placeholder: identity only, every measured value unknown."""
        return {"id": key, "provider_id": policy.provider_id, "label": policy.label,
                "available": policy.available, "enabled": None, "status_error": True,
                "source_health": {'status':'source_error','reason':'product_status_error'},
                "health": 'status_error', "supports_refresh": False, "refresh_allowed": False,
                "actual_bytes": None, "pending_legacy_bytes": None, "generation_count": None,
                "protected_count": None, "retention_allowed_hours": [], "oldest_at": None,
                "newest_at": None, "last_checked_at": None, "history_incomplete": True,
                "time_axis_label": policy.time_axis_label}

    def _product_snapshot(self,key,policy,protected_ids,legacy):
        rows = self.generations(key)
        protected_rows = [r for r in rows if r['generation'] in protected_ids]
        pin_rows = [r for r in rows if self.pins.get(r['generation'],0)]
        checks = self.state['checks'].get(key) or []
        last_checked = checks[-1][0] if checks else rows[-1]['captured_at'] if rows else None
        fresh_at=(rows[-1]['metadata'].get(policy.freshness_time_field,rows[-1]['captured_at'])
                  if rows and policy.freshness_time_field else last_checked)
        enabled = policy.available and self._enabled(policy)
        now = self._clock()
        if rows and policy.freshness_mode == 'latest_available':
            # Fresh = a successful check confirmed we hold the newest published
            # run recently, AND the data itself is within a hard age ceiling.
            data_at = fresh_at if policy.freshness_time_field else rows[-1]['captured_at']
            stale = (not checks or not 0 <= now-checks[-1][0] <= policy.freshness_seconds
                     or (policy.max_data_age_seconds is not None
                         and not 0 <= now-data_at <= policy.max_data_age_seconds))
        else:
            stale = bool(rows) and not 0 <= now-fresh_at <= policy.freshness_seconds
        observed = self.source_health.get(key, {})
        derived = policy.source_kind == 'derived'
        return {"id": key, "provider_id": policy.provider_id,
            "label": policy.label, "available": policy.available, "enabled": enabled,
            "source_health": ({'status':'not_available'}if not policy.available else
                {'status':'disabled'}if not enabled else
                {'status':'not_applicable'} if derived else self._source_status(policy)),
            "source_checked_at": None if derived else observed.get('at'),
            "source_success_at": None if derived else observed.get('success_at'),
            "source_kind": policy.source_kind,
            "health": 'not_available' if not policy.available else 'disabled' if not enabled else
                'pending_migration'if legacy.get(key,0) else
                'empty' if not rows else 'stale' if stale else 'ready',
            "freshness_mode": policy.freshness_mode,
            "info": dict(policy.info) if isinstance(policy.info, dict) else None,
            "controls": self._controls(policy, enabled),
            "supports_refresh": policy.supports_refresh,
            "refresh_allowed": policy.supports_refresh and enabled and policy.refresh_allowed() is True,
            "actual_bytes": sum(self._record_sizes[r['generation']] for r in rows)+legacy.get(key,0),
            "pending_legacy_bytes":legacy.get(key,0),
            "generation_count": len(rows), "protected_count": len(protected_rows),
            "file_count":2*len(rows),
            "protected_bytes": sum(r['bytes'] for r in protected_rows),
            "evictable_bytes": sum(r['bytes'] for r in rows if r not in protected_rows),
            "pinned_bytes": sum(r['bytes'] for r in pin_rows),
            "recommended_min_bytes": policy.recommended_min_bytes,
            "retention_allowed_hours": list(policy.retention_allowed_hours),
            **self._policy_options(key),
            "oldest_at": self._history_time(rows[0]) if rows else None,
            "newest_at": self._history_time(rows[-1]) if rows else None,
            "time_axis_label":policy.time_axis_label,
            "last_checked_at": last_checked,
            "recorded_check_count": len(checks),
            "history_incomplete":(self._history_incomplete(key,rows,checks)
                                  if policy.history_kind == 'discrete_snapshots' else None),
            "history_kind":policy.history_kind,
            "eviction_count": self.evictions.get(key, 0)}

    def close(self):
        with self._lock:
            self.closed=True
            tokens=list(self.reservations)
        for token in tokens:
            self.abort(token)
