"""Package captured engine states in a standalone, read-only HTML replay."""

import json
from base64 import b64encode
from pathlib import Path


ASSETS = Path(__file__).resolve().parent / 'sandbox'
VEHICLE_ASSET_NAMES = ('car-blue', 'car-gray', 'car-orange', 'bus', 'truck')


def render_replay(frames, *, recording=None):
    template = (ASSETS / 'index.html').read_text(encoding='utf-8')
    css = (ASSETS / 'sandbox.css').read_text(encoding='utf-8')
    script = '\n'.join((ASSETS / name).read_text(encoding='utf-8') for name in
                       ('scene3d.js', 'road_paint.js', 'spatial.js', 'signal_timing.js', 'sandbox.js'))
    asset_urls = {
        name: 'data:image/webp;base64,' + b64encode((ASSETS / 'assets' / f'{name}.webp').read_bytes()).decode('ascii')
        for name in VEHICLE_ASSET_NAMES
    }
    data = json.dumps({'version': 1, 'frames': list(frames), 'asset_urls': asset_urls, 'recording':recording},
                      ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    return (template.replace('<link rel="stylesheet" href="/sandbox.css">', f'<style>{css}</style>')
            .replace('<script src="/scene3d.js" defer></script>', '')
            .replace('<script src="/road_paint.js" defer></script>', '')
            .replace('<script src="/spatial.js" defer></script>', '')
            .replace('<script src="/signal_timing.js" defer></script>', '')
            .replace('<script src="/sandbox.js" defer></script>', '')
            .replace('<script src="/neighborhood.js" defer></script>', '')
            .replace('</body>', f'<script type="application/json" id="replay-data">{data}</script><script>{script}</script></body>'))
