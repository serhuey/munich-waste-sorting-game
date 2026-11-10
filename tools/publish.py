#!/usr/bin/env python3
"""
Puts the built game into the site's repository.

    python3 publish.py --dry-run     # show what would be copied
    python3 publish.py               # copy dist/ -> portfolio-site/muell/

What it does: copies the contents of dist/ into the muell/ folder of the site's
repository, deleting files there that are no longer in dist/.

What it deliberately does NOT do: commit or push. A push to the site's main
publishes to the live domain with no staging and no review — that is the
author's act, not the script's. The script prints the remaining steps and stops.
"""

import argparse, filecmp, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build_data import release_key
REPO = os.path.dirname(HERE)
DIST = os.path.join(REPO, "dist")
SITE = os.environ.get("PORTFOLIO_SITE", os.path.expanduser("~/portfolio-site"))
TARGET_NAME = "muell"


def walk(root):
    for base, _, files in os.walk(root):
        for f in files:
            if f == ".DS_Store":
                continue
            p = os.path.join(base, f)
            yield os.path.relpath(p, root)


def release_problem(new, live):
    """Why this build may not go over the live one, or None.

    One release number, one build: a player who reports “v1.2.0” must be
    describing exactly what is on the server. So a different build under the same
    number, or a number below the live one, is refused. live is the site's content.json or None.
    """
    if not new.get("release"):
        return "dist/ has no release number — rebuild: python3 tools/build_data.py"
    if not live or not live.get("release"):
        return None
    if release_key(new["release"]) < release_key(live["release"]):
        return "release %s is below the live %s" % (new["release"], live["release"])
    if new["release"] == live["release"] and new.get("version") != live.get("version"):
        return ("the build changed but the release number is the same (%s) — raise VERSION,\n"
                "  the rules are in docs/RELEASING.md" % new["release"])
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="only show the plan")
    ap.add_argument("--site", default=SITE, help="path to the portfolio-site repository")
    a = ap.parse_args()

    if not os.path.isdir(DIST):
        sys.exit("no %s — build the content first: python3 tools/build_data.py" % DIST)
    marker = os.path.join(DIST, "content.json")
    if os.path.exists(marker) and json.load(open(marker, encoding="utf-8")).get("fixture"):
        sys.exit("dist/ holds a test build with unsigned drafts — it must not be published.\n"
                 "  rebuild without --fixtures: python3 tools/build_data.py")
    if not os.path.isdir(os.path.join(a.site, ".git")):
        sys.exit("does not look like the site's repository: %s\n"
                 "  give the path with --site or PORTFOLIO_SITE" % a.site)

    target = os.path.join(a.site, TARGET_NAME)
    live_path = os.path.join(target, "content.json")
    live = json.load(open(live_path, encoding="utf-8")) if os.path.exists(live_path) else None
    problem = release_problem(json.load(open(marker, encoding="utf-8")), live)
    if problem:
        sys.exit(problem)
    src_files = set(walk(DIST))
    dst_files = set(walk(target)) if os.path.isdir(target) else set()

    new     = sorted(f for f in src_files - dst_files)
    gone    = sorted(f for f in dst_files - src_files)
    changed = sorted(f for f in src_files & dst_files
                     if not filecmp.cmp(os.path.join(DIST, f),
                                        os.path.join(target, f), shallow=False))

    for label, files in (("new", new), ("changed", changed), ("removed", gone)):
        if files:
            print("%s (%d):" % (label, len(files)))
            for f in files[:20]:
                print("   ", f)
            if len(files) > 20:
                print("    … %d more" % (len(files) - 20))
    if not (new or changed or gone):
        print("no changes")
        return 0
    if a.dry_run:
        print("\n--dry-run: nothing touched")
        return 0

    for f in new + changed:
        dst = os.path.join(target, f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(DIST, f), dst)
    for f in gone:
        os.remove(os.path.join(target, f))
        d = os.path.dirname(os.path.join(target, f))
        while d != target and not os.listdir(d):
            os.rmdir(d); d = os.path.dirname(d)

    print("\ncopied to %s" % target)
    print("the rest by hand, in the site's repository:")
    release = json.load(open(marker, encoding="utf-8"))["release"]
    print("  1. git add %s/ && git commit -m \"muell: v%s\"" % (TARGET_NAME, release))
    print("  2. git push origin main   # this publishes to the live domain")
    print("  3. wait 30–120 seconds, check https://sergei-grieg.de/muell/")
    print("and in this repository, if the number is new: git tag v%s && git push origin v%s" % (release, release))
    return 0


if __name__ == "__main__":
    sys.exit(main())
