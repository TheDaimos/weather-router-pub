"""Quota-owned immutable OPERA working copies, preserving the legacy cache API.

No scientific admission, source selection or tile authorization lives here.
Registry-retained paths stay protected even after the cache object is reset.
"""
from datetime import datetime,timezone
from functools import partial
import os,re
from pathlib import Path
from .opera_frame_cache import ImmutableFrameCache,VerifiedFrame,FrameCacheError,MAX_SOURCE_BYTES
from .storage_pool import ProductPolicy,StorageError

KEY='opera/delivery_originals'


def register_delivery(pool):
    # Hash-verified working snapshots, as in the original ImmutableFrameCache.
    # Caller RateDelivery still performs ODIM, age and scientific validation.
    pool.register(ProductPolicy('opera','delivery_originals','OPERA · Unveränderliche Auslieferungskopien',
        lambda path:0<path.stat().st_size<=MAX_SOURCE_BYTES,MAX_SOURCE_BYTES,
        retention_hours=1,retention_allowed_hours=(1,),protected_generations=3,weight=1,
        history_time_field='observation_timestamp',freshness_time_field='observation_timestamp',
        time_axis_label='Radar-Gültigkeitszeit',freshness_seconds=1650,
        source_kind='derived',history_kind='working_copies',controls=(),
        info={'kind':'Interne Arbeitskopien',
              'meaning':'Prüfsummengeschützte, unveränderliche Kopien der aktuell ausgelieferten Radarframes.',
              'stores':'Die zuletzt an Consumer bereitgestellten RATE-Originale.',
              'why':'Konsistente Auslieferung an Consumer wie GewitterRadar, auch während neue Frames eintreffen.',
              'retention_note':'Automatisch verwaltet (1 Stunde, drei neueste geschützt). Keine Löschaktion, um aktive Consumer-Daten nicht zu gefährden.'}))


class PooledFrameCache(ImmutableFrameCache):
    def __init__(self,*,pool,**kwargs):
        super().__init__(**kwargs)
        self.pool=pool
        self._generations={}

    def _drop(self,key):
        frame=self._frames.pop(key);generation=self._generations.pop(key)
        if not any(v.path==frame.path for v in self._frames.values()):
            try:self.pool.discard_generation(KEY,generation)
            except StorageError as exc:
                if str(exc)!='busy':raise

    def admit(self,*,source_path,product,valid_at,expected_sha256):
        if product not in('DBZH','RATE')or not isinstance(valid_at,datetime)or valid_at.tzinfo is None:
            raise FrameCacheError('invalid_product_or_time')
        if not isinstance(expected_sha256,str)or not re.fullmatch('[a-f0-9]{64}',expected_sha256):
            raise FrameCacheError('invalid_digest')
        t=valid_at.astimezone(timezone.utc);key=(product,t.isoformat(),expected_sha256)
        with self._lock:
            if not self.pool._enabled(self.pool.policies[KEY]):raise FrameCacheError('product_unavailable')
            if key in self._frames and self._generations[key]in self.pool.records:
                self._frames.move_to_end(key);return self._frames[key]
            self._frames.pop(key,None);self._generations.pop(key,None)
            source=Path(source_path)
            if source.is_symlink()or not source.is_file()or not 0<source.stat().st_size<=MAX_SOURCE_BYTES:
                raise FrameCacheError('invalid_file')
            size=source.stat().st_size
            if size>self._max_bytes:raise FrameCacheError('source_too_large')
            protected=set(self._protected_paths())
            removable=[k for k,v in self._frames.items()if v.path not in protected]
            count=len(self._frames)+1;total=sum(v.byte_size for v in self._frames.values())+size
            victims=[]
            while count>self._max_frames or total>self._max_bytes:
                if not removable:raise FrameCacheError('protected_cache_capacity')
                victim=removable.pop(0);victims.append(victim);count-=1;total-=self._frames[victim].byte_size
            # A matching persisted copy is immutable and checksum-verified again
            # after restart. Never reuse the mutable caller's original path.
            rows=self.pool.generations(KEY)
            row=next((r for r in reversed(rows)if r['sha256']==expected_sha256
                and r['metadata'].get('product')==product and r['metadata'].get('valid_at')==t.isoformat()
                and self.pool.verify_generation(r['generation'])),None)
            try:
                if row is None:
                    token=self.pool.begin(KEY,size)
                    def chunks():
                        with source.open('rb')as stream:
                            for block in iter(lambda:stream.read(65536),b''):yield block
                    row=self.pool.commit(token,chunks(),expected_sha256=expected_sha256,
                        metadata={'product':product,'valid_at':t.isoformat(),'observation_timestamp':t.timestamp()})
                    self.hash_operations+=1
                path=self.pool._path(row['generation'])/'original'
                os.chmod(path,0o400)
                frame=VerifiedFrame(product,t,expected_sha256,path,row['bytes'])
                self._frames[key]=frame;self._generations[key]=row['generation']
                for victim in victims:self._drop(victim)
                return frame
            except StorageError as exc:
                raise FrameCacheError('digest_mismatch'if str(exc)=='checksum_mismatch'else str(exc))from None

    def get(self,*,product,valid_at,digest):
        frame=super().get(product=product,valid_at=valid_at,digest=digest)
        if frame is not None and frame.path.parent.name not in self.pool.records:return None
        return frame

    def close(self):
        with self._lock:
            for key in list(self._frames):self._drop(key)
            # The inherited directory contains no original bytes in this adapter.
            super().close()


def bind_delivery(delivery,pool):
    """Setup-only binding before any registration; retain factory on reset."""
    from dataclasses import replace
    with delivery._promotion_lock:
        if delivery.current_stamp is not None or delivery.cache._frames:
            raise StorageError('active_delivery_not_rebind')
        factory=partial(PooledFrameCache,pool=pool)
        new=factory(max_bytes=36*1024*1024,protected_paths=delivery.registry.retained_paths)
        delivery.cache.close();delivery.cache=new;delivery._cache_factory=factory
        def retained():
            return {p.parent.name for p in delivery.registry.retained_paths()if p.parent.parent==pool.root}
        pool.policies[KEY]=replace(pool.policies[KEY],protected_generation_reader=retained,
            enabled=lambda:pool._enabled(pool.policies['opera/rate']))
