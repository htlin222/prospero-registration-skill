#!/usr/bin/env python3
"""Browser fallback: fill a PROSPERO registration through the real web form with Playwright.

Use this when the HTTP client (prospero.py) stops working because PROSPERO changed its
API. It reads the same data.toml and the same PROSPERO_EMAIL / PROSPERO_PASSWORD.

    pip install playwright && playwright install chromium
    python scripts/prospero_browser.py data.toml              # fill the draft, stop before submit
    python scripts/prospero_browser.py data.toml --headed     # watch it work
    python scripts/prospero_browser.py data.toml --submit     # also press "Submit this version"

It never submits unless --submit is given. Similar-review decisions must already be in
data.toml ([[similar.decision]]); undecided ones are printed and the item is left open.
"""
from __future__ import annotations

import argparse
import os
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import render_docs  # noqa: E402

BASE = "https://www.crd.york.ac.uk/PROSPERO"

RADIO = {  # data.toml value -> first words of the option's label on the form
    "comparator": {"none": "This review does not have", "comparator": "This review compares", "both": "This review includes both"},
    "protocol": {"none": "A full protocol has not been written", "doi": "A full protocol has been published",
                 "upload": "Upload a full protocol", "unavailable": "A full protocol has been written but"},
    "search_strategy": {"none": "A search strategy is not available", "upload": "Upload your search strategy",
                        "in_protocol": "A full search strategy is available"},
    "screening": {"one": "Studies screened by one person (or machine) only", "two_independent": "Studies screened independently",
                  "one_checked": "Studies screened by one person (or a machine) and checked", "other": "Other screening"},
    "extraction": {"none": "Data will not be extracted", "one": "Data will be extracted by one person (or machine) only",
                   "two_independent": "Data will be extracted independently",
                   "one_checked": "Data will be extracted by one person (or a machine) and checked", "other": "Other data extraction"},
    "rob_method": {"two_independent": "Studies will be assessed independently",
                   "one_checked": "Studies will be assessed by one person (or a machine) and checked",
                   "one": "Studies will be assessed by one person (or machine) only"},
    "status": {"ongoing": "The review is planned or ongoing", "completed": "The review is completed",
               "discontinued": "The review has been discontinued"},
    "funding": {"institution_supported": "Review has no specific/external funding",
                "unfunded_own_time": "Review has no funding and no agreed", "funded": "Review is fully or partially funded"},
}
DB_LABEL = {"SCIE": "SCIE", "CENTRAL": "CENTRAL", "CDSR": "CDSR", "ASSIA": "ASSIA", "CINAHL": "CINAHL", "CNKI": "CNKI",
            "ERIC": "ERIC", "LILACS": "LILACS", "SSCI": "SSCI"}
METHOD_LABEL = {"snowballing": "looking through all the articles"}
REASON_LABEL = {"population": "There are differences in population", "intervention": "There are differences in intervention",
                "outcomes": "Our review looks at additional", "uptodate": "Our review will be more up to date",
                "methods": "Our review uses improved methods", "coi": "There are concerns about potential conflicts"}
STAGE_N = {"Not started": 1, "Started": 2, "Completed": 3}


class Form:
    def __init__(self, page, data: dict, base: Path):
        self.p, self.d, self.base = page, data, base

    # ---- primitives -------------------------------------------------------
    def login(self, email: str, password: str) -> None:
        self.p.goto(f"{BASE}/login")
        self.p.fill("#loginEmail", email)
        self.p.fill("#loginPassword", password)
        self.p.get_by_role("button", name="Log in", exact=True).click()
        self.p.wait_for_url("**/home", timeout=30000)

    def open_record(self) -> None:
        """Open the draft named by review.title, creating it if it does not exist."""
        self.p.goto(f"{BASE}/home")
        self.p.get_by_text("My PROSPERO", exact=True).first.click()
        self.p.wait_for_url("**/myprospero")
        self.p.wait_for_timeout(2500)
        title = self.d["review"]["title"]
        row = self.p.get_by_text(title, exact=True)
        if row.count():
            row.first.click()
            self.p.get_by_role("button", name="Edit this version").click()
        else:
            self.p.get_by_role("button", name="Create a new PROSPERO record...").click()
            self.p.locator("input[name=terms]").check()
            self.p.get_by_role("button", name="Continue").click()
            rec = self.d["record"]
            self.p.locator("input[name=target]").nth(0 if rec.get("target", "humans") == "humans" else 1).check()
            self.p.locator("input[name=purpose]").nth(0 if rec.get("purpose", "live") == "live" else 1).check()
            self.p.locator("input[name=variant]").nth(0).check()
            self.p.locator("input[name=living]").nth(1 if rec.get("living") else 0).check()
            self.p.get_by_role("button", name="Register your review now").click()
        self.p.wait_for_url("**/register")
        self.p.wait_for_timeout(2000)

    def item(self, caption: str) -> None:
        if "/register/" in self.p.url:
            self.back()
        self.p.wait_for_selector("li .fw-bold", state="attached", timeout=30000)
        # items sit inside collapsed accordion blocks, so click through the DOM rather than the viewport
        found = self.p.evaluate(
            """(cap) => { const all = [...document.querySelectorAll('li .fw-bold')];
                 const text = e => (e.textContent || '').trim();
                 const hit = all.find(e => text(e) === cap) || all.find(e => text(e).startsWith(cap));
                 if (hit) hit.click(); return !!hit; }""", caption)
        if not found:
            raise RuntimeError(f"form item {caption!r} was not found on the page")
        self.p.get_by_role("button", name="Mark as complete").wait_for(timeout=30000)
        self.p.wait_for_timeout(600)

    def back(self) -> None:
        self.p.get_by_role("button", name="Go back").click()
        yes = self.p.locator(".modal.show").get_by_role("button", name="Yes")
        try:
            yes.click(timeout=1500)
        except Exception:
            pass
        self.p.wait_for_url("**/register")

    def done(self, caption: str) -> None:
        btn = self.p.get_by_role("button", name="Mark as complete")
        if btn.is_disabled():
            print(f"  ! {caption}: PROSPERO still reports missing fields; left in progress")
            self.back()
            return
        btn.click()
        self.p.wait_for_url("**/register", timeout=30000)
        print(f"  ok {caption}")

    def text(self, value: str, index: int = 0) -> None:
        if not (value or "").strip():
            return
        ed = self.p.locator(".public-DraftEditor-content").nth(index)
        ed.click()
        self.p.keyboard.press("ControlOrMeta+A")
        self.p.keyboard.press("Delete")
        paras = [x.strip() for x in value.strip().splitlines() if x.strip()]
        for i, para in enumerate(paras):
            self.p.keyboard.insert_text(para)
            if i < len(paras) - 1:
                self.p.keyboard.press("Enter")

    def radio(self, name: str, label_start: str) -> None:
        self.p.locator(f"input[name={name}]").locator(
            f"xpath=self::*[following-sibling::label[starts-with(normalize-space(.), {label_start!r})] "
            f"or ../label[starts-with(normalize-space(.), {label_start!r})]]").first.check()
        self.p.wait_for_timeout(500)

    def tick(self, label_start: str) -> None:
        self.p.locator("input[type=checkbox]").locator(
            f"xpath=self::*[following-sibling::label[starts-with(normalize-space(.), {label_start!r})] "
            f"or ../label[starts-with(normalize-space(.), {label_start!r})]]").first.check()

    def tags(self, values: list[str], index: int = 0) -> None:
        """Type each value in the type-ahead box and pick the best match (exact label first)."""
        for v in values:
            box = self.p.locator("input.rbt-input-main").nth(index)
            box.fill(v)
            menu = self.p.locator(".rbt-menu .dropdown-item")
            try:
                menu.first.wait_for(timeout=15000)
            except Exception:
                print(f"  ! no suggestion for tag {v!r}; skipped")
                continue
            self.p.wait_for_timeout(800)
            labels = menu.all_inner_texts()
            strip = lambda s: s.rsplit(" (", 1)[0].strip().lower()
            pick = next((i for i, lab in enumerate(labels) if strip(lab) == v.lower()), None)
            if pick is None:
                pick = next((i for i, lab in enumerate(labels) if strip(lab).startswith(v.lower())), 0)
            menu.nth(pick).click()
            self.p.wait_for_timeout(300)

    def upload(self, pdf: Path) -> None:
        self.p.set_input_files("#fileupload", str(pdf))
        self.p.get_by_role("button", name="Upload file").click()
        self.p.get_by_role("button", name="Preview PDF").wait_for(timeout=60000)

    # ---- the form, item by item ------------------------------------------
    def fill(self) -> None:
        d, t = self.d, self.text
        r, e, s, dc = d["review"], d["eligibility"], d["search"], d["data_collection"]

        def simple(caption, *values):
            self.item(caption)
            for i, v in enumerate(values):
                t(v, i)
            self.done(caption)

        simple("Review title", r["title"])
        self.item("Review type"); self.done("Review type")
        self.item("Condition or domain being studied"); self.tags(r.get("condition_tags", [])); t(r.get("condition_text", "")); self.done("Condition")
        simple("Rationale for the review", r["rationale"])
        simple("Review objectives", r["objectives"])
        self.item("Keywords"); self.tags(r["keywords"]); self.done("Keywords")
        self.item("Country"); self.tags(r["countries"]); self.done("Country")
        simple("Population", e["population_include"], e.get("population_exclude", ""))
        self.item("Intervention(s) or exposure(s)"); self.tags(e.get("intervention_tags", []))
        t(e.get("intervention_include", ""), 0); t(e.get("intervention_exclude", ""), 1); self.done("Intervention")
        self.item("Comparator(s) or control(s)"); self.radio("comparatoryn", RADIO["comparator"][e["comparator"]])
        if e["comparator"] != "none":
            self.tags(e.get("comparator_tags", [])); t(e.get("comparator_include", ""), 0); t(e.get("comparator_exclude", ""), 1)
        self.done("Comparator")
        self.item("Study design")
        if e.get("randomized"): self.tick("Randomised studies")
        if e.get("nonrandomized"): self.tick("Non-randomised studies")
        t(e.get("design_include", ""), 0); t(e.get("design_exclude", ""), 1); self.done("Study design")
        simple("Context", e["context"])

        self.item("Review timeline")
        for i, key in enumerate(("start", "end")):
            box = self.p.locator(".react-datepicker__input-container input").nth(i)
            box.fill(d["timeline"][key].strftime("%d %B %Y")); box.press("Enter")
        self.p.keyboard.press("Escape"); self.done("Review timeline")

        self.item("Availability of full protocol"); pr = d["protocol"]
        self.radio("protocolwritten", RADIO["protocol"][pr["mode"]])
        if pr["mode"] == "upload":
            self.upload(render_docs.resolve(d, "protocol", self.base, self.base / "build"))
            self.radio("protocolpermission", "I give permission" if pr.get("public_now") else "Do not make this file")
        elif pr["mode"] == "doi":
            self.p.locator("input[type=text]:visible").first.fill(pr["doi"])
        self.done("Availability of full protocol")

        self.item("Search for unpublished studies")
        if s.get("published"): self.tick("We will search for published")
        if s.get("unpublished"): self.tick("We will search for unpublished")
        self.done("Search for unpublished studies")
        self.item("Main sources that will be searched")
        for db in s.get("databases", []): self.tick(DB_LABEL.get(db, db))
        if s.get("other_sources", "").strip(): self.tick("Other sources"); t(s["other_sources"])
        self.done("Main sources")
        self.item("Search language restrictions"); self.radio("searchlanguagerestriction", "No search language"); self.done("Search language restrictions")
        self.item("Search date restrictions"); self.radio("daterestrictions", "There are no search"); self.done("Search date restrictions")
        self.item("Other methods of identifying studies")
        for m in s.get("other_methods", []): self.tick(METHOD_LABEL.get(m, m))
        t(s.get("other_methods_text", "")); self.done("Other methods")
        self.item("Link to search strategy"); ss = d["search_strategy"]
        self.radio("searchstrategyavailable", RADIO["search_strategy"][ss["mode"]])
        if ss["mode"] == "upload":
            self.upload(render_docs.resolve(d, "search_strategy", self.base, self.base / "build"))
        self.done("Link to search strategy")
        self.item("Selection process"); self.radio("screeningmethod", RADIO["screening"][s["screening"]]); self.done("Selection process")
        simple("Other relevant information about searching and screening", s.get("additional", ""))

        self.item("Data extraction from published articles and reports")
        self.radio("extractionmethod", RADIO["extraction"][dc["extraction"]])
        if dc["extraction"] != "none":
            self.radio("extractionadditional", "Yes, authors" if dc.get("contact_authors") else "No, authors")
        self.radio("extractiontype", "Yes - study" if dc.get("ipd") else "No - IPD"); self.done("Data extraction")
        self.item("Study risk of bias or quality assessment")
        if dc.get("rob_tools"):
            self.radio("robtype", "Risk of bias/study quality will be assessed")
            for tool in dc["rob_tools"]: self.tick(tool)
            self.radio("robmethod", RADIO["rob_method"][dc["rob_method"]])
            self.radio("robadditional", "Yes, additional" if dc.get("rob_additional_info") else "No, additional")
        else:
            self.radio("robtype", "Risk of bias/study quality will not be assessed")
        self.done("Study risk of bias")
        self.item("Reporting bias assessment"); self.radio("biastype", "Yes" if dc.get("reporting_bias") else "No")
        if dc.get("reporting_bias"): t(dc.get("reporting_bias_text", ""))
        self.done("Reporting bias assessment")
        self.item("Certainty assessment"); self.radio("certaintytype", "Yes" if dc.get("certainty") else "No")
        if dc.get("certainty"): t(dc["certainty_text"])
        self.done("Certainty assessment")
        simple("Main outcomes", d["outcomes"]["main"])
        simple("Additional outcomes", d["outcomes"].get("additional", ""))
        self.item("Strategy for data synthesis"); syn = d["synthesis"]
        self.radio("synthesisyn", "Formal synthesis" if syn.get("formal") else "No formal")
        if syn.get("formal"): t(syn["text"])
        self.done("Strategy for data synthesis")

        self.item("Stage of the review at this submission"); st = d["stage"]
        for k in ("pilot", "searching", "screening", "extraction", "rob", "synthesis"):
            self.p.locator(f"#inline-{k}-{STAGE_N[st[k]]}").check()
        self.radio("currentstatus", RADIO["status"][st["status"]]); self.done("Stage of the review")
        self.item("Publication of review results"); pub = d["publication"]
        self.radio("willpublish", "We plan to publish" if pub.get("will_publish") else "We do not plan")
        if pub.get("will_publish"): self.tags(pub.get("languages", []))
        self.done("Publication of review results")

        self.team()
        simple("Review affiliation", d["affiliation"]["text"])
        self.item("Funding source"); self.radio("fundingtype", RADIO["funding"][d["funding"]["type"]])
        t(d["funding"].get("details", "")); self.done("Funding source")
        self.item("Peer review"); self.radio("peerreviewed", "Peer reviewed" if d["peer_review"].get("peer_reviewed") else "Not peer reviewed"); self.done("Peer review")
        simple("Additional information", d.get("additional", {}).get("info", ""))
        self.item("Review conflict of interest"); c = d["conflict"]
        self.radio("conflict", "Other potential" if c.get("declare") else "No other potential")
        if c.get("declare"): t(c["text"])
        self.done("Review conflict of interest")
        self.mesh()
        self.similar()   # last: PROSPERO matches on title, question, tags and keywords

    def member_form(self, m: dict) -> None:
        for ph, key in (("First name", "first"), ("Last name", "last"), ("email address", "email"),
                        ("Institution/Organisation", "organisation"), ("ORCID", "orcid")):
            box = self.p.locator(f'input[placeholder="{ph}"]')
            if m.get(key) and box.is_enabled() and box.input_value() != m[key]:
                box.fill(m[key])
        self.p.select_option("select[name=title]", label=m["title"])
        self.p.select_option("select[name=country]", label=m["country"])
        if m.get("conflict", "").strip():
            self.radio("conflictyn", "Potential conflicts"); self.text(m["conflict"])
        else:
            self.radio("conflictyn", "No potential conflicts")
        role = self.p.locator("input[name=role]")
        if role.count(): role.first.check()
        self.p.get_by_role("button", name="Check and close").click()
        self.p.wait_for_timeout(2500)

    def team(self) -> None:
        self.item("Review team members")
        for m in self.d["team"]["members"]:
            card = self.p.locator(".card-person", has_text=f"{m['first']} {m['last']}")
            if not card.count():
                self.p.get_by_text("Add a team member", exact=True).click()
                card = self.p.locator(".card-person", has_text="No name given yet")
                card.wait_for()
            card.first.locator("xpath=..").locator("svg").first.click()
            self.member_form(m)
        # guarantor / named contact default to the record owner; change them on the page if needed
        self.done("Review team members")

    def mesh(self) -> None:
        self.item("Medical Subject Headings"); m = self.d["mesh"]
        if m.get("auto"):
            self.p.get_by_role("button", name="MeSH on demand...").click()
            self.p.get_by_text("MeSH terms for this review").wait_for(timeout=240000)
        elif m.get("terms"):
            self.p.get_by_role("button", name="Enter MeSH manually").click()
            self.tags(m["terms"])
        self.done("Medical Subject Headings")

    def similar(self) -> None:
        cap = "Check for similar records already in PROSPERO"
        self.item(cap)
        if not self.d.get("similar", {}).get("check", True):
            self.radio("checksimilar", "I do not want to check"); self.done(cap); return
        self.radio("checksimilar", "Show similar")
        rows = self.p.locator(".list-group-item[data-rr-ui-event-key]")
        rows.first.wait_for(timeout=60000)
        decisions = {x["accession"]: x for x in self.d.get("similar", {}).get("decision", [])}
        missing = []
        for i in range(min(rows.count(), 3)):
            if "CHECKED" in rows.nth(i).inner_text():
                continue
            rows.nth(i).click()
            self.p.get_by_role("button", name="Save this decision").wait_for()
            link = self.p.get_by_text("View complete record in PROSPERO").get_attribute("href") or ""
            title = self.p.locator("text=Review title").locator("xpath=following::p[1]").inner_text()
            dec = next((v for k, v in decisions.items() if k[3:] in link or k in link), None) or decisions.get(title)
            if dec is None:
                missing.append(title); self.p.get_by_role("button", name="Cancel this decision").click(); continue
            if not dec.get("similar"):
                self.radio("similarreview", "This review is different")
            else:
                self.radio("similarreview", "This review is similar")
                if dec.get("proceed", True):
                    self.radio("similarreviewdetail", "I will proceed")
                    for reason in dec.get("reasons", []): self.tick(REASON_LABEL[reason])
                    if dec.get("other"): self.p.fill("textarea", dec["other"])
                else:
                    self.radio("similarreviewdetail", "I do not want to proceed")
            self.p.get_by_role("button", name="Save this decision").click()
            self.p.wait_for_timeout(2500)
        if missing:
            print("  ! similar reviews without a [[similar.decision]] in data.toml (use the title as `accession` if unsure):")
            for m in missing: print(f"      - {m}")
            self.back(); return
        self.done(cap)

    def submit(self) -> None:
        if "/register/" in self.p.url: self.back()
        self.p.get_by_role("button", name="Go to record dashboard").first.click()
        btn = self.p.get_by_role("button", name="Submit this version")
        if not btn.count():
            print("Not submitted: the record is not 100% complete."); return
        btn.click()
        self.p.wait_for_timeout(3000)
        print("Submitted for author approval (follow any confirmation dialog shown in the browser).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--submit", action="store_true", help="press 'Submit this version' at the end")
    a = ap.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("playwright is not installed: pip install playwright && playwright install chromium")
    env = Path(a.data).resolve().parent / ".env"
    for f in (Path(".env"), env):
        if f.exists():
            for line in f.read_text().splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip())
    email, pw = os.environ.get("PROSPERO_EMAIL"), os.environ.get("PROSPERO_PASSWORD")
    if not email or not pw:
        sys.exit("Set PROSPERO_EMAIL and PROSPERO_PASSWORD (.env or Codespaces secrets).")
    path = Path(a.data).resolve()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    with sync_playwright() as pw_:
        browser = pw_.chromium.launch(headless=not a.headed)
        page = browser.new_page()
        form = Form(page, data, path.parent)
        form.login(email, pw)
        form.open_record()
        form.fill()
        if a.submit:
            form.submit()
        else:
            print("Draft filled. Review it at https://www.crd.york.ac.uk/PROSPERO/myprospero, then re-run with --submit.")
        browser.close()


if __name__ == "__main__":
    main()
