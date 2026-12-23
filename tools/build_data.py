#!/usr/bin/env python3
"""
Builds the game content: checks the authored layer and writes dist/content.json.

    python3 build_data.py                 # build for today's date
    python3 build_data.py --date 2027-01-15   # build as if the switch had come
    python3 build_data.py --check         # only check, write nothing

Standard library only.

The point of this step is R15. No object enters the game without a mark of
manual verification against its source, or whose source has disappeared, or whose
source's destinations have changed since verification. Such an object is not
“fixed automatically” — it is excluded from the build and listed in the report,
so that a person opens the AWM page and looks.

Exit code: 0 — all clean, 1 — something excluded or there are warnings,
2 — the build is impossible (no place data or no lexicon snapshot).
"""

import argparse, datetime, json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

REFERENCE = "de"   # every other language is translated from it
ATTRS = {"borderline", "examine", "separable"}
# awm  — an Abfalllexikon entry, checked against the snapshot;
# page — a separate AWM page that the lexicon does not have (for example, the
#        containers at the island, or the 2027 switch);
# law  — a norm of federal law, unrelated to AWM.
AUTHORITIES = {"awm", "page", "law"}
FUTURE_PROBE = "2027-01-01"   # the date on which the switch to the Gelbe Tonne is checked
ID = re.compile(r"^[a-z0-9][a-z0-9_]*$")


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def languages(repo):
    """The languages of the game: one per file in data/i18n/, German first.

    The interface and the content take their languages from the same place. If the
    list were written here as well, a new interface file would give a menu in the
    new language over objects in German, and the build would call that clean.
    """
    d = os.path.join(repo, "data", "i18n")
    found = {f[:-5] for f in os.listdir(d) if f.endswith(".json")} if os.path.isdir(d) else set()
    return (REFERENCE,) + tuple(sorted(found - {REFERENCE}))


def iso(value):
    return datetime.date.fromisoformat(value)


def in_window(item, date):
    """Whether an object with from/until fields is in effect on date. until is exclusive."""
    f, u = item.get("from"), item.get("until")
    if f and date < iso(f):
        return False
    if u and date >= iso(u):
        return False
    return True


def newest_snapshot(repo):
    d = os.path.join(repo, "data", "verified")
    if not os.path.isdir(d):
        return None, None
    files = sorted(f for f in os.listdir(d) if f.startswith("lexikon-") and f.endswith(".json"))
    if not files:
        return None, None
    path = os.path.join(d, files[-1])
    return path, load_json(path)


def load_places(repo):
    """-> (places, every container as id -> description, list of fatal errors)"""
    path = os.path.join(repo, "data", "places.json")
    if not os.path.exists(path):
        return None, {}, ["no data/places.json"]
    try:
        data = load_json(path)
    except ValueError as ex:
        return None, {}, ["data/places.json does not parse: %s" % ex]

    places, containers, fatal = data.get("places"), {}, []
    if not isinstance(places, list) or not places:
        return None, {}, ["data/places.json: places must be a non-empty list"]
    # The rungs of the ladder (U6). A tier is not a position in the file but data:
    # it is what the engine builds the unlocking order from. So every rung holds
    # exactly one place (R6: they open one at a time) and the rungs run without
    # gaps from the first — or the player would jump from tier 2 to tier 4 unexplained.
    tiers = {}
    for p in places:
        tier = p.get("tier")
        if not isinstance(tier, int) or isinstance(tier, bool) or tier < 1:
            fatal.append("%s: tier must be an integer from 1" % (p.get("id"),))
        elif tier in tiers:
            fatal.append("tier %d is taken twice: %s and %s — one place per rung"
                         % (tier, tiers[tier], p.get("id")))
        else:
            tiers[tier] = p.get("id")
    if tiers and sorted(tiers) != list(range(1, len(tiers) + 1)):
        fatal.append("the tiers have gaps: %s — the ladder rises one rung at a time"
                     % ", ".join(str(t) for t in sorted(tiers)))
    for p in places:
        pid = p.get("id")
        if not isinstance(pid, str) or not ID.match(pid):
            fatal.append("a place without a valid id: %r" % (pid,))
            continue
        for c in p.get("containers") or []:
            cid = c.get("id")
            if not isinstance(cid, str) or not ID.match(cid):
                fatal.append("%s: a container without a valid id: %r" % (pid, cid))
                continue
            if cid in containers:
                fatal.append("container %s is declared twice" % cid)
                continue
            containers[cid] = dict(c, place=pid)
    return places, containers, fatal


PLACEHOLDER = re.compile(r"\{(\w+)\}")


def load_i18n(repo):
    """Interface strings: data/i18n/<language>.json. -> (language dictionary, fatal errors)

    The reference is German: it is written first and it is longer. A third language
    is added with no code change (R21), but only complete: a key missing from one of
    the files is a screen where the player would see an id instead of a word, and
    the build does not let it through. The file also makes the language required of
    the content — see languages().
    """
    d = os.path.join(repo, "data", "i18n")
    if not os.path.isdir(d):
        return {}, ["no data/i18n/ — there are no interface strings"]
    bundle, fatal = {}, []
    for name in sorted(os.listdir(d)):
        if not name.endswith(".json"):
            continue
        try:
            bundle[name[:-5]] = load_json(os.path.join(d, name))
        except ValueError as ex:
            fatal.append("data/i18n/%s does not parse: %s" % (name, ex))
    if "de" not in bundle:
        fatal.append("no data/i18n/de.json — the reference language")
        return bundle, fatal
    ref = bundle["de"]
    for lang, strings in bundle.items():
        for key in sorted(set(ref) - set(strings)):
            fatal.append("data/i18n/%s.json: no key %s" % (lang, key))
        for key in sorted(set(strings) - set(ref)):
            fatal.append("data/i18n/%s.json: extra key %s that de does not have" % (lang, key))
        for key in set(ref) & set(strings):
            a, b = set(PLACEHOLDER.findall(str(ref[key]))), set(PLACEHOLDER.findall(str(strings[key])))
            if a != b:
                fatal.append("data/i18n/%s.json: %s — placeholders {%s}, but in de {%s}"
                             % (lang, key, ",".join(sorted(b)), ",".join(sorted(a))))
            if not str(strings[key]).strip():
                fatal.append("data/i18n/%s.json: %s is empty" % (lang, key))
    return bundle, fatal


def version_of(paths):
    """A fingerprint of the engine and the pictures: any file changes, the version changes."""
    import hashlib
    h = hashlib.sha1()
    for p in paths:
        h.update(p.encode("utf-8"))
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:10]


RELEASE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def read_release(repo):
    """The release number from the VERSION file: (number, None) or (None, what is wrong).

    The player sees it on the title screen. How to raise it: docs/RELEASING.md.
    The build fingerprint (version_of) is something else: it changes with any file
    and serves the cache, while the release number is changed by a person when publishing.
    """
    path = os.path.join(repo, "VERSION")
    if not os.path.exists(path):
        return None, "VERSION: no file — it holds the release number, e.g. 1.0.0"
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    if not RELEASE.match(text):
        return None, "VERSION: %r — needs a number of the form MAJOR.MINOR.PATCH, e.g. 1.0.0" % text
    return text, None


def release_key(text):
    """1.10.0 is above 1.9.0: numbers are compared, not strings."""
    return tuple(int(n) for n in RELEASE.match(text).groups())


IMPORT = re.compile(r"""((?:from|import)\s*\(?\s*['"])(\./[\w./-]+\.js)(['"])""")
ASSET = re.compile(r"""((?:src|href)=")((?:js|css)/[\w./-]+\.(?:js|css))(")""")


def stamp(text, version):
    """A version tag on every address of a module, stylesheet and script.

    A browser on the site may keep old copies of modules. After an update that
    gives a new main.js with an old fall.js — the game breaks as if the code
    were wrong. With the tag every version has its own address and they cannot mix.
    """
    text = IMPORT.sub(lambda m: m.group(1) + m.group(2) + "?v=" + version + m.group(3), text)
    # The cache name in sw.js: a new version is a new worker with its own cache.
    text = text.replace("__BUILD__", version)
    return ASSET.sub(lambda m: m.group(1) + m.group(2) + "?v=" + version + m.group(3), text)


def png_size(path):
    """Width and height from the PNG header — the build needs nothing more."""
    import struct
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return list(struct.unpack(">II", head[16:24]))


def list_art(repo):
    """Every picture of the game: game/art/<kind>/<name>.png, each with its size.
    The game needs the list so as not to request files that do not exist, and the
    size to lay a picture out on screen before it has loaded."""
    base = os.path.join(repo, "game", "art")
    out = {}
    if os.path.isdir(base):
        for kind in sorted(os.listdir(base)):
            d = os.path.join(base, kind)
            if os.path.isdir(d):
                for f in sorted(os.listdir(d)):
                    if f.endswith(".png"):
                        size = png_size(os.path.join(d, f))
                        if size:
                            out["%s/%s" % (kind, f)] = size
    return out


def signed(sources):
    return bool(sources) and all((s.get("verified_by") or "").strip() for s in sources)


def check_window(w, where, problems):
    try:
        f = iso(w["from"]) if w.get("from") else None
        u = iso(w["until"]) if w.get("until") else None
    except (ValueError, TypeError) as ex:
        problems.append("%s: invalid date: %s" % (where, ex))
        return
    if f and u and f >= u:
        problems.append("%s: from %s is not before until %s" % (where, f, u))


def load_finale(repo, langs=None):
    """The tree (R7). A route is its own dimension of the data: each has either a
    window of dates, or all year, or a mark that it is not allowed. The finale must
    be playable all year — so at least one route is open all year."""
    langs = langs or languages(repo)
    path = os.path.join(repo, "data", "finale", "christbaum.json")
    if not os.path.exists(path):
        return None, []
    try:
        data = load_json(path)
    except ValueError as ex:
        return None, ["data/finale/christbaum.json does not parse: %s" % ex]
    problems = []
    routes = data.get("routes") or []
    if not routes:
        problems.append("finale: no routes")
    for r in routes:
        where = "finale, route %s" % r.get("id")
        kinds = [k for k in ("year_round", "windows", "illegal") if r.get(k)]
        if len(kinds) != 1:
            problems.append("%s: needs exactly one of year_round, windows, illegal" % where)
        for i, w in enumerate(r.get("windows") or []):
            check_window(w, "%s, window %d" % (where, i), problems)
        check_text_map(r.get("labels"), where + " labels", problems, langs)
        check_text_map(r.get("rule"), where + " rule", problems, langs)
    if not any(r.get("year_round") for r in routes):
        problems.append("finale: no all-year route — in July the tree would have nowhere to go")
    for d in data.get("decorations") or []:
        check_text_map(d.get("labels"), "finale, decoration %s" % d.get("id"), problems, langs)
    check_text_map(data.get("strip_reason"), "finale strip_reason", problems, langs)
    for scene in data.get("scenes") or []:
        try:
            day = iso(scene)
        except ValueError:
            problems.append("finale: scene %r is not a date" % scene)
            continue
        legal = [r for r in routes if not r.get("illegal") and (r.get("year_round") or any(
            in_window(w, day) for w in r.get("windows") or []))]
        if not legal:
            problems.append("finale: in scene %s no legal route is open" % scene)
    data = {k: v for k, v in data.items() if not k.startswith("_")}
    return data, problems


def load_notices(repo, date, langs=None):
    langs = langs or languages(repo)
    path = os.path.join(repo, "data", "notices.json")
    if not os.path.exists(path):
        return None, []
    try:
        data = load_json(path)
    except ValueError as ex:
        return None, ["data/notices.json does not parse: %s" % ex]
    problems = []
    for group in ("intro", "notices"):
        for i, n in enumerate(data.get(group) or []):
            check_window(n, "%s[%d]" % (group, i), problems)
            check_text_map(n.get("text"), "%s[%d] text" % (group, i), problems, langs)
    # The intro must not outlive the rules it describes (R20): on any date
    # exactly one edition of it is in effect.
    for probe in (date, iso(FUTURE_PROBE)):
        live = [n for n in data.get("intro") or [] if in_window(n, probe)]
        if len(live) != 1:
            problems.append("intro: on %s, %d editions are in effect; exactly one is needed" % (probe, len(live)))
    data = {k: v for k, v in data.items() if not k.startswith("_") or k == "_source"}
    return data, problems


def normalise_destinations(raw):
    """Brings 'papier' and {'id': 'papier', 'until': ...} to one form."""
    out = []
    for d in raw:
        if isinstance(d, str):
            out.append({"id": d})
        elif isinstance(d, dict) and isinstance(d.get("id"), str):
            out.append(dict(d))
        else:
            return None
    return out


def check_text_map(value, where, problems, langs):
    if not isinstance(value, dict):
        problems.append("%s: expected an object with the languages %s" % (where, ", ".join(langs)))
        return
    for lang in langs:
        text = value.get(lang)
        if not isinstance(text, str) or not text.strip():
            problems.append("%s: no text in language %s" % (where, lang))


def check_destinations(raw, where, containers, date, problems):
    dests = normalise_destinations(raw) if isinstance(raw, list) else None
    if not dests:
        problems.append("%s: destinations must be a non-empty list" % where)
        return []
    live = 0
    for d in dests:
        cid = d["id"]
        container = containers.get(cid)
        if container is None:
            problems.append("%s: destination %s is not declared in any place" % (where, cid))
            continue
        try:
            if in_window(d, date) and in_window(container, date):
                live += 1
        except ValueError as ex:
            problems.append("%s: invalid date on destination %s: %s" % (where, cid, ex))
    if dests and live == 0 and not problems:
        problems.append("%s: no destination is in effect on the build date" % where)
    return dests


def check_optional_text_map(value, where, problems, langs):
    """An optional text: empty is fine, but once started, fill it in every language.

    An empty object counts as absent: the form and the drafts create
    one with every language empty up front, and holding such a text to account would
    demand filling in what was decided to be left empty.
    """
    if value is None:
        return
    if isinstance(value, dict) and not any((v or "").strip() for v in value.values()):
        return
    check_text_map(value, where, problems, langs)


def check_variant(v, where, containers, date, problems, langs, named=True):
    kind = v.get("kind")
    # A variant's name tells versions of an object apart. With one version there is
    # nothing to tell apart: on the card it would just repeat the object's name.
    if named:
        check_text_map(v.get("labels"), where + " labels", problems, langs)
    else:
        check_optional_text_map(v.get("labels"), where + " labels", problems, langs)
    check_optional_text_map(v.get("explanation"), where + " explanation", problems, langs)
    if kind == "simple":
        if "parts" in v:
            problems.append("%s: a simple variant cannot have parts" % where)
        check_destinations(v.get("destinations"), where, containers, date, problems)
    elif kind == "composite":
        if "destinations" in v:
            problems.append("%s: a composite variant keeps its destinations in its parts, not in the variant itself" % where)
        parts = v.get("parts")
        if not isinstance(parts, list) or len(parts) < 2:
            problems.append("%s: a composite variant must have at least two parts" % where)
            return
        seen = set()
        for i, part in enumerate(parts):
            pw = "%s.parts[%d]" % (where, i)
            pid = part.get("id")
            if not isinstance(pid, str) or not ID.match(pid):
                problems.append("%s: invalid part id: %r" % (pw, pid))
            elif pid in seen:
                problems.append("%s: part id %s is repeated" % (pw, pid))
            else:
                seen.add(pid)
            if "variants" in part or "parts" in part:
                problems.append("%s: nesting is forbidden — a part can have "
                                "neither variants nor parts (R14). An object that needs "
                                "two levels is created as two objects" % pw)
            check_text_map(part.get("labels"), pw + " labels", problems, langs)
            check_optional_text_map(part.get("explanation"), pw + " explanation", problems, langs)
            check_destinations(part.get("destinations"), pw, containers, date, problems)
    else:
        problems.append("%s: kind must be simple or composite, not %r" % (where, kind))


def check_source(source, snapshot_index, today, problems, where="source", require_signature=True):
    if not isinstance(source, dict):
        problems.append("no %s block" % where)
        return
    authority = source.get("authority")
    if authority not in AUTHORITIES:
        problems.append("%s.authority must be awm or law, not %r" % (where, authority))
    if not isinstance(source.get("url"), str) or not source["url"].startswith("http"):
        problems.append("%s.url is missing or does not look like a link" % where)
    if require_signature and (not isinstance(source.get("verified_by"), str)
                              or not source["verified_by"].strip()):
        problems.append("%s.verified_by is empty — nobody has verified the object" % where)

    if not require_signature:
        return

    raw_date = source.get("verified_on")
    if not isinstance(raw_date, str) or not raw_date:
        problems.append("no %s.verified_on — the object was not verified by hand (R15)" % where)
    else:
        try:
            when = iso(raw_date)
        except ValueError:
            problems.append("%s.verified_on is not a date in the form YYYY-MM-DD: %r" % (where, raw_date))
        else:
            if when > today:
                problems.append("%s.verified_on is in the future: %s" % (where, raw_date))

    if authority in ("law", "page"):
        what = "the legal norm" if authority == "law" else "the page title"
        if not isinstance(source.get("reference"), str) or not source["reference"].strip():
            problems.append("authority=%s needs %s.reference with %s" % (authority, where, what))
        if source.get("key"):
            problems.append("for authority=%s the field %s.key is superfluous: this source is not in "
                            "the lexicon" % (authority, where))
        return

    key = source.get("key")
    if not isinstance(key, str) or not key:
        problems.append("no %s.key — nothing to check the lexicon snapshot against" % where)
        return
    entry = snapshot_index.get(key)
    if entry is None:
        problems.append("entry %s is not in the latest lexicon snapshot — the term disappeared or "
                        "was renamed, re-verification needed" % key)
        return
    declared = source.get("destinations_at_verification")
    if not isinstance(declared, list):
        problems.append("no %s.destinations_at_verification — nothing to compare with the snapshot" % where)
        return
    now, then = sorted(entry.get("destinations") or []), sorted(str(x) for x in declared)
    if now != then:
        problems.append("the source's destinations changed since verification: was [%s], "
                        "now [%s] — open %s and re-verify"
                        % (", ".join(then), ", ".join(now), source.get("url") or key))


def reachable_containers(places, tier, date):
    """The containers a player has at their tier: a place opens no earlier than
    its tier, and a destination in a place still closed cannot be answered."""
    out = {}
    for p in places or []:
        if not in_window(p, date) or (p.get("tier") or 1) > tier:
            continue
        for c in p.get("containers") or []:
            if in_window(c, date):
                out[c["id"]] = p["id"]
    return out


def check_item(raw, stem, containers, snapshot_index, date, today, langs,
               require_signature=True, places=None):
    problems = []
    item_id = raw.get("id")
    if not isinstance(item_id, str) or not ID.match(item_id):
        problems.append("invalid id: %r" % (item_id,))
    elif item_id != stem:
        problems.append("id %s does not match the file name %s.json" % (item_id, stem))

    tier = raw.get("tier")
    if not isinstance(tier, int) or not 1 <= tier <= 5:
        problems.append("tier must be a number from 1 to 5, not %r" % (tier,))

    attrs = raw.get("attrs", [])
    if not isinstance(attrs, list) or any(a not in ATTRS for a in attrs):
        problems.append("attrs may contain only %s" % ", ".join(sorted(ATTRS)))
        attrs = []

    check_text_map(raw.get("labels"), "labels", problems, langs)
    if require_signature:
        check_text_map(raw.get("explanation"), "explanation", problems, langs)
    check_source(raw.get("source"), snapshot_index, today, problems,
                 require_signature=require_signature)
    extra = raw.get("sources", [])
    if not isinstance(extra, list):
        problems.append("sources must be a list of additional sources")
    else:
        for i, src in enumerate(extra):
            check_source(src, snapshot_index, today, problems, "sources[%d]" % i,
                         require_signature=require_signature)

    variants = raw.get("variants")
    if not isinstance(variants, list) or not variants:
        problems.append("variants must be a non-empty list")
        return problems

    seen = set()
    for i, v in enumerate(variants):
        where = "variants[%d]" % i
        vid = v.get("id")
        if not isinstance(vid, str) or not ID.match(vid):
            problems.append("%s: invalid variant id: %r" % (where, vid))
        elif vid in seen:
            problems.append("%s: variant id %s is repeated" % (where, vid))
        else:
            seen.add(vid)
        check_variant(v, where, containers, date, problems, langs, named=len(variants) > 1)

    if len(variants) > 1 and "examine" not in attrs:
        problems.append("the object has more than one variant but no examine attribute — "
                        "the player could not tell them apart (R4)")
    if any(v.get("kind") == "composite" for v in variants) and "separable" not in attrs:
        problems.append("there is a composite variant but no separable attribute (R5)")

    # An object whose destinations all lie in places still closed cannot be played:
    # the container it needs is simply not on the belt.
    if places is not None and isinstance(tier, int) and 1 <= tier <= 5:
        reachable = reachable_containers(places, tier, date)
        for i, v in enumerate(variants):
            for holder, where in ([(v, "variants[%d]" % i)] if v.get("kind") != "composite"
                                  else [(p, "variants[%d].parts[%d]" % (i, j))
                                        for j, p in enumerate(v.get("parts") or [])]):
                dests = normalise_destinations(holder.get("destinations") or []) or []
                live = [d["id"] for d in dests
                        if d["id"] in reachable and in_window(d, date)]
                if dests and not live:
                    problems.append(
                        "%s: at tier %d no destination is reachable — the place is not "
                        "open yet" % (where, tier))
    return problems


def build(repo, date, today=None, fixtures=False):
    today = today or datetime.date.today()
    langs = languages(repo)
    report = {"included": [], "excluded": [], "warnings": [], "fatal": []}

    places, containers, fatal = load_places(repo)
    report["fatal"].extend(fatal)
    try:
        marks = load_json(os.path.join(repo, "data", "places.json")).get("_source") or {}
        if not (marks.get("confirmed_by") or "").strip():
            report["warnings"].append(
                "data/places.json: nobody has confirmed the places and containers — "
                "open _source.url, check it and fill in _source.confirmed_by")
    except (OSError, ValueError):
        pass
    # Places and containers are on screen for the whole game: a missing name is
    # not one object less but a bin without a label, so it stops the build.
    for p in places or []:
        check_text_map(p.get("labels"), "place %s" % p.get("id"), report["fatal"], langs)
        for c in p.get("containers") or []:
            check_text_map(c.get("labels"), "container %s" % c.get("id"), report["fatal"], langs)
    snap_path, snapshot = newest_snapshot(repo)
    if snapshot is None:
        report["fatal"].append("no lexicon snapshot in data/verified/ — "
                               "first: python3 tools/awm_lexikon.py fetch --details")
    if report["fatal"]:
        return None, report
    report["snapshot"] = os.path.basename(snap_path)
    index = {e["key"]: e for e in snapshot.get("entries", [])}

    items_dir = os.path.join(repo, "data", "items")
    names = sorted(f for f in os.listdir(items_dir)
                   if f.endswith(".json") and not f.startswith("_")) if os.path.isdir(items_dir) else []

    items = []
    for name in names:
        stem = name[:-5]
        try:
            raw = load_json(os.path.join(items_dir, name))
        except ValueError as ex:
            report["excluded"].append((stem, ["the file does not parse as JSON: %s" % ex]))
            continue
        problems = check_item(raw, stem, containers, index, date, today, langs,
                              places=places)
        unverified = False
        if problems and fixtures:
            # A signed object that was later extended — the new source is not signed
            # yet. It does not go into a release, but a test build is exactly the
            # place for the unverified, and it must not vanish from the game.
            if not check_item(raw, stem, containers, index, date, today, langs,
                              require_signature=False, places=places):
                report["warnings"].append("%s: has an unsigned source — in the test build, will not go into a release" % stem)
                problems, unverified = [], True
        if problems:
            report["excluded"].append((stem, problems))
            continue
        # the same object on the switch date: not excluded, but warned about
        future = check_item(raw, stem, containers, index, iso(FUTURE_PROBE), today, langs,
                            places=places)
        for p in future:
            if p not in problems and "no destination is in effect" in p:
                report["warnings"].append("%s: after %s %s" % (stem, FUTURE_PROBE, p))
        raw = {k: v for k, v in raw.items() if not k.startswith("_")}
        if unverified:
            raw["unverified"] = True
        items.append(raw)
        report["included"].append(stem)

    if fixtures:
        drafts_dir = os.path.join(repo, "data", "drafts")
        names = sorted(f for f in os.listdir(drafts_dir)
                       if f.endswith(".json") and not f.startswith("_")) if os.path.isdir(drafts_dir) else []
        for name in names:
            stem = name[:-5]
            try:
                raw = load_json(os.path.join(drafts_dir, name))
            except ValueError:
                continue
            fill = (raw.get("labels") or {}).get("de") or stem
            named = len(raw.get("variants") or []) > 1
            for holder in [raw] + (list(raw.get("variants") or []) if named else []):
                labels = holder.setdefault("labels", {})
                for lang in langs:
                    if not (labels.get(lang) or "").strip():
                        labels[lang] = fill
            for holder in list(raw.get("variants") or []):
                for part in holder.get("parts") or []:
                    pl = part.setdefault("labels", {})
                    for lang in langs:
                        if not (pl.get(lang) or "").strip():
                            pl[lang] = part.get("id", fill)
            problems = check_item(raw, stem, containers, index, date, today, langs,
                                  require_signature=False, places=places)
            if problems:
                report["excluded"].append((stem + " (draft)", problems))
                continue
            raw = {k: v for k, v in raw.items() if not k.startswith("_")}
            raw["unverified"] = True
            items.append(raw)
            report["included"].append(stem + " (draft)")

    i18n, fatal = load_i18n(repo)
    report["fatal"].extend(fatal)

    # The finale and the notices are signed just like objects: unsigned, they
    # reach only the test build. Without them a release ends after the fifth
    # rung instead of showing dates nobody has checked.
    finale, problems = load_finale(repo, langs)
    if problems:
        report["excluded"].append(("finale", problems))
        finale = None
    elif finale is not None and not signed(finale.get("sources")):
        if fixtures:
            finale["unverified"] = True
            report["included"].append("finale (draft)")
        else:
            report["excluded"].append(("finale", ["nobody has signed the finale's sources"]))
            finale = None

    notices, problems = load_notices(repo, date, langs)
    if problems:
        report["excluded"].append(("notices", problems))
        notices = None
    elif notices is not None and not signed([notices.get("_source") or {}]) and not fixtures:
        report["excluded"].append(("notices", ["nobody has signed the notices' source"]))
        notices = None
    if notices is not None:
        notices.pop("_source", None)

    release, problem = read_release(repo)
    if problem:
        report["fatal"].append(problem)

    if report["fatal"]:
        return None, report

    content = {
        "release": release,
        "built": today.isoformat(),
        "source_snapshot": os.path.basename(snap_path),
        "fixture": bool(fixtures),
        "places": places,
        "items": items,
        "i18n": i18n,
        "finale": finale,
        "notices": notices,
        "art": list_art(repo),
    }
    return content, report


def print_report(report, date):
    if report["fatal"]:
        print("build impossible:")
        for f in report["fatal"]:
            print("  ", f)
        return 2
    print("build date: %s   snapshot: %s" % (date.isoformat(), report.get("snapshot")))
    print("objects in the build: %d" % len(report["included"]))
    if report["excluded"]:
        print("excluded: %d" % len(report["excluded"]))
        for stem, problems in report["excluded"]:
            print("  %s:" % stem)
            for p in problems:
                print("     %s" % p)
    if report["warnings"]:
        print("warnings:")
        for w in report["warnings"]:
            print("  ", w)
    if not report["excluded"] and not report["warnings"]:
        print("no remarks")
    return 1 if (report["excluded"] or report["warnings"]) else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", default=None, help="the date to build for (YYYY-MM-DD)")
    ap.add_argument("--check", action="store_true", help="only check, write nothing")
    ap.add_argument("--repo", default=REPO, help="the repository root")
    ap.add_argument("--fixtures", action="store_true",
                    help="add unsigned drafts — for engine development only, "
                         "publish.py will not publish such a build")
    a = ap.parse_args()

    date = iso(a.date) if a.date else datetime.date.today()
    content, report = build(a.repo, date, fixtures=a.fixtures)
    code = print_report(report, date)
    if content is None or a.check:
        return code

    out_dir = os.path.join(a.repo, "dist")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "content.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=2)
    print("written: %s" % os.path.relpath(out, a.repo))

    # dist is exactly what goes to the server: the engine next to the data, at the
    # same paths. Otherwise the game in development and the game on the domain
    # differ in small ways that only show in production.
    game = os.path.join(a.repo, "game")
    if os.path.isdir(game):
        files = []
        for base, _, names in os.walk(game):
            if os.sep + "test" in base:
                continue
            for name in names:
                if name.startswith(".") or name.endswith(".test.html"):
                    continue
                files.append(os.path.join(base, name))
        version = version_of(sorted(files))
        # The engine's folders are rebuilt from scratch: a file deleted from game/
        # would otherwise stay in dist/ and go to the server. The legal pages lie
        # in the root of dist/, beside them, and are not affected.
        for name in os.listdir(game):
            stale = os.path.join(out_dir, name)
            if name != "test" and os.path.isdir(os.path.join(game, name)) and os.path.isdir(stale):
                shutil.rmtree(stale)
        copied = 0
        for src in files:
            dst = os.path.join(out_dir, os.path.relpath(src, game))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if src.endswith((".js", ".html", ".css")):
                with open(src, encoding="utf-8") as f:
                    text = stamp(f.read(), version)
                with open(dst, "w", encoding="utf-8") as f:
                    f.write(text)
            else:
                shutil.copy2(src, dst)
            copied += 1
        # The version also goes into content.json: the game tags picture addresses with it.
        content["version"] = version
        with open(out, "w", encoding="utf-8") as f:
            json.dump(content, f, ensure_ascii=False, indent=2)
        print("engine copied: %d files, version %s" % (copied, version))
    if a.fixtures:
        print("WARNING: the build contains unsigned drafts. This is a development test build,")
        print("          it must not be published — publish.py will refuse.")
    return code


if __name__ == "__main__":
    sys.exit(main())
