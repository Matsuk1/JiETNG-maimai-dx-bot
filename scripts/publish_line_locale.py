"""Stage and activate one locale at a time, keeping prior menus available for rollback."""

import argparse
import json
import os
import re
import sys
from pathlib import Path

import requests
import setup_rich_menu as menu
from PIL import Image

PAGES = ("start", *menu.SWITCH_PAGES)


def call(method, path, payload=None):
    response = requests.request(
        method,
        menu.LINE_API + path,
        headers={"Authorization": "Bearer " + os.environ["LINE_ACCESS_TOKEN"]},
        json=payload,
        timeout=25,
    )
    if not response.ok:
        raise RuntimeError(
            f"LINE returned {response.status_code} for {path.split('/')[1]}: {response.json().get('message', '')[:110]}"
        )
    return response.json() if response.content else {}


def aliases():
    return {
        item["richMenuAliasId"]: item["richMenuId"] for item in call("GET", "/richmenu/alias/list")["aliases"]
    }


def stage(language, state, pages=PAGES):
    payloads = {}
    for page in pages:
        path = menu.image_path(language, page)
        with Image.open(path) as image:
            assert image.size == menu.PAGE_SIZE[page]
            image.verify()
        payloads[page] = menu.menu_payload(language, page, os.environ["LIFF_ID"])
        call("POST", "/richmenu/validate", payloads[page])
    print("Validated", language, len(payloads))
    current = aliases()
    if not state.exists():
        previous = {page: current.get(menu.alias_id(language, page)) for page in pages}
        state.write_text(json.dumps(dict(previous=previous, menus={})))
    data = json.loads(state.read_text())
    for page in pages:
        if page not in data["menus"]:
            data["menus"][page] = menu.create_menu(
                os.environ["LINE_ACCESS_TOKEN"],
                language,
                page,
                payloads[page],
                menu.image_path(language, page),
            )
            state.write_text(json.dumps(data, indent=2))
        doc = call("GET", "/richmenu/" + data["menus"][page])
        assert doc["areas"] == payloads[page]["areas"] and doc["size"] == payloads[page]["size"]


def activate(language, state, pages=PAGES):
    data = json.loads(state.read_text())
    current = aliases()
    for page in pages:
        alias = menu.alias_id(language, page)
        if current.get(alias) not in (data["previous"][page], data["menus"][page]):
            raise RuntimeError("Menu changed since staging")
    for page in pages:
        alias = menu.alias_id(language, page)
        target = data["menus"][page]
        if current.get(alias) == target:
            continue
        if alias in current:
            call("POST", "/richmenu/alias/" + alias, dict(richMenuId=target))
        else:
            call("POST", "/richmenu/alias", dict(richMenuAliasId=alias, richMenuId=target))
    after = aliases()
    assert all(after[menu.alias_id(language, page)] == data["menus"][page] for page in pages)
    print("Aliases verified", language, len(pages))


def link(language, state, verify):
    data = json.loads(state.read_text())
    active = aliases()
    entries = json.load(sys.stdin)
    for page in ("start", "main"):
        ids = entries[page]
        if not ids:
            continue
        target = data["menus"][page]
        assert active[menu.alias_id(language, page)] == target
        assert all(re.fullmatch("U[0-9a-f]{32}", uid) for uid in ids)
        if verify:
            matches = unavailable = 0
            for uid in ids[:5]:
                try:
                    matches += int(call("GET", "/user/" + uid + "/richmenu")["richMenuId"] == target)
                except RuntimeError:
                    unavailable += 1
            print(page, "sample", min(5, len(ids)), "matched", matches, "unavailable", unavailable)
        else:
            for offset in range(0, len(ids), 400):
                call(
                    "POST", "/richmenu/bulk/link", dict(richMenuId=target, userIds=ids[offset : offset + 400])
                )
            print(page, "accepted", len(ids))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("language", choices=menu.LANGUAGES)
    parser.add_argument("operation", choices=["stage", "activate", "link", "verify"])
    parser.add_argument(
        "--page", choices=PAGES, help="Stage or activate just one menu page in a separate state file"
    )
    args = parser.parse_args()
    pages = (args.page,) if args.page else PAGES
    if args.page and args.operation not in ("stage", "activate"):
        parser.error("--page only supports stage and activate")
    state = Path("private") / f"menus-{args.language}.json"
    if args.page:
        state = state.with_name(f"menus-{args.language}-{args.page}.json")
    if args.operation == "stage":
        stage(args.language, state, pages)
    elif args.operation == "activate":
        activate(args.language, state, pages)
    else:
        link(args.language, state, args.operation == "verify")
