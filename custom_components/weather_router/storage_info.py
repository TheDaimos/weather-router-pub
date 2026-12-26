"""Provider-level descriptions for the storage administration (registry-driven).

Products come from the StoragePool registration; this module only adds the
provider texts. A provider without an entry still appears automatically with
an honest placeholder and a status derived from its registered products.
"""
from __future__ import annotations

PROVIDER_INFO = {
    'opera': {
        'name': 'OPERA · EUMETNET-Radarverbund',
        'task': 'Europäisches Niederschlagsradar: RATE-Komposite als Radarhistorie und Radarquelle für Consumer.',
        'origin': 'EUMETNET OPERA (Zusammenschluss europäischer Wetterdienste), offene Daten über MeteoGate/S3.',
        'source_url': 'https://www.eumetnet.eu/',
    },
    'dwd': {
        'name': 'DWD · Deutscher Wetterdienst',
        'task': 'Amtliche Warnungen und Straßenwetterprognosen; weitere DWD-Produkte vorbereitet.',
        'origin': 'DWD Open Data (opendata.dwd.de).',
        'source_url': 'https://www.dwd.de/',
    },
    'wsv': {
        'name': 'WSV · Wasserstraßen- und Schifffahrtsverwaltung des Bundes',
        'task': 'Pegelmessungen an Bundeswasserstraßen: aktuelle Wasserstände für Consumer mit Einwilligung (ab 1.0.7.2, nur Speicher); Ablage-Pilot unverändert.',
        'origin': 'PEGELONLINE der WSV.',
        'source_url': 'https://www.pegelonline.wsv.de/',
    },
    'bsh': {
        'name': 'BSH · Bundesamt für Seeschifffahrt und Hydrographie',
        'task': 'Tide- und Wasserstandsprognosen (vorbereitet).',
        'origin': 'Bundesamt für Seeschifffahrt und Hydrographie.',
        'source_url': 'https://www.bsh.de/',
    },
    'nlwkn': {
        'name': 'NLWKN · Niedersächsischer Landesbetrieb für Wasserwirtschaft, Küsten- und Naturschutz',
        'task': 'Hochwasserwarnungen und Sperrwerksstatus (vorbereitet).',
        'origin': 'Niedersächsischer Landesbetrieb NLWKN.',
        'source_url': 'https://www.nlwkn.niedersachsen.de/',
    },
}


def implementation_status(products):
    available = [p for p in products if p.get('available')]
    if not available:
        return 'prepared'           # data model present, no source integration claimed
    if all(p.get('available') for p in products):
        return 'implemented'
    return 'partial'


def provider_view(products):
    """Ordered provider list with info, product ids and summed bytes."""
    groups = {}
    for row in products:
        groups.setdefault(row.get('provider_id'), []).append(row)
    out = []
    for provider_id, rows in groups.items():
        info = PROVIDER_INFO.get(provider_id)
        known = sum(r['actual_bytes'] for r in rows if isinstance(r.get('actual_bytes'), int))
        out.append({
            'id': provider_id,
            'name': info['name'] if info else str(provider_id).upper(),
            'task': info['task'] if info else None,
            'origin': info['origin'] if info else None,
            'source_url': info['source_url'] if info else None,
            'described': info is not None,
            'implementation': implementation_status(rows),
            'products': [r['id'] for r in rows],
            'actual_bytes': known,
            'bytes_complete': all(isinstance(r.get('actual_bytes'), int) for r in rows),
        })
    return out
