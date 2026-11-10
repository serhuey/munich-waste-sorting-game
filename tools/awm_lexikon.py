#!/usr/bin/env python3
"""
A snapshot of Munich's Abfalllexikon, and a diff between snapshots.

Standard library only — nothing to install.

    python3 awm_lexikon.py fetch                 # download and parse into a snapshot
    python3 awm_lexikon.py fetch --details       # + walk the detail pages (slowly, politely)
    python3 awm_lexikon.py diff old.json new.json
    python3 awm_lexikon.py diff --latest         # the two latest snapshots in data/

Snapshots: data/verified/lexikon-YYYY-MM-DD.json
Raw HTML of the first run: data/verified/raw-YYYY-MM-DD.html — to look at by eye
if the parse looks odd.

IMPORTANT. This is an auxiliary tool, not the source of truth for the game.
The snapshot exists to (1) catch changes, (2) check that no object in the game
disagrees with AWM, (3) find counter-intuitive entries for the levels.
Filling the game with every entry is neither needed nor good.

On parsing. We bind to AWM's markup classes (eintrag_card on the index,
wegwerfen_card on the detail pages) rather than collecting every link on the page.
The first version did that, and it produced false data: the site header links to
Wertstoffhof, Wertstoffinsel, Mülltonnen and Sperrmüll, so every entry got the
same set of destinations. A quietly wrong snapshot is worse than none: it looks
like a check and is not one. If AWM changes its markup, the parse drops to zero
entries and shouts — a deliberate trade-off.
"""

import argparse, datetime, hashlib, json, os, re, sys, time, urllib.error, urllib.request
from html.parser import HTMLParser

BASE = "https://www.awm-muenchen.de"
INDEX = BASE + "/abfall-entsorgen/abfalllexikon"
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "verified")
UA = "awm-sorting-game/0.1 (educational, non-commercial; contact: sergei.grieg@gmail.com)"
DELAY = 1.0  # seconds between requests to detail pages

DETAIL_MARK = "/abfalllexikon/detailansicht-lexikoneintrag/"

# AWM's label for a destination -> its id in the game.
# The key is the normalised text of the link (index) or the card heading (details).
DESTINATIONS = {
    "restmülltonne": "restmuell",
    "restmüll": "restmuell",
    "biotonne": "bio",
    "bioabfall": "bio",
    "papiertonne": "papier",
    "papiertonnen": "papier",
    "wertstoffhof": "wertstoffhof",
    "wertstoffhöfe": "wertstoffhof",
    "wertstoffinsel": "wertstoffinsel",
    "wertstoffinseln": "wertstoffinsel",
    "wertstoffmobil": "wertstoffmobil",
    "altkleidercontainer": "altkleider",
    "sperrmüll": "sperrmuell",
    "sperrmüllabholung": "sperrmuell",
    "containerdienst": "containerdienst",
    "halle 2": "halle2",
    "problemabfall": "problemabfall",
    "problemabfälle": "problemabfall",
    "problemstoffe": "problemabfall",
    "giftmobil": "problemabfall",
    "christbaum": "christbaum",
    "christbaumentsorgung": "christbaum",
    "entsorgungspark freimann": "entsorgungspark",
    # AWM offers reuse before disposal — that is a route, not a bin.
    "weiternutzen": "weiternutzen",
    # 1 January 2027: it will show up here by itself and reach the diff as a new destination.
    "gelbe tonne": "gelbe_tonne",
}

# Non-destinations: links of this kind appear next to entries but are not places.
IGNORED_LABELS = {"mehr infos", "weitere informationen", "hier", "zum formular"}

unknown_labels = {}   # label -> how many times it was seen; printed at the end of the run


UMLAUTS = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "é": "e", "è": "e", "á": "a", "à": "a"}


def slug(s):
    """The entry's key. Umlauts are spelled out, or Papiertüte becomes papiert-te."""
    s = s.lower()
    for k, v in UMLAUTS.items():
        s = s.replace(k, v)
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def norm(s):
    """Normalises a label: no line breaks, no trailing brackets, lower case."""
    s = re.sub(r"\s+", " ", (s or "")).strip().lower()
    s = re.sub(r"\s*\(.*?\)\s*$", "", s)       # "Halle 2 (gut erhaltenes)" -> "halle 2"
    return s.strip(" .,;:")


def classify(label):
    """Label -> destination id. The unknown is counted, not thrown away."""
    k = norm(label)
    if not k or k in IGNORED_LABELS:
        return None
    if k in DESTINATIONS:
        return DESTINATIONS[k]
    unknown_labels[k] = unknown_labels.get(k, 0) + 1
    return "?" + re.sub(r"[^a-zà-ÿ0-9]+", "-", k).strip("-")


def absolute(href):
    if href.startswith("http"):
        return href
    return BASE + ("" if href.startswith("/") else "/") + href


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "de"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.URLError as ex:
        if "CERTIFICATE_VERIFY_FAILED" in str(ex):
            raise SystemExit(
                "TLS: this Python has no root certificates.\n"
                "  Python from python.org: run once\n"
                "    /Applications/Python\\ 3.x/Install\\ Certificates.command\n"
                "  Or run the script with another interpreter, for example\n"
                "    /opt/homebrew/bin/python3 awm_lexikon.py fetch"
            )
        raise


def has_class(attrs, *names):
    cls = (dict(attrs).get("class") or "").split()
    return any(n in cls for n in names)


class Blocks(HTMLParser):
    """
    Parses blocks by class, minding nesting.

    A subclass declares START_CLASSES: class -> block name. While a block is open,
    every event goes to self.cur; a block closes at its own nesting level.
    """
    START_CLASSES = {}
    BLOCK_TAG = "div"

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.cur = None
        self.open_at = None
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == self.BLOCK_TAG:
            self.depth += 1
            if self.cur is None:
                for cls, name in self.START_CLASSES.items():
                    if has_class(attrs, cls):
                        self.cur = {"kind": name, "events": []}
                        self.open_at = self.depth
                        return
        if self.cur is not None:
            self.cur["events"].append(("start", tag, dict(attrs)))

    def handle_startendtag(self, tag, attrs):
        if self.cur is not None:
            self.cur["events"].append(("start", tag, dict(attrs)))

    def handle_endtag(self, tag):
        if self.cur is not None:
            self.cur["events"].append(("end", tag, None))
        if tag == self.BLOCK_TAG:
            if self.cur is not None and self.depth == self.open_at:
                self.blocks.append(self.cur)
                self.cur, self.open_at = None, None
            self.depth -= 1

    def handle_data(self, data):
        if self.cur is not None and data.strip():
            self.cur["events"].append(("text", data, None))


def block_text(events, start=0, stop=None):
    return re.sub(r"\s+", " ", "".join(
        e[1] for e in events[start:stop] if e[0] == "text")).strip()


class IndexBlocks(Blocks):
    """The lexicon index: one entry, one div.eintrag_card."""
    START_CLASSES = {"eintrag_card": "entry"}


def parse_index(html):
    p = IndexBlocks()
    p.feed(html)
    entries = []
    for b in p.blocks:
        ev = b["events"]
        term, tip, detail_url, labels = None, None, None, []
        cap = None             # what is being written now: term | tip
        in_dest = 0            # depth inside entsorgung_wrapper
        depth = 0
        link_href, link_buf, link_open = None, [], False
        for kind, a, attrs in ev:
            if kind == "start" and a == "div":
                depth += 1
                if has_class(list(attrs.items()), "entsorgung_wrapper"):
                    in_dest = depth
            elif kind == "end" and a == "div":
                if in_dest == depth:
                    in_dest = 0
                depth -= 1
            elif kind == "start" and a == "span":
                cls = attrs.get("class", "")
                if "autocomplete_src" in cls:
                    cap, term = "term", ""      # this span's text is the entry's name
                elif "infovalue" in cls:
                    cap, tip = "tip", ""        # AWM's tip next to the entry
            elif kind == "end" and a == "span":
                cap = None
            elif kind == "start" and a == "a":
                link_href, link_buf, link_open = attrs.get("href", ""), [], True
            elif kind == "end" and a == "a" and link_open:
                text = re.sub(r"\s+", " ", "".join(link_buf)).strip()
                if DETAIL_MARK in link_href:
                    detail_url = absolute(link_href)
                elif in_dest and text:
                    labels.append(text)
                link_href, link_buf, link_open = None, [], False
            elif kind == "text":
                if link_open:
                    link_buf.append(a)
                elif cap == "term":
                    term = (term or "") + a
                elif cap == "tip":
                    tip = (tip or "") + a

        term = re.sub(r"\s+", " ", term).strip() if term else None
        tip = re.sub(r"\s+", " ", tip).strip() or None if tip else None
        if not term:
            # an entry with details has its name inside the link
            t = block_text(ev)
            term = re.sub(r"Entsorgungsdetails\s*$", "", t).strip() or None
        if not term:
            continue
        dests = []
        for lab in labels:
            d = classify(lab)
            if d and d not in dests:
                dests.append(d)
        entries.append({
            "term": term,
            "destinations": dests,
            "labels": labels,
            "tip": tip,
            "notes": {},
            "detail_url": detail_url,
        })
    return entries


class DetailBlocks(Blocks):
    """A detail page: each destination is its own div.wegwerfen_card."""
    START_CLASSES = {"wegwerfen_card": "card"}


def parse_detail(html):
    """-> [(destination label, AWM's explanation)]"""
    p = DetailBlocks()
    p.feed(html)
    out = []
    for b in p.blocks:
        ev = b["events"]
        title, note, mode, dep = None, [], None, 0
        for kind, a, attrs in ev:
            if kind == "start" and a == "h3" and (attrs.get("class") or "").find("titel") >= 0:
                mode, title = "title", ""
            elif kind == "start" and a == "div":
                dep += 1
                if (attrs.get("class") or "").find("description") >= 0:
                    mode, note = "note", []
            elif kind == "end" and a == "div":
                if mode == "note" and dep:
                    mode = None
                dep -= 1
            elif kind == "end" and a == "h3" and mode == "title":
                mode = None
            elif kind == "text":
                if mode == "title":
                    title = (title or "") + a
                elif mode == "note":
                    note.append(a)
        title = re.sub(r"\s+", " ", title or "").strip()
        if title:
            out.append((title, re.sub(r"\s+|\xa0", " ", "".join(note)).strip()))
    return out


def enrich_details(entries, limit=None):
    todo = [e for e in entries if e.get("detail_url") and not e["destinations"]]
    if limit:
        todo = todo[:limit]
    empty = []
    for i, e in enumerate(todo, 1):
        try:
            html = fetch(e["detail_url"])
        except SystemExit:
            raise
        except Exception as ex:
            e["error"] = str(ex)
            continue
        cards = parse_detail(html)
        if not cards:
            empty.append(e["term"])
        for label, note in cards:
            e["labels"].append(label)
            d = classify(label)
            if d and d not in e["destinations"]:
                e["destinations"].append(d)
            if d and note:
                e["notes"][d] = note
        sys.stderr.write("\r  details %d/%d  %-40s" % (i, len(todo), e["term"][:40]))
        sys.stderr.flush()
        time.sleep(DELAY)
    sys.stderr.write("\n")
    if empty:
        print("  ⚠ detail pages without destination cards: %d (%s)"
              % (len(empty), ", ".join(empty[:5])))


def snapshot(entries, source_url):
    for e in entries:
        e["key"] = slug(e["term"])
        e["fingerprint"] = hashlib.sha1(
            (e["key"] + "|" + ",".join(sorted(e["destinations"]))).encode()
        ).hexdigest()[:12]
    return {
        "source": source_url,
        "fetched": datetime.date.today().isoformat(),
        "count": len(entries),
        "note": "A snapshot for verification and diffing. Not a source of game content — content is chosen by hand.",
        "entries": sorted(entries, key=lambda e: e["key"]),
    }


def cmd_fetch(args):
    os.makedirs(DATA, exist_ok=True)
    today = datetime.date.today().isoformat()
    html = fetch(INDEX)
    raw = os.path.join(DATA, "raw-%s.html" % today)
    with open(raw, "w", encoding="utf-8") as f:
        f.write(html)
    entries = parse_index(html)
    print("entries parsed: %d  (raw html: %s)" % (len(entries), raw))
    if len(entries) < 100:
        print("  ⚠ suspiciously few. The parse is bound to the eintrag_card class —")
        print("    most likely AWM changed its markup. Look at the raw html.")
    if args.details:
        enrich_details(entries, args.limit)
    out = os.path.join(DATA, "lexikon-%s.json" % today)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(snapshot(entries, INDEX), f, ensure_ascii=False, indent=2)
    print("snapshot: %s" % out)
    no_dest = [e["term"] for e in entries if not e["destinations"]]
    if no_dest:
        print("without destinations (need --details): %d, e.g. %s"
              % (len(no_dest), ", ".join(no_dest[:5])))
    if unknown_labels:
        print("unknown destination labels (%d) — check and add to DESTINATIONS:"
              % len(unknown_labels))
        for lab, n in sorted(unknown_labels.items(), key=lambda kv: -kv[1])[:15]:
            print("  %4d× %s" % (n, lab))


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def cmd_diff(args):
    if args.latest:
        files = sorted(f for f in os.listdir(DATA) if f.startswith("lexikon-"))
        if len(files) < 2:
            sys.exit("need at least two snapshots in %s" % DATA)
        a, b = (os.path.join(DATA, files[-2]), os.path.join(DATA, files[-1]))
    else:
        a, b = args.old, args.new
    old, new = load(a), load(b)
    o = {e["key"]: e for e in old["entries"]}
    n = {e["key"]: e for e in new["entries"]}

    added   = [n[k] for k in n if k not in o]
    removed = [o[k] for k in o if k not in n]
    changed = [(o[k], n[k]) for k in n if k in o and o[k]["fingerprint"] != n[k]["fingerprint"]]

    print("%s  →  %s" % (os.path.basename(a), os.path.basename(b)))
    print("entries: %d → %d" % (old["count"], new["count"]))
    print()
    if changed:
        print("CHANGED (%d) — need re-checking by hand:" % len(changed))
        for x, y in changed:
            print("  %s" % y["term"])
            print("     was: %s" % ", ".join(x["destinations"]))
            print("     now: %s" % ", ".join(y["destinations"]))
        print()
    if added:
        print("ADDED (%d): %s" % (len(added), ", ".join(e["term"] for e in added[:20])))
        print()
    if removed:
        print("GONE (%d): %s" % (len(removed), ", ".join(e["term"] for e in removed[:20])))
        print()
    if not (changed or added or removed):
        print("no changes")
    return 1 if changed else 0


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch", help="download the index and save a snapshot")
    f.add_argument("--details", action="store_true",
                   help="also walk the detail pages (one a second)")
    f.add_argument("--limit", type=int, default=None,
                   help="limit the number of detail pages (for a trial)")
    f.set_defaults(func=cmd_fetch)

    d = sub.add_parser("diff", help="compare two snapshots")
    d.add_argument("old", nargs="?"); d.add_argument("new", nargs="?")
    d.add_argument("--latest", action="store_true", help="the two latest snapshots in data/")
    d.set_defaults(func=cmd_diff)

    a = p.parse_args()
    sys.exit(a.func(a) or 0)


if __name__ == "__main__":
    main()
