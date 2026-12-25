"""Refresh shared score parameter docs in the maintained v3.1 contract.

Run with python -m scripts.openapi_v3. The API reads the inline schemas for
validation, so retain accepted aliases there, even when the UI groups them.
"""

import json
from pathlib import Path

from modules.commands.command_config import RANK_COMMANDS
from scripts.api_examples import enrich

SPEC = Path(__file__).resolve().parents[1] / "assets/openapi.json"

# One preferred spelling per selector. Aliases come from the actual dispatcher.
GROUPS = {
    "best50": ("b50", "旧曲 35 + 新曲 15"),
    "best40": ("b40", "旧曲 25 + 新曲 15"),
    "best35": ("b35", "旧曲前 35"),
    "best15": ("b15", "新曲前 15"),
    "allb35": ("ab35", "全曲前 35"),
    "allb50": ("ab50", "全曲前 50"),
    "apb50": ("ap50", "仅 AP / AP+"),
    "fdxb50": ("fdx50", "仅 FDX / FDX+"),
    "rct50": ("r50", "最近成绩，可筛选"),
    "idlb50": ("idealb50", "理想 B50"),
    "sun50": ("s50", "接近 100% 或 100.5%"),
    "unknown": ("unknown", "版本未知"),
}

# Syntax, accepted alias, localized description key and a complete clause.
OPTIONS = [
    ("-diff <name> …", "-difficulty", "难度可多选", "-diff expert master"),
    ("-lv <level> [max]", "-level", "等级或定数，两个值表示闭区间", "-lv 13+ 14.5"),
    ("-type <type> …", "-tp", "谱面类型可多选", "-type dx std"),
    ("-ver <version> …", "-version", "版本可多选，用 + 表示 PLUS", "-ver dx dx+"),
    ("-ra <int> [max]", "-rating", "单曲 Rating，精确值或闭区间", "-ra 300 320"),
    ("-score <number> [max]", "-scr", "达成率百分比，下限或闭区间", "-score 99.5 100.5"),
    ("-dx [int] [max]", "-dxscore", "DX 得分率，整数百分比下限或闭区间。省略数值时按得分率降序", "-dx 95"),
    ("-dxstar <int> [max]", "-star", "DX 星数，精确值或闭区间", "-dxstar 3 5"),
    ("-next", "-nxt", "仅将最新版本视为新曲", "-next"),
    ("-page <int>", "-pg", "成绩组页码，从 1 开始", "-page 2"),
    ("-times <number>", "-tm", "数量倍率，默认 1，大于 0，最高 2.5。每组向上取整到 5 的倍数", "-times 1.5"),
]
VALUES = {
    "-diff": ["basic / bas", "advanced / adv", "expert / exp", "master / mas", "remaster / rem"],
    "-type": ["dx", "std"],
}
USAGE = [
    "只传一个 options 字符串，用空格分隔选项和值。多个筛选条件同时生效。",
    "仅适用于成绩组。best 和 recent 不支持 options。",
    "方括号表示可选，省略号表示可传多个值。空格编码为 %20，加号编码为 %2B。",
    "r50 和 unknown 不按页分组。JSON 的 offset 和 limit 在筛选和分组后生效。",
]
EXAMPLE = "-diff master -lv 13+ -page 2"
NOTES = {
    "me/records": "默认返回全曲最佳成绩。使用 kind 选择成绩组。",
    "me/image": "默认生成 B50。查询单曲时，song_id 不能与 kind、level 或 options 同传。",
    "me/friends": "不传 key 时只返回好友列表。指定 key 后，JSON 默认 best，图片默认 b50。单曲图片只传 key、song_id 和图片格式，可选 refresh。",
}


PARAMETERS = {
    "limit": ("每页最多返回的条数", None),
    "offset": ("跳过的条数", None),
    "q": ("按曲名、曲目 ID 或曲师搜索", None),
    "artist": ("按曲师查找", None),
    "designer": ("按谱师查找", None),
    "version": ("版本", "dx+"),
    "song_id": ("NotesHub 曲目 ID，保留前导零及双人谱的 _L 或 _R 后缀", "000008"),
    "bpm": ("按 BPM 查找", "140-180"),
    "random": ("设为 1 随机选曲", None),
    "key": ("好友列表返回的标识", None),
    "refresh": ("设为 1 重新获取好友数据", None),
    "plate": ("姓名框进度，不能与 level 或 rank 同传", "暁極"),
    "level": ("等级或定数", "13+"),
    "constant": ("定数范围 1–15，最多一位小数", "13.7"),
    "notes": ("依次填写 TAP HOLD SLIDE [TOUCH] BREAK，BREAK 至少为 1", "321 45 67 8 12"),
    "candidate": ("生成图片时使用的候选序号，从 0 开始", None),
}


def contract():
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    kinds = [
        dict(value="best", aliases=[], label="全曲最佳成绩"),
        dict(value="recent", aliases=[], label="最近游玩记录"),
    ]
    for names, mode in RANK_COMMANDS.items():
        value, label = GROUPS[mode]
        if value not in names:
            raise ValueError(f"Unknown preferred value for {mode}")
        kinds.append(dict(value=value, aliases=[a for a in names if a != value], label=label))
    spec["x-score-kinds"] = kinds
    spec["x-score-options"] = dict(
        usage=USAGE,
        flags=[
            dict(
                syntax=syntax,
                alias=alias,
                label=label,
                example=example,
                values=VALUES.get(syntax.split()[0], []),
            )
            for syntax, alias, label, example in OPTIONS
        ],
    )
    option_lines = []
    for item in spec["x-score-options"]["flags"]:
        values = " · ".join(v.replace(" / ", "，别名 ") for v in item["values"])
        option_lines.append(
            f"- `{item['syntax']}`（别名 `{item['alias']}`）{item['label']} {values} · `{item['example']}`"
        )
    for path, methods in spec["paths"].items():
        for operation in methods.values():
            for param in operation.get("parameters", []):
                name = param["name"]
                if name not in PARAMETERS:
                    continue
                label, example = PARAMETERS[name]
                if name == "level" and path.endswith("/progress"):
                    label = "达成进度等级或分类"
                param["description"] = label
                if example is not None:
                    param["example"] = example
    for name, note in NOTES.items():
        operation = spec["paths"]["/api/v3/" + name]["get"]
        operation["description"] = note
        params = {p["name"]: p for p in operation["parameters"]}
        selected = kinds[2:] if name == "me/image" else kinds
        params["kind"]["description"] = "\n".join(
            f"- `{row['value']}` {row['label']}"
            + ("（别名 " + "、".join(f"`{k}`" for k in row["aliases"]) + "）" if row["aliases"] else "")
            for row in selected
        )
        params["options"].update(
            description="\n\n".join(USAGE) + "\n\n" + "\n".join(option_lines), example=EXAMPLE
        )
    return enrich(spec)


if __name__ == "__main__":
    SPEC.write_text(json.dumps(contract(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
