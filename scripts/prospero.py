#!/usr/bin/env python3
"""Browser-free PROSPERO registration from a data.toml (standard library only).

    prospero.py lint    data.toml        offline checks (same as lint.py)
    prospero.py login                    check PROSPERO_EMAIL / PROSPERO_PASSWORD
    prospero.py similar data.toml        list PROSPERO's closest registered reviews
    prospero.py run     data.toml        create the draft if needed, fill every item, report
    prospero.py status  data.toml        progress and co-author approvals
    prospero.py submit  data.toml --yes  send for co-author approval (emails every co-author)

`run` never submits. Credentials come from the environment or a .env file.
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint as linter  # noqa: E402
import previews  # noqa: E402
from client import SITE, ProsperoError, Session, load_env  # noqa: E402
from registration import Registration  # noqa: E402


def load(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def run_lint(path: Path) -> bool:
    err, warn = linter.lint(load(path), path.parent)
    for w in warn:
        print(f"warning: {w}")
    for e in err:
        print(f"error:   {e}")
    return not err


def percent(dash: dict) -> int:
    p = dash["progress"]
    return 100 * p["ItemCount"] // p["Total"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["lint", "login", "similar", "run", "status", "submit"])
    ap.add_argument("data", nargs="?", default="data.toml")
    ap.add_argument("--yes", action="store_true", help="required for submit")
    a = ap.parse_args()
    path = Path(a.data).resolve()
    load_env(Path.cwd(), path.parent, Path(__file__).resolve().parent.parent)

    if a.command == "lint":
        sys.exit(0 if run_lint(path) else 1)
    try:
        s = Session()
        if a.command != "login" and not run_lint(path):
            sys.exit("data.toml has errors; nothing was sent to PROSPERO.")
        user = s.login()
        if a.command == "login":
            who = " ".join(str(user.get(k, "")) for k in ("firstname", "lastname")).strip() or user.get("email", "")
            print(f"logged in{' as ' + who if who else ''}")
            return
        reg = Registration(s, load(path), path)
        if a.command in ("status", "submit") and not reg.rv:
            sys.exit("no recordversion in data.toml yet: run `prospero.py run` first")
        if a.command == "run":
            reg.ensure_record()
            reg.fill()
            reg.report()
            print("\nNot submitted. When every co-author has agreed: prospero.py submit data.toml --yes")
        elif a.command == "similar":
            reg.ensure_record()
            g = s.get_section(reg.rv, "TemplateCheckSimilar")
            for i in reg.similar_candidates(g["content"][0], g):
                state = f"[{i['select1']}] " if i["select1"] else ""
                print(f"{i['accessionnumber']}  {i['score']}%  first published {i['datefirstpublished']}  {state}\n"
                      f"    {previews.strip_tags(i['title'])}\n    {previews.strip_tags(i['reviewq'])[:400]}\n"
                      f"    {SITE}/view/{i['accessionnumber']}\n")
        elif a.command == "status":
            reg.report()
            for row in s.request("record/approval/?recordversion=" + reg.rv) or []:
                print(f"  approval: {row.get('FirstName')} {row.get('LastName')}: {row.get('ConfirmationStatus')}")
        elif a.command == "submit":
            pct = percent(s.dashboard(reg.rv))
            if pct != 100:
                sys.exit(f"not submitted: the record is {pct}% complete")
            if not a.yes:
                sys.exit("Submitting locks the record and emails every co-author for approval. Re-run with --yes.")
            s.request("record/submitversion", {"recordversion": reg.rv})
            reg.report()
    except ProsperoError as ex:
        sys.exit(f"error: {ex}")


if __name__ == "__main__":
    main()
