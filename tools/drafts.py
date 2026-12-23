#!/usr/bin/env python3
"""
The verification queue: object drafts, and moving finished ones into the game.

    python3 drafts.py new zeitung-zeitschrift-illustrierte --tier 1
    python3 drafts.py list
    python3 drafts.py promote zeitung

A draft lives in data/drafts/ and never enters the build. It already holds what
the machine knows from the snapshot: the lexicon key, the link, the German name,
AWM's tip and the destinations the snapshot sees today. It does not hold what only
a person can know: where the object goes in the game and what to tell the player.

The honest limit: this script does not replace reading the source. The gate checks
the claim of verification (verified_by and verified_on), not the reading itself —
setting a date without opening the page is technically possible. The point is
that a person signs the claim.
"""

import argparse, datetime, importlib.util, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DRAFTS = os.path.join(REPO, "data", "drafts")
ITEMS = os.path.join(REPO, "data", "items")

spec = importlib.util.spec_from_file_location("build_data", os.path.join(HERE, "build_data.py"))
bd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bd)

TODO = [
    "open source.url and read the whole entry",
    "fill in destinations in every variant — these are the game's destinations, not AWM's",
    "write explanation: why it goes there, in every language",
    "fill in labels in every language",
    "set source.verified_by and source.verified_on",
    "promote: python3 tools/drafts.py promote <id>",
]


def texts(german=""):
    """A text in every language of the game, empty except for the German."""
    return {lang: german if lang == bd.REFERENCE else "" for lang in bd.languages(REPO)}


def snapshot_index():
    path, data = bd.newest_snapshot(REPO)
    if data is None:
        sys.exit("no lexicon snapshot in data/verified/")
    return path, {e["key"]: e for e in data["entries"]}


def law_source(reference, url):
    return {"authority": "law", "reference": reference, "url": url,
            "verified_by": "", "verified_on": ""}


def write_draft(item_id, draft, force):
    os.makedirs(DRAFTS, exist_ok=True)
    dest = os.path.join(DRAFTS, item_id + ".json")
    if os.path.exists(dest) and not force:
        sys.exit("%s already exists — --force if it really must be overwritten" % dest)
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(draft, f, ensure_ascii=False, indent=2)
    return dest


def cmd_new_law(a):
    """A draft for an object the lexicon does not have: the shop take-back rests
    on federal law, not on AWM."""
    draft = {
        "_todo": TODO,
        "_hint": "the source is a legal norm; the AWM lexicon has no such entry",
        "id": a.id,
        "tier": a.tier,
        "attrs": a.attrs.split(",") if a.attrs else [],
        "labels": texts(a.term),
        "source": law_source(a.reference, a.url),
        "variants": [
            {"id": "standard", "kind": "simple",
             "labels": texts(), "destinations": []}
        ],
        "explanation": texts(),
    }
    write_draft(a.id, draft, a.force)
    print("draft: data/drafts/%s.json   (%s, %s)" % (a.id, a.term, a.reference))
    return 0


def cmd_new(a):
    path, index = snapshot_index()
    entry = index.get(a.key)
    if entry is None:
        near = [k for k in index if a.key.split("-")[0] in k][:8]
        sys.exit("key %s is not in %s%s" % (a.key, os.path.basename(path),
                                          ("\n  similar: " + ", ".join(near)) if near else ""))
    item_id = a.id or entry["key"].split("-")[0]
    draft = {
        "_todo": TODO,
        "_awm_term": entry["term"],
        "_awm_tip": entry.get("tip"),
        "_awm_notes": entry.get("notes") or {},
        "id": item_id,
        "tier": a.tier,
        "attrs": a.attrs.split(",") if a.attrs else [],
        "labels": texts(entry["term"]),
        "source": {
            "authority": "awm",
            "key": entry["key"],
            "url": entry.get("detail_url") or bd.load_json(path)["source"],
            "destinations_at_verification": entry["destinations"],
            "verified_by": "",
            "verified_on": "",
        },
        "variants": [
            {"id": "standard", "kind": "simple",
             "labels": texts(), "destinations": []}
        ],
        "explanation": texts(),
    }
    if a.law:
        draft["sources"] = [law_source(a.law, a.law_url or "")]
        draft["_hint"] = ("this object has two sources: the AWM entry and the legal norm "
                          "for the shop take-back — both must be signed")
    write_draft(item_id, draft, a.force)
    print("draft: data/drafts/%s.json   (%s)" % (item_id, entry["term"]))
    return 0


def missing_bits(raw):
    out = []
    src = raw.get("source") or {}
    if not src.get("verified_on"):
        out.append("not verified")
    if not src.get("verified_by"):
        out.append("no signature")
    for i, v in enumerate(raw.get("variants") or []):
        if v.get("kind") == "composite":
            for j, part in enumerate(v.get("parts") or []):
                if not part.get("destinations"):
                    out.append("variant %d, part %d has no destination" % (i, j))
        elif not v.get("destinations"):
            out.append("variant %d has no destination" % i)
    if not (raw.get("explanation") or {}).get("de"):
        out.append("no explanation")
    return out


# AWM destination -> game container. Unambiguous pairs only: the Wertstoffhof and
# the Wertstoffinsel hold several containers each, and which one is right is
# for a person to decide, not a table.
UNAMBIGUOUS = {
    "restmuell": "restmuell",
    "papier": "papier",
    "bio": "bio",
    "altkleider": "altkleider",
    "sperrmuell": "sperrmuell",
    "problemabfall": "giftmobil",
}
AMBIGUOUS = {"wertstoffinsel", "wertstoffhof", "wertstoffmobil", "halle2",
             "weiternutzen", "containerdienst", "entsorgungspark"}


def cmd_propose(a):
    """Fill in the obvious destinations. This is the machine's proposal, not a
    verification: a person still signs it after reading the page."""
    names = ([a.id + ".json"] if a.id else
             sorted(f for f in os.listdir(DRAFTS) if f.endswith(".json")))
    touched, needs_human = 0, []
    for name in names:
        path = os.path.join(DRAFTS, name)
        raw = bd.load_json(path)
        src = raw.get("source") or {}
        awm = src.get("destinations_at_verification") or []
        mapped = [UNAMBIGUOUS[d] for d in awm if d in UNAMBIGUOUS]
        skipped = [d for d in awm if d not in UNAMBIGUOUS]
        variants = raw.get("variants") or []
        empty = [v for v in variants if v.get("kind") == "simple" and not v.get("destinations")]
        if not mapped or not empty:
            needs_human.append((name[:-5], "no unambiguous destination" if not mapped
                                else "destinations already filled in"))
            continue
        for v in empty:
            v["destinations"] = list(mapped)
        raw["_destinations_proposed"] = (
            "filled in by machine from the snapshot; confirm by opening source.url"
            + ("; not mapped: " + ", ".join(skipped) if skipped else ""))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
        touched += 1
    print("destinations proposed: %d" % touched)
    if needs_human:
        print("for a person to decide (%d):" % len(needs_human))
        for name, why in needs_human:
            print("   %-24s %s" % (name, why))
    return 0


def cmd_list(a):
    if not os.path.isdir(DRAFTS):
        print("no drafts")
        return 0
    names = sorted(f for f in os.listdir(DRAFTS) if f.endswith(".json"))
    if not names:
        print("no drafts")
        return 0
    ready = 0
    print("%-22s %-6s %s" % ("object", "tier", "what is missing"))
    for name in names:
        raw = bd.load_json(os.path.join(DRAFTS, name))
        gaps = missing_bits(raw)
        if not gaps:
            ready += 1
        print("%-22s %-6s %s" % (name[:-5], raw.get("tier", "?"),
                                 ", ".join(gaps) if gaps else "ready to promote"))
    print("\n%d in all, %d ready" % (len(names), ready))
    return 0


def cmd_promote(a):
    src = os.path.join(DRAFTS, a.id + ".json")
    if not os.path.exists(src):
        sys.exit("no %s" % src)
    raw = bd.load_json(src)
    places, containers, fatal = bd.load_places(REPO)
    if fatal:
        sys.exit("\n".join(fatal))
    _, index = snapshot_index()
    today = datetime.date.today()
    problems = bd.check_item(raw, a.id, containers, index, today, today, bd.languages(REPO))
    if problems:
        print("not promoting, the object fails the check:")
        for p in problems:
            print("  ", p)
        return 1
    os.makedirs(ITEMS, exist_ok=True)
    shutil.move(src, os.path.join(ITEMS, a.id + ".json"))
    print("promoted: data/items/%s.json" % a.id)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new", help="create a draft from a lexicon entry")
    n.add_argument("key", help="the entry's key in the snapshot")
    n.add_argument("--tier", type=int, required=True)
    n.add_argument("--id", default=None, help="the object's id in the game")
    n.add_argument("--attrs", default="", help="borderline,examine,separable")
    n.add_argument("--law", default=None, help="add a second source: a legal norm")
    n.add_argument("--law-url", default=None, dest="law_url")
    n.add_argument("--force", action="store_true")
    n.set_defaults(func=cmd_new)

    nl = sub.add_parser("new-law", help="a draft for an object the lexicon does not have")
    nl.add_argument("--id", required=True)
    nl.add_argument("--tier", type=int, required=True)
    nl.add_argument("--term", required=True, help="the German name")
    nl.add_argument("--reference", required=True, help="the norm: VerpackDG § 46 or similar")
    nl.add_argument("--url", required=True)
    nl.add_argument("--attrs", default="")
    nl.add_argument("--force", action="store_true")
    nl.set_defaults(func=cmd_new_law)

    l = sub.add_parser("list", help="show the queue")
    l.set_defaults(func=cmd_list)

    pr = sub.add_parser("propose", help="fill in the obvious destinations from the snapshot")
    pr.add_argument("--id", default=None, help="one object only")
    pr.set_defaults(func=cmd_propose)

    p = sub.add_parser("promote", help="move a finished draft into data/items/")
    p.add_argument("id")
    p.set_defaults(func=cmd_promote)

    a = ap.parse_args()
    sys.exit(a.func(a) or 0)


if __name__ == "__main__":
    main()
