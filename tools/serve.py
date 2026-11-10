#!/usr/bin/env python3
"""
A local server for dist/ without caching.

    python3 tools/serve.py            # http://127.0.0.1:8799
    python3 tools/serve.py --port 9000 --lan

The stock `python3 -m http.server` does not stop the browser from caching files,
and after a rebuild the browser may take a new main.js with an old fall.js — the
game breaks as if the code were wrong. Here every response is marked no-store.

--lan listens on all interfaces, to open the game from a phone on the same network.
"""

import argparse, functools, os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NoCache(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--lan", action="store_true", help="listen on all interfaces, not only 127.0.0.1")
    a = ap.parse_args()
    host = "0.0.0.0" if a.lan else "127.0.0.1"
    handler = functools.partial(NoCache, directory=os.path.join(REPO, "dist"))
    print("http://%s:%d/" % ("127.0.0.1" if not a.lan else "<this Mac's IP>", a.port))
    ThreadingHTTPServer((host, a.port), handler).serve_forever()


if __name__ == "__main__":
    main()
