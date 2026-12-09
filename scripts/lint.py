#!/usr/bin/env python3
"""Offline linter for a PROSPERO data.toml. No network, no credentials.

Usage: lint.py path/to/data.toml [--strict]
Exit code 1 when there are errors (or warnings with --strict).
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import tomllib
from pathlib import Path

# (section, key): (min_words, max_words) — the limits PROSPERO's own form enforces.
WORD_LIMITS = {
    ("review", "title"): (5, 30),
    ("review", "condition_text"): (0, 200),
    ("review", "rationale"): (5, 250),
    ("review", "objectives"): (10, 200),
    ("eligibility", "population_include"): (5, 200),
    ("eligibility", "population_exclude"): (0, 200),
    ("eligibility", "intervention_include"): (0, 200),
    ("eligibility", "intervention_exclude"): (0, 200),
    ("eligibility", "comparator_include"): (0, 200),
    ("eligibility", "comparator_exclude"): (0, 200),
    ("eligibility", "design_include"): (0, 250),
    ("eligibility", "design_exclude"): (0, 150),
    ("eligibility", "context"): (5, 250),
    ("search", "other_sources"): (0, 50),
    ("search", "other_methods_text"): (0, 50),
    ("search", "additional"): (0, 250),
    ("data_collection", "reporting_bias_text"): (0, 50),
    ("data_collection", "certainty_text"): (0, 250),
    ("outcomes", "main"): (5, 250),
    ("outcomes", "additional"): (0, 300),
    ("synthesis", "text"): (0, 500),
    ("affiliation", "text"): (1, 20),
    ("funding", "details"): (0, 50),
    ("additional", "info"): (0, 250),
    ("conflict", "text"): (0, 200),
}

ENUMS = {
    ("record", "target"): {"humans", "animals"},
    ("record", "variant"): {"Intervention"},
    ("record", "purpose"): {"live", "training"},
    ("eligibility", "comparator"): {"none", "comparator", "both"},
    ("protocol", "mode"): {"none", "doi", "upload", "unavailable"},
    ("search_strategy", "mode"): {"none", "upload", "in_protocol"},
    ("search", "screening"): {"one", "two_independent", "one_checked", "other"},
    ("data_collection", "extraction"): {"none", "one", "two_independent", "one_checked", "other"},
    ("data_collection", "rob_method"): {"two_independent", "one_checked", "one"},
    ("stage", "status"): {"ongoing", "completed", "discontinued"},
    ("funding", "type"): {"institution_supported", "unfunded_own_time", "funded"},
}
STAGES = ("pilot", "searching", "screening", "extraction", "rob", "synthesis")
STAGE_VALUES = {"Not started", "Started", "Completed"}
DATABASES = {
    "ASSIA", "CDSR", "CENTRAL", "CINAHL", "Clinicaltrials.gov", "CNKI", "Embase", "ERIC",
    "Google Scholar", "LILACS", "MEDLINE", "PsycINFO", "PubMed", "SCIE", "Scopus", "SSCI",
}
OTHER_METHODS = {
    "contacting authors", "reference list checking", "searching conference proceedings",
    "searching dissertation and thesis databases", "searching trial or study registers", "snowballing",
}
ROB_TOOLS = {
    "AMSTAR-2", "Cochrane RoB-1", "Cochrane RoB-2", "Downs and Black", "JBI tools", "Newcastle-Ottawa",
    "PROBAST", "QUADAS", "QUADAS-2", "QUADAS-C", "QUAPAS", "ROBINS-E", "ROBINS-I", "ROBIS", "Other",
}
TITLES = {
    "None", "Mr", "Mrs", "Miss", "Ms", "Dr", "Professor", "Assistant Professor", "Associate Professor",
    "Mx", "Misc", "Ind",
}
SIMILAR_REASONS = {"population", "intervention", "outcomes", "uptodate", "methods", "coi"}
PLACEHOLDER = re.compile(r"TO BE CONFIRMED|待確認|\bTBD\b|\bTODO\b|\bXXX\b|lorem ipsum|\[(?:Department|Institution|Name|Email|Funder|Your [^\]]*)\]", re.I)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CJK = re.compile(r"[　-〿㐀-鿿＀-￯]")


def words(s: str) -> int:
    return len((s or "").split())


def orcid_ok(o: str) -> bool:
    digits = o.replace("-", "")
    if not re.fullmatch(r"\d{15}[\dX]", digits):
        return False
    total = 0
    for ch in digits[:15]:
        total = (total + int(ch)) * 2
    check = (12 - total % 11) % 11
    return digits[15] == ("X" if check == 10 else str(check))


def lint(d: dict, base: Path) -> tuple[list[str], list[str]]:
    err: list[str] = []
    warn: list[str] = []

    def get(sec: str, key: str, default=None):
        return d.get(sec, {}).get(key, default)

    for sec in ("record", "review", "eligibility", "timeline", "protocol", "search_strategy", "search",
                "data_collection", "outcomes", "synthesis", "stage", "publication", "team", "affiliation",
                "funding", "peer_review", "conflict", "mesh"):
        if sec not in d:
            err.append(f"[{sec}] section is missing")

    for (sec, key), (lo, hi) in WORD_LIMITS.items():
        v = get(sec, key, "")
        if not isinstance(v, str):
            err.append(f"{sec}.{key}: must be text")
            continue
        n = words(v)
        if n < lo:
            err.append(f"{sec}.{key}: {n} words, PROSPERO needs at least {lo}")
        if n > hi:
            err.append(f"{sec}.{key}: {n} words, PROSPERO allows at most {hi}")

    for (sec, key), allowed in ENUMS.items():
        v = get(sec, key)
        if v is not None and v not in allowed:
            err.append(f"{sec}.{key}: {v!r} is not one of {sorted(allowed)}")

    # every text value: placeholders and non-English text (PROSPERO records must be in English)
    def walk(o, path):
        if isinstance(o, str):
            if PLACEHOLDER.search(o):
                err.append(f"{path}: contains an unfilled placeholder ({PLACEHOLDER.search(o).group(0)!r})")
            if CJK.search(o):
                err.append(f"{path}: contains non-English characters; PROSPERO records must be in English")
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")
    walk(d, "")

    # review basics
    if len(get("review", "keywords", [])) < 3:
        err.append("review.keywords: PROSPERO needs three or more keywords")
    if not get("review", "condition_tags") and not get("review", "condition_text", "").strip():
        err.append("review: give condition_tags or condition_text")
    if not get("review", "countries"):
        err.append("review.countries: at least one country")

    # eligibility
    if not get("eligibility", "intervention_tags") and not get("eligibility", "intervention_include", "").strip():
        err.append("eligibility: give intervention_tags or intervention_include")
    if get("eligibility", "comparator") in ("comparator", "both"):
        if not get("eligibility", "comparator_tags") and not get("eligibility", "comparator_include", "").strip():
            err.append("eligibility: give comparator_tags or comparator_include")
    if not (get("eligibility", "randomized") or get("eligibility", "nonrandomized")):
        err.append("eligibility: at least one of randomized / nonrandomized must be true")

    # timeline
    start, end = get("timeline", "start"), get("timeline", "end")
    for name, v in (("start", start), ("end", end)):
        if not isinstance(v, dt.date):
            err.append(f"timeline.{name}: must be a TOML date like 2027-01-31 (no quotes)")
    if isinstance(start, dt.date) and isinstance(end, dt.date):
        if end <= start:
            err.append("timeline: end must be after start")
        if (end - start).days < 60:
            warn.append(f"timeline: {(end - start).days} days from start to end is very short for a systematic review; "
                        "PROSPERO acts on inaccurate completion dates")

    # stage — PROSPERO refuses first registration once data extraction has started
    for k in STAGES:
        v = get("stage", k)
        if v not in STAGE_VALUES:
            err.append(f"stage.{k}: {v!r} is not one of {sorted(STAGE_VALUES)}")
    if get("stage", "extraction") == "Completed" or get("stage", "rob") != "Not started" or get("stage", "synthesis") != "Not started":
        err.append("stage: PROSPERO does not accept a first registration once the review has progressed beyond data extraction")
    elif get("stage", "extraction") == "Started":
        warn.append("stage.extraction is 'Started': reviews must be registered before data extraction starts")
    if get("stage", "status") == "completed":
        err.append("stage.status: a completed review must not be registered")

    # protocol / search strategy files
    for kind in ("protocol", "search_strategy"):
        cfg = d.get(kind, {})
        if cfg.get("mode") == "upload":
            f = cfg.get("file", "auto")
            if f != "auto":
                p = (base / f)
                if not p.exists():
                    err.append(f"{kind}.file: {f} not found next to data.toml")
                elif p.suffix.lower() not in (".pdf", ".md"):
                    err.append(f"{kind}.file: must be 'auto', a .md or a .pdf")
    if get("protocol", "mode") == "doi" and not get("protocol", "doi"):
        err.append("protocol.doi: required when protocol.mode = 'doi'")
    if get("search_strategy", "mode") == "upload" and get("search_strategy", "file", "auto") == "auto":
        if not d.get("search_strategy", {}).get("query"):
            err.append("search_strategy: file = 'auto' needs at least one [[search_strategy.query]]")
    if get("search_strategy", "mode") == "in_protocol" and get("protocol", "mode") not in ("doi", "upload"):
        err.append("search_strategy.mode = 'in_protocol' needs a published or uploaded protocol")
    if get("protocol", "mode") == "none":
        warn.append("protocol.mode = 'none': PROSPERO advises writing a protocol before the review starts")

    # search
    if not (get("search", "published") or get("search", "unpublished")):
        err.append("search: at least one of published / unpublished must be true")
    dbs = get("search", "databases", [])
    for x in dbs:
        if x not in DATABASES:
            err.append(f"search.databases: {x!r} is not a PROSPERO option {sorted(DATABASES)}; put it in other_sources")
    if not dbs and not get("search", "other_sources", "").strip():
        err.append("search: give databases or other_sources")
    for x in get("search", "other_methods", []):
        if x not in OTHER_METHODS:
            err.append(f"search.other_methods: {x!r} is not one of {sorted(OTHER_METHODS)}")

    # data collection
    for x in get("data_collection", "rob_tools", []):
        if x not in ROB_TOOLS:
            err.append(f"data_collection.rob_tools: {x!r} is not one of {sorted(ROB_TOOLS)}")
    if get("data_collection", "certainty") and words(get("data_collection", "certainty_text", "")) < 5:
        err.append("data_collection.certainty_text: at least 5 words when certainty = true")
    if get("synthesis", "formal") and words(get("synthesis", "text", "")) < 30:
        err.append("synthesis.text: at least 30 words when formal = true")
    if get("conflict", "declare") and words(get("conflict", "text", "")) < 10:
        err.append("conflict.text: at least 10 words when declare = true")

    # team
    members = d.get("team", {}).get("members", [])
    emails = [m.get("email", "") for m in members]
    if len(members) < 2:
        err.append("team: PROSPERO needs at least two core team members")
    if len(set(e.lower() for e in emails)) != len(emails):
        err.append("team: two members share an email address")
    for i, m in enumerate(members):
        who = f"team.members[{i}] ({m.get('first', '?')} {m.get('last', '?')})"
        for k in ("title", "first", "last", "email", "organisation", "country"):
            if not str(m.get(k, "")).strip():
                err.append(f"{who}: {k} is required")
        if m.get("title") and m["title"] not in TITLES:
            err.append(f"{who}: title {m['title']!r} is not one of {sorted(TITLES)}")
        if m.get("email") and not EMAIL.match(m["email"]):
            err.append(f"{who}: {m['email']!r} is not an email address")
        if m.get("orcid") and not orcid_ok(m["orcid"]):
            err.append(f"{who}: ORCID {m['orcid']!r} fails the ORCID checksum")
        c = m.get("conflict", "")
        if c and not 5 <= words(c) <= 100:
            err.append(f"{who}: conflict must be 5-100 words (or empty for none), got {words(c)}")
        if "conflict" not in m:
            warn.append(f"{who}: no conflict key; will be declared as 'no potential conflicts of interest'")
    for role in ("guarantor", "contact"):
        v = d.get("team", {}).get(role)
        if v not in emails:
            err.append(f"team.{role}: {v!r} must be the email of one of team.members")
    g = next((m for m in members if m.get("email") == d.get("team", {}).get("guarantor")), None)
    if g and not g.get("orcid"):
        warn.append("team: the record owner needs an ORCID on their PROSPERO account to create records")

    # funding
    if get("funding", "type") == "funded" and not get("funding", "details", "").strip():
        err.append("funding.details: name the funder when type = 'funded'")

    # mesh
    if not get("mesh", "auto") and not get("mesh", "terms"):
        warn.append("mesh: auto = false and no terms; the MeSH section will be left empty")

    # similar-review decisions
    for i, dec in enumerate(d.get("similar", {}).get("decision", [])):
        who = f"similar.decision[{i}]"
        if not re.fullmatch(r"CRD\d+", str(dec.get("accession", ""))):
            err.append(f"{who}: accession must look like CRD420261234567")
        if dec.get("similar") and dec.get("proceed", True):
            bad = set(dec.get("reasons", [])) - SIMILAR_REASONS
            if bad:
                err.append(f"{who}: unknown reasons {sorted(bad)}; allowed {sorted(SIMILAR_REASONS)}")
            if not dec.get("reasons") and not dec.get("other", "").strip():
                err.append(f"{who}: give reasons or other text for proceeding despite a similar review")
    return err, warn


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("data")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    a = ap.parse_args()
    path = Path(a.data).resolve()
    try:
        d = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"{path.name}: not valid TOML: {e}")
    err, warn = lint(d, path.parent)
    for w in warn:
        print(f"warning: {w}")
    for e in err:
        print(f"error:   {e}")
    print(f"{path.name}: {len(err)} error(s), {len(warn)} warning(s)")
    sys.exit(1 if err or (a.strict and warn) else 0)


if __name__ == "__main__":
    main()
