"""Single source of truth for WeatherRouter on-disk data locations.

ARCHITECTURE RULE (P0, 1.0.5.3): every weather datum, history, radar original,
provider cache, temporary file and reconstructable storage index lives below
``<config>/.cache/weather_router/``. Home Assistant Supervisor excludes
``.cache/*`` from backups (supervisor#6483, Feb 2026). Configuration, storage
limits, priorities and user settings stay in the ConfigEntry and are backed up.

Never write weather data below ``.storage`` or any other backup-relevant path.
Future providers obtain directories only via :func:`provider_cache_dir`.
Old locations are read once for migration (``storage_migration``) and are then
replaced by a tiny marker file so that no version silently writes there again.
"""
from __future__ import annotations

from pathlib import Path
import re

CACHE_PARTS = ('.cache', 'weather_router')

# name: (legacy location below <config>, subdirectory below the data root)
LEGACY_LOCATIONS = {
    'pool': (('.storage', 'weather_router_pool'), 'pool'),
    'opera_ring': (('.storage', 'weather_router_opera_ring'), 'opera_ring'),
    'dwd_validity': (('weather_router', 'dwd-validity'), 'dwd-validity'),
}

_NAME = re.compile(r'[a-z0-9][a-z0-9_-]{0,47}\Z')


class BackupRelevantPathError(ValueError):
    """A data path would land outside the backup-excluded data root."""


def data_root(config_dir) -> Path:
    return Path(config_dir).joinpath(*CACHE_PARTS)


def data_path(config_dir, name: str) -> Path:
    return data_root(config_dir) / LEGACY_LOCATIONS[name][1]


def legacy_path(config_dir, name: str) -> Path:
    return Path(config_dir).joinpath(*LEGACY_LOCATIONS[name][0])


def provider_cache_dir(config_dir, provider: str, name: str) -> Path:
    """The only sanctioned location for new provider caches/temporary data."""
    if not (_NAME.fullmatch(provider) and _NAME.fullmatch(name)):
        raise BackupRelevantPathError('invalid_cache_name')
    return data_root(config_dir) / 'providers' / provider / name


def ensure_backup_excluded(config_dir, path) -> Path:
    """Refuse any data directory that is not inside the excluded data root."""
    root = data_root(config_dir).absolute()
    candidate = Path(path).absolute()
    if candidate != root and root not in candidate.parents:
        raise BackupRelevantPathError('backup_relevant_path_forbidden')
    if '..' in candidate.parts:
        raise BackupRelevantPathError('backup_relevant_path_forbidden')
    return candidate


def display_path(config_dir, path) -> str:
    """Path as the operator knows it (``/config/...``), never host internals."""
    try:
        rel = Path(path).absolute().relative_to(Path(config_dir).absolute())
    except ValueError:
        return 'unbekannt'
    return '/config/' + rel.as_posix()


# Supervisor contains ".cache/*" in HOMEASSISTANT_BACKUP_EXCLUDE since
# supervisor#6483 (merged 2026-02-03). Releases from 2026.03 certainly ship it;
# for 2026.02.x the exact release is not verified, so it is reported honestly.
SUPERVISOR_CERTAIN = (2026, 3)
SUPERVISOR_RULE_MERGED = (2026, 2)


def classify_backup(*, supervisor_version=None, core_excludes=None, hassio=False):
    """Return a stable, frontend-safe backup classification for the data root."""
    if hassio:
        match = re.match(r'(?:supervisor-)?(\d{4})\.(\d{1,2})', str(supervisor_version or ''))
        if not match:
            return {'status': 'unknown', 'basis': 'supervisor_version_unknown'}
        version = (int(match.group(1)), int(match.group(2)))
        if version >= SUPERVISOR_CERTAIN:
            return {'status': 'excluded', 'basis': 'supervisor_rule_cache',
                    'supervisor': f'{version[0]}.{version[1]:02d}'}
        if version >= SUPERVISOR_RULE_MERGED:
            return {'status': 'unverified', 'basis': 'supervisor_release_unverified'}
        return {'status': 'included', 'basis': 'supervisor_without_cache_rule'}
    if core_excludes is None:
        return {'status': 'unknown', 'basis': 'core_rules_unavailable'}
    if any(pattern in ('.cache/*', '.cache/**', '.cache') for pattern in core_excludes):
        return {'status': 'excluded', 'basis': 'core_rule_cache'}
    return {'status': 'included', 'basis': 'core_backup_without_cache_rule'}
