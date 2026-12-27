#!/usr/bin/env python3
"""Nate's own words on taste, and what he has settled about how one app looks. Private notes, read on his Mac only.

  his_taste.py            what holds for everything he looks at
  his_taste.py reader     plus the choices that belong to that app
  his_taste.py --apps     the apps that have any

The words live in Dross's notebook: NATE.md, section "His taste", and each app's page, section "How it looks". This
prints them without their source tags. Core puts the same lines in the brief of a job with something to look at.
"""
import os, pathlib, re, sys

NOTES = pathlib.Path(os.environ.get("NATE_NOTES", "~/Dross/self")).expanduser()


def section(path, heading):
    """The lines under `## heading`, up to the next one, without source tags, retired lines or empty headings."""
    body = re.search(rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", path.read_text(), re.S | re.M)
    lines = [re.sub(r"\s*\[source: [^\]]*\]", "", l).rstrip() for l in (body.group(1) if body else "").splitlines() if "history: true" not in l and "kind: end" not in l]
    return "\n".join(l for l in lines if l)


def main(args):
    pages = {p.stem: p for p in sorted((NOTES / "pages/projects").glob("*.md"))}
    settled = {name: text for name, p in pages.items() if (text := section(p, "How it looks"))}
    if args[:1] in (["-h"], ["--help"]):
        return print(__doc__.strip())
    if args == ["--apps"]:
        return print("\n".join(settled))
    taste = section(NOTES / "NATE.md", "His taste")
    if not taste:
        sys.exit(f"his_taste: no “His taste” in {NOTES / 'NATE.md'}")
    print(taste)
    for app in args:
        if app in settled:
            print(f"\n### Settled for {app}\n{settled[app]}")
        else:
            print(f"\nNothing settled for {app} yet." + ("" if app in pages else f" Apps with choices of his: {', '.join(settled) or 'none'}."))


if __name__ == "__main__":
    main(sys.argv[1:])
