"""Public command reference. No account or server configuration is exposed."""

import re

from shared.channel_protocol import CHAT_RANKS
from shared.chat_guide import LANGS, label
from shared.command_reference import EXAMPLES, EXTRA, GROUPS, NOTES, PARAMETERS, SPECS, VALUES
from shared.filter_guide import CHARTS, PROGRESS, rows


def reference(lang, spec):
    def tr(raw):
        return raw.split("|")[LANGS.index(lang) if lang in LANGS else 4] if raw else ""

    flags = {}
    for flag in spec["x-score-options"]["flags"]:
        key, _, args = flag["syntax"].partition(" ")
        flags[min(key, flag["alias"], key=len)] = args
    options = [
        (code.split()[0] + " " + flags[code.split()[0]], note, code) for code, note in rows(CHARTS, lang)
    ]
    kinds = []
    for item in spec["x-score-kinds"]:
        spellings = [item["value"], *item.get("aliases", [])]
        kind = next((s for s in spellings if s in CHAT_RANKS), None)
        if kind:
            kinds.append((kind, item["label"], ""))
    result = []
    for section in ("best", "lists", "scores", "songs", "social", "tools", "account"):
        title, items = GROUPS[section]
        if section == "best":
            result.append(
                dict(
                    name="b50",
                    kind=section,
                    title=tr(title),
                    syntax="b50 [options]",
                    examples=["b50 -lv 13+ -diff mas -scr 100", "ab50 -ver prism+ -tp dx"],
                    notes=[label("chart_mode", lang)],
                    rows=kinds,
                )
            )
            result.append(
                dict(
                    name="filters",
                    kind=section,
                    title=label("filters", lang),
                    syntax="help filters",
                    filters=options,
                    examples=["b50 -lv 13+ -diff mas -scr 100", "b50 -ra 300 320 -pg 2"],
                    notes=[label("chart_mode", lang), label("exceptions", lang)],
                )
            )
            continue
        entries = {}
        for _key, sample, caption in [*items, *EXTRA.get(section, [])]:
            name = sample.split()[0]
            if name in entries:
                entries[name]["examples"].append(sample)
                continue
            syntax = SPECS.get(name, "")
            examples = [sample, *EXAMPLES.get(name, ())]
            notes = [tr(NOTES.get(name))]
            params = []
            for start, arg in re.findall(r"([<\[])(-?[a-z]+)", syntax):
                if arg == "-max":
                    arg = "max"
                if arg == "mode":
                    notes.append(label("progress_mode", lang))
                    params[0:0] = [(flag, note, "") for flag, note in rows(PROGRESS, lang)]
                    continue
                desc = tr(PARAMETERS.get(arg))
                if arg == "options":
                    desc = label("filters", lang) + " · b50"
                params.append((arg, desc, VALUES.get(arg, ""), start == "<"))
            if name == "rank":
                examples.insert(0, "rank")
            if name == "fix-rcd":
                examples = []

            entries[name] = dict(
                name=name,
                kind=section,
                title=tr(caption),
                syntax=(name + " " + syntax).strip(),
                private=name in {"fr", "friends", "export", "profile", "settings", "sync", "bind"},
                platform="LINE" if name == "menu" else "",
                examples=examples,
                notes=list(filter(None, notes)),
                rows=params,
            )
        result.extend(entries.values())
    result.append(dict(name="LINE", title=label("location", lang), notes=[label("location_hint", lang)]))
    return result
