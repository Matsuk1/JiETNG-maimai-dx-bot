"""Migrate legacy custom backgrounds on the shared volume. Dry run by default."""

import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from modules.config_loader import BG_DIR
from modules.dbpool_manager import database_cursor


def migrate(apply=False, archive=None):
    root = Path(BG_DIR)
    counts = Counter()
    with database_cursor(write=apply) as (_, cur):
        cur.execute("SELECT user_id,account_id FROM accounts")
        owners = dict(cur.fetchall())
        slots = {
            f"jietnguser_{uid}{tail}.webp": (uid, f"jietnguser_{aid}{tail}.webp")
            for uid, aid in owners.items()
            for tail in ("", "_2")
        }
        canonical = {new for _, new in slots.values()}
        changes = {}
        for path in root.glob("jietnguser_*"):
            if path.name in canonical:
                counts["canonical"] += 1
                continue
            if path.name not in slots or path.is_symlink() or not path.is_file():
                counts["unmatched"] += 1
                continue
            uid, name = slots[path.name]
            dest = root / name
            if dest.is_symlink() or (dest.exists() and not same(path, dest)):
                counts["conflict"] += 1
                continue
            counts["matched"] += 1
            changes[path.name] = (uid, name)
        cur.execute(
            "SELECT user_id,JSON_EXTRACT(data,'$.bg_files') FROM users "
            "WHERE JSON_LENGTH(JSON_EXTRACT(data,'$.bg_files'))>0" + (" FOR UPDATE" if apply else "")
        )
        updates = {}
        originals = {}
        for uid, raw in cur.fetchall():
            selected = json.loads(raw)
            if not isinstance(selected, list):
                continue
            for name in selected:
                if name in changes and changes[name][0] != uid:
                    counts["foreign_reference"] += 1
            updated = [changes[name][1] if name in changes else name for name in selected]
            if updated != selected:
                originals[uid] = selected
                updates[uid] = updated
        counts["selections"] = len(updates)
        print(dict(counts), flush=True)
        if not apply:
            return
        if counts["conflict"] or counts["foreign_reference"] or not archive:
            raise RuntimeError("Resolve conflicts and specify a private rollback folder first")
        archive = Path(archive).resolve()
        if archive.is_relative_to(root.resolve()) or archive.is_relative_to(Path("assets").resolve()):
            raise ValueError("Archive must be outside the static tree")
        archive.mkdir(mode=0o700, parents=True, exist_ok=True)
        if changes:
            with (archive / "selections.json").open("x", encoding="utf-8") as manifest:
                json.dump({"before": originals, "after": updates, "files": changes}, manifest)
        for old, (_, new) in changes.items():
            src, dest = root / old, root / new
            if not dest.exists():
                os.link(src, dest)
            if not same(src, dest):
                raise RuntimeError("Conflict")
            backup = archive / old
            if not backup.exists():
                with backup.open("xb") as fp:
                    fp.write(src.read_bytes())
            if not same(src, backup):
                raise RuntimeError("Backup mismatch")
        for uid, selected in updates.items():
            cur.execute(
                "UPDATE users SET data=JSON_SET(data,'$.bg_files',CAST(%s AS JSON)) WHERE user_id=%s",
                (json.dumps(selected), uid),
            )
    for old, (_, new) in changes.items():
        if same(root / old, root / new) and same(root / old, archive / old):
            (root / old).unlink()
    print("verified", len(changes))


def same(left, right):
    return hashlib.sha256(left.read_bytes()).digest() == hashlib.sha256(right.read_bytes()).digest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive")
    args = parser.parse_args()
    migrate(bool(args.archive), args.archive)
