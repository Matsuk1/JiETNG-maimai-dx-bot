"""Build the same ranked groups for the player's results and image export."""

import re

from modules.config_loader import MAIMAI_VERSION
from modules.maimai_utils import parse_level_value
from modules.platform import service
from modules.platform.store import Invalid
from modules.record_manager import achievement_value, get_single_ra, parse_dx_score
from modules.record_selector import select_records

# URL key, selector, display label, description
MODES = {
    "best": ("all", "全曲", "全部已保存成绩"),
    "b50": ("best50", "B50", "旧曲 35 + 新曲 15"),
    "b35": ("best35", "B35", "仅旧曲"),
    "b15": ("best15", "B15", "仅新曲"),
    "utage": ("utage", "宴会场", "达成率从高到低"),
    "b40": ("best40", "B40", "旧曲 25 + 新曲 15 · 旧算法"),
    "allb50": ("allb50", "全曲 B50", "全曲前 50"),
    "allb35": ("allb35", "全曲 B35", "全曲前 35"),
    "apb50": ("apb50", "AP B50", "AP／AP+"),
    "fdxb50": ("fdxb50", "FDX B50", "FDX／FDX+"),
    "recent": ("rct50", "近期游玩", "官方游玩记录"),
    "idlb50": ("idlb50", "理想 B50", "下一档预估"),
    "sun50": ("sun50", "寸止", "接近 SSS／SSS+"),
    "unknown": ("unknown", "未匹配", "未匹配本地谱面"),
}
ALIASES = {mode: key for key, (mode, _, _) in MODES.items()}
LEVELS = [str(i) + suffix for i in range(1, 16) for suffix in (("", "+") if 5 <= i < 15 else ("",))]
DIFFS = ("basic", "advanced", "expert", "master", "remaster")


def filters(args):
    fields = {}
    diffs = [d for d in DIFFS if d in args.getlist("diff")]
    if diffs:
        fields["diff"] = diffs
    for key, allowed in (("type", ("dx", "std")), ("low", LEVELS), ("high", LEVELS)):
        if args.get(key) in allowed:
            fields[key] = args[key]
    for key, pattern in (("ra", r"\d{1,4}"), ("ach", r"\d{1,3}(?:\.\d{1,4})?")):
        if re.fullmatch(pattern, args.get(key, "")):
            fields[key] = args[key]
    for key in ("next", "dx", "rank_first"):
        if args.get(key) == "1":
            fields[key] = "1"
    return fields


def _select(rows, mode, fields, region):
    low, high = fields.get("low", "1"), fields.get("high", "15")
    if LEVELS.index(low) > LEVELS.index(high):
        low, high = high, low
    start = min(parse_level_value(low)) if "low" in fields or "high" in fields else 0
    stop = max(parse_level_value(high))
    min_ra, min_ach = int(fields.get("ra", 0)), float(fields.get("ach", 0))

    def matches(r):
        return (
            ("type" not in fields or r["type"] == fields["type"])
            and ("diff" not in fields or r["difficulty"] in fields["diff"])
            and start <= (r.get("internalLevelValue") or 0) <= stop
            and r["ra"] >= min_ra
            and achievement_value(r["score"]) >= min_ach
        )

    rank_first = "rank_first" in fields
    if not rank_first:
        rows = [r for r in rows if matches(r)]
    if mode == "all":
        rows.sort(
            key=lambda r: (r["dx_percentage" if "dx" in fields else "ra"], achievement_value(r["score"])),
            reverse=True,
        )
        up, down = rows, []
    elif mode == "utage":
        up = sorted(
            (r for r in rows if r["type"] == "utage"),
            key=lambda r: (achievement_value(r["score"]), r["dx_percentage"]),
            reverse=True,
        )
        down = []
    else:
        order = " ".join("-" + k for k in ("next", "dx") if k in fields)
        up, down, _ = select_records(rows, mode, order, region)
        if mode == "allb50":
            up, down = up[:35], up[35:]
    for group, offset in ((up, 0), (down, 35 if mode == "allb50" else 0)):
        for i, row in enumerate(group, offset + 1):
            row["position"] = i
    if rank_first:
        up, down = list(filter(matches, up)), list(filter(matches, down))
    return up, down


def board(p, args, *, source=None):
    key = args.get("kind", "b50")
    key = ALIASES.get(key, key)
    if key not in MODES:
        raise Invalid("未知的成绩类型")
    mode, label, description = MODES[key]
    fields = filters(args)
    q = args.get("q", "").strip()[:100]
    if source is None:
        source = service.records(p, "recent" if key == "recent" else "best")
    rows = []
    for i, item in enumerate(source):
        r = dict(item)
        if key == "recent":
            r["play_index"] = i
        if r["type"] == "N/A" and re.match(r"^\[.\]", r["name"]):
            r["type"] = "utage"
        if r["type"] == "utage":
            if key not in ("best", "recent", "utage", "unknown"):
                continue
            r["ra"] = 0
        elif key == "b40":
            r["ra"] = get_single_ra(
                r.get("internalLevelValue") or 0, achievement_value(r["score"]), recent_type=True
            )
        r["score"] = f'{achievement_value(r["score"]):.4f}%'
        r["dx_percentage"] = parse_dx_score(r.get("dx_score"))
        r.setdefault("new_song", False)
        r["internalLevelValue"] = r.get("internalLevelValue") or 0
        r["ra"] = r.get("ra") or 0
        r.setdefault("version", "UNKNOWN")
        rows.append(r)
    up, down = _select(rows, mode, fields, p.region)
    headings = {
        "best": (("", "全曲"),),
        "allb35": (("B35", "全曲"),),
        "allb50": (("B35", "全曲"), ("36–50", "全曲")),
        "sun50": (("SSS+", "目标"), ("SSS", "目标")),
        "recent": (("", label),),
        "unknown": (("", label),),
        "utage": (("UTAGE", label),),
    }.get(key, (("B25" if key == "b40" else "B35", "旧曲"), ("B15", "新曲")))
    matching = [[r for r in group if q.casefold() in r["name"].casefold()] for group in (up, down)]
    total = sum(map(len, matching))
    size = 50
    num = min(max(1, args.get("n", 1, type=int)), max(1, (total + size - 1) // size))
    groups = []
    for (code, name), group in zip(headings, matching, strict=False):
        page = group[(num - 1) * size : num * size]
        if page:
            groups.append(dict(code=code, name=name, rows=page, subtotal=sum(r["ra"] for r in page)))
    return dict(
        kind=key,
        modes=MODES,
        mode=mode,
        label=label,
        description=description,
        total=total,
        num=num,
        size=size,
        groups=groups,
        items=[r for g in groups for r in g["rows"]],
        rating=sum(g["subtotal"] for g in groups),
        filters=fields,
        diffs=DIFFS,
        levels=LEVELS,
        q=q,
        editions=MAIMAI_VERSION[p.region][-1:] if "next" in fields else MAIMAI_VERSION[p.region],
    )
