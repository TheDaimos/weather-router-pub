"""Build identity for diagnostics/Export2Git, never invented.

``build_identity.json`` is written with the release commit: ``source_commit`` is
the commit whose runtime files are installed (the identity file itself is the
only runtime difference to that commit). It is reported only if the file's
version equals the running manifest version and the hash is well-formed;
otherwise ``None`` with an explicit basis.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

from .const import DEV_BUILD_VERSION, DEV_LOADER_REV

_FILE = Path(__file__).with_name('build_identity.json')
_SHA = re.compile(r'[0-9a-f]{40}\Z')
_CHANNELS = ('DEV', 'FINAL')


def read_identity(path: Path = _FILE) -> dict:
    out = {'version': DEV_BUILD_VERSION, 'loader': DEV_LOADER_REV, 'channel': None,
           'source_commit': None, 'commit_basis': 'not_available'}
    try:
        raw = path.read_bytes()
        if len(raw) > 4096:
            return out
        data = json.loads(raw)
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict) or data.get('version') != DEV_BUILD_VERSION:
        out['commit_basis'] = 'identity_version_mismatch'
        return out
    if data.get('channel') in _CHANNELS:
        out['channel'] = data['channel']
    commit = data.get('source_commit')
    if isinstance(commit, str) and _SHA.fullmatch(commit):
        out['source_commit'] = commit
        out['commit_basis'] = 'build_identity_file'
    else:
        out['commit_basis'] = 'not_recorded'
    return out


# Read once at import (integration load runs in the executor), never in the event loop.
_CACHED = read_identity()


def build_identity() -> dict:
    return dict(_CACHED)
