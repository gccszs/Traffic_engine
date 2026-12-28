"""Read a signal program as one directed road movement per CSV/JSON row."""
import csv
import io
import json

FIELDS = ('cross_id', 'start_step', 'offset', 'phase', 'green', 'yellow', 'all_red',
          'from_link', 'to_link', 'turn')
MAX_BYTES = 1024 * 1024


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError('JSON 行内含重复字段。')
    return dict(pairs)


def _rows(source):
    if not isinstance(source, str) or len(source.encode('utf-8')) > MAX_BYTES:
        raise ValueError('请选择不超过 1 MiB 的 UTF-8 CSV 或 JSON 文件。')
    text = source.lstrip('\ufeff').strip()
    if text.startswith('['):
        try:
            rows = json.loads(text, object_pairs_hook=_unique)
        except json.JSONDecodeError as exc:
            raise ValueError(f'JSON 第 {exc.lineno} 行格式不正确。') from exc
    else:
        try:
            reader = csv.DictReader(io.StringIO(text), strict=True)
            if sorted(reader.fieldnames or []) != sorted(FIELDS):
                raise ValueError('CSV 表头须与当前路网模板一致，JSON 请使用行数组。')
            rows = list(reader)
        except csv.Error as exc:
            raise ValueError('CSV 格式不正确。') from exc
    if not 1 <= len(rows) <= 10000:
        raise ValueError('请提供 1–10000 条放行记录。')
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != set(FIELDS):
            raise ValueError(f'记录 {index} 的字段与模板不一致。')
        for name in FIELDS[:-1]:
            value = row[name]
            if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 10:
                value = int(value)
            if type(value) is not int or not 0 <= value <= 10**9:
                raise ValueError(f'记录 {index} 的 {name} 必须是非负整数。')
            row[name] = value
        yield index, row


def parse_programs(source, signals):
    legal = {c['cross_id']: {(a, b): turn for p in c['phases'] for a, b, turn in p.get('movements', [])}
             for c in signals if 'cycle_seconds' in c}
    batch = {}
    for index, row in _rows(source):
        cross, start, slot = row['cross_id'], row['start_step'], row['phase']
        pair = row['from_link'], row['to_link']
        label = f'记录 {index}（路口 {cross}，第 {start} 步，P{slot}）'
        if pair not in legal.get(cross, {}) or row['turn'] != legal[cross][pair]:
            raise ValueError(f'{label} 的进口、出口或转向与当前路网不符。')
        if not (5 <= row['green'] <= 300 and 1 <= row['yellow'] <= 30 and 1 <= row['all_red'] <= 30):
            raise ValueError(f'{label} 的绿灯须为 5–300 秒，黄灯和全红须为 1–30 秒。')
        period = batch.setdefault(cross, {}).setdefault(start, dict(offset=row['offset'], phases={}))
        if period['offset'] != row['offset']:
            raise ValueError(f'{label} 的相位差与同一时段其他行不一致。')
        timing = {k: row[k] for k in ('green', 'yellow', 'all_red')}
        phase = period['phases'].setdefault(slot, dict(**timing, movements=set()))
        if any(phase[k] != v for k, v in timing.items()) or pair in phase['movements']:
            raise ValueError(f'{label} 中同相位配时不一致或放行流向重复。')
        phase['movements'].add(pair)

    result = []
    for cross, by_start in batch.items():
        if 0 not in by_start or len(by_start) > 96:
            raise ValueError(f'路口 {cross} 须从第 0 步开始，最多 96 个时段。')
        periods = []
        for start, period in sorted(by_start.items()):
            label = f'路口 {cross} 第 {start} 步'
            slots = period['phases']
            if len(slots) > 64 or sorted(slots) != list(range(1, len(slots)+1)):
                raise ValueError(f'{label} 的相位请从 1 连续编号，最多 64 个。')
            phases = [slots[k] for k in sorted(slots)]
            missing = set(legal[cross]) - set().union(*(p['movements'] for p in phases))
            if missing:
                a, b = min(missing)
                raise ValueError(f'{label} 缺少 R{a} → R{b} 等 {len(missing)} 个流向。')
            if period['offset'] >= sum(p['green'] + p['yellow'] + p['all_red'] for p in phases):
                raise ValueError(f'{label} 的相位差必须小于周期。')
            for phase in phases:
                phase['movements'] = sorted(phase['movements'])
            periods.append(dict(start_step=start, offset=period['offset'], phases=phases))
        result.append(dict(cross_id=cross, periods=periods))
    return result
