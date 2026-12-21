"""Compile a bounded, per-origin demand file into sparse changes at step boundaries."""
import csv
import io
import json
from collections import defaultdict


def parse_profile(source, state):
    if not isinstance(source, str) or len(source.encode("utf-8")) > 128 * 1024:
        raise ValueError("请上传不超过 128 KiB 的 UTF-8 CSV 或 JSON。")
    text = source.lstrip("\ufeff").strip()
    if text.startswith("["):
        rows = json.loads(text)
        offset = 1
    else:
        reader = csv.DictReader(io.StringIO(text), strict=True)
        try:
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ValueError("CSV 表头为空或重复。")
            rows = list(reader)
        except csv.Error as exc:
            raise ValueError(f"CSV 第 {reader.line_num} 行格式错误。") from exc
        offset = 2
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        raise ValueError("请提供 1–1000 条入口流量记录。")
    available = {o["link_id"]:o["vehicles_per_minute"] for o in state["editable_origins"]}
    parsed = []
    segmented = False
    for number, row in enumerate(rows, offset):
        prefix = f"第 {number} 行"
        if not isinstance(row, dict) or set(row) - {"link_id","start_step","end_step","vehicles_per_minute"}:
            raise ValueError(prefix + "含未知列，请使用模板。")

        def integer(field, default=None):
            value = row.get(field)
            if value in ("", None) and default is not None:
                return default
            if isinstance(value, str) and value.strip().isascii() and value.strip().isdigit() and len(value.strip()) <= 10:
                value = int(value.strip())
            if type(value) is not int or not 0 <= value <= 2147483647:
                raise ValueError(f"{prefix}的 {field} 需要非负整数。")
            return value

        if any(row.get(field) not in ("", None) for field in ("start_step", "end_step")):
            segmented = True
            if state["step"] != 0:
                raise ValueError("分段发车只能在第 0 步配置，请重新载入场景。")
        link = integer("link_id")
        start = integer("start_step", state["step"] + 1)
        end = integer("end_step", 2147483647)
        rate = integer("vehicles_per_minute")
        if link not in available or not 0 <= available[link] <= 60:
            raise ValueError(f"{prefix}的 R{link} 不是可调入口。")
        if rate > 60 or not state["step"] < start <= end:
            raise ValueError(prefix + "需要 0–60 辆/分，起始步应晚于当前步且不超过结束步。")
        parsed.append((link,start,end,rate,number))
    parsed.sort()
    changes = defaultdict(dict)
    last = {}
    intervals = []
    result = []
    for link,start,end,rate,number in parsed:
        if last.get(link, 0) >= start:
            raise ValueError(f"第 {number} 行与入口 R{link} 的其他时段重叠。")
        last[link] = end
        if intervals and intervals[-1][0] == link and intervals[-1][2] + 1 == start and intervals[-1][3] == rate:
            previous = intervals[-1]
            intervals[-1] = (link, previous[1], end, rate)
        else:
            intervals.append((link, start, end, rate))
        result.append(dict(link_id=link,start_step=start,end_step=None if end==2147483647 else end,
                           vehicles_per_minute=rate))
    for link, start, end, rate in intervals:
        changes[start][link] = rate
        if end != 2147483647:
            changes[end + 1][link] = available[link]
    return result, dict(changes), {link:available[link] for link in last}, segmented
