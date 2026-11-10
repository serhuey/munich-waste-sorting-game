#!/usr/bin/env python3
"""
Fills personal data into the legal pages.

    python3 render_legal.py                 # legal/ + values.local.json -> dist/
    python3 render_legal.py --check         # only check that everything will be filled

Why a separate step. Under §5 DDG the Impressum must be public on the site, but
the game's repository is public too, and commit history is forever: an address
given today would stay in it after a move. So the repository holds templates
with {{PLACEHOLDERS}}, the values live in legal/values.local.json, which is in
.gitignore, and the filled pages go only to dist/.

An unfilled placeholder is a build error, not a blank on the page.
"""

import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SRC = os.path.join(REPO, "legal")
OUT = os.path.join(REPO, "dist")
VALUES = os.path.join(SRC, "values.local.json")
PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="write no files, only check")
    a = ap.parse_args()

    if not os.path.exists(VALUES):
        sys.exit("no %s\n  copy legal/values.example.json and fill in your data" % VALUES)
    with open(VALUES, encoding="utf-8") as f:
        values = {k: v for k, v in json.load(f).items() if not k.startswith("_")}

    pages = sorted(f for f in os.listdir(SRC) if f.endswith(".html"))
    if not pages:
        sys.exit("no html pages in %s" % SRC)

    problems, rendered = [], {}
    for name in pages:
        with open(os.path.join(SRC, name), encoding="utf-8") as f:
            text = f.read()
        needed = set(PLACEHOLDER.findall(text))
        missing = sorted(k for k in needed if not values.get(k))
        for k in missing:
            problems.append("%s: no value for %s" % (name, k))
        text = PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), text)
        left = sorted(set(PLACEHOLDER.findall(text)))
        for k in left:
            problems.append("%s: placeholder {{%s}} is left in the result" % (name, k))
        rendered[name] = text

    if problems:
        print("not built:")
        for p in problems:
            print("  ", p)
        return 1

    if a.check:
        print("check passed: %s — every value is in place" % ", ".join(pages))
        return 0

    os.makedirs(OUT, exist_ok=True)
    for name, text in rendered.items():
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            f.write(text)
        print("built: dist/%s" % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
