#!/usr/bin/env python3
"""Real screens of a shipping app, to work beside: its App Store pictures, full size, from Apple's free search.

  see_app.py "Robinhood" [--out local/refs] [--country us]

Saves <out>/<app>-1.jpg … and prints which app it took and the others it found. The pictures are the maker's marketing:
the screens in them are real, the slogans and phone frames around them are not part of the design. For a Mac app or a
web page, or a state the store doesn't show, capture it yourself.
"""
import argparse, json, pathlib, re, urllib.parse, urllib.request


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


def full_size(url):
    """Apple's thumbnail addresses end in WxHbb.jpg and serve any size asked for, up to the original."""
    return re.sub(r"/\d+x\d+bb\.(jpg|png)$", r"/1290x2796bb.jpg", url)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("app")
    ap.add_argument("--out", default="local/refs", type=pathlib.Path)
    ap.add_argument("--country", default="us")
    a = ap.parse_args()
    query = urllib.parse.urlencode({"term": a.app, "entity": "software", "country": a.country, "limit": 5})
    found = [x for x in json.loads(fetch(f"https://itunes.apple.com/search?{query}"))["results"] if x.get("screenshotUrls") or x.get("ipadScreenshotUrls")]
    if not found:
        raise SystemExit(f"see_app: the App Store has no pictures for “{a.app}”. Try its exact name, or capture it.")
    app, *others = found
    name = re.sub(r"[^a-z0-9]+", "-", re.split(r"[:–—|]| - ", app["trackName"])[0].lower()).strip("-")
    a.out.mkdir(parents=True, exist_ok=True)
    for i, url in enumerate((app.get("screenshotUrls") or []) + (app.get("ipadScreenshotUrls") or [])[:3], 1):
        path = a.out / f"{name}-{i}.jpg"
        path.write_bytes(fetch(full_size(url)))
        print(path)
    print(f"{app['trackName']}, by {app['sellerName']}: {app['trackViewUrl'].split('?')[0]}")
    if others:
        print("Not it? Also found: " + "; ".join(x["trackName"] for x in others))


if __name__ == "__main__":
    main()
