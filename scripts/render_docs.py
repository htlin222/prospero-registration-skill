#!/usr/bin/env python3
"""Build the protocol and search-strategy PDFs from data.toml (the SSOT).

Usage: render_docs.py path/to/data.toml [--out DIR]
Needs pandoc and typst on PATH (both are in the devcontainer).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

DB_LABELS = {
    "CENTRAL": "Cochrane Central Register of Controlled Trials (CENTRAL)",
    "SCIE": "Web of Science Core Collection (Science Citation Index Expanded)",
    "Clinicaltrials.gov": "ClinicalTrials.gov",
}


def _p(text: str) -> str:
    """TOML multi-line text -> markdown paragraphs."""
    return "\n\n".join(line.strip() for line in (text or "").strip().splitlines() if line.strip())


def _front(title: str, d: dict, version: str) -> str:
    esc = d["review"]["title"].replace('"', '\\"')
    return f'---\ntitle: "{title}"\nsubtitle: "{esc}"\ndate: "{version}"\n---\n\n'


def _sources(d: dict) -> str:
    s = d["search"]
    out = ["The following sources will be searched from inception to the date of the final search:\n"]
    out += [f"- {DB_LABELS.get(x, x)}" for x in s.get("databases", [])]
    if s.get("other_sources"):
        out.append(f"- {s['other_sources'].strip()}")
    if s.get("other_methods_text"):
        out.append("\n" + _p(s["other_methods_text"]))
    lang = "No language restrictions will be imposed." if not s.get("language_restrictions") else "Language restrictions apply."
    date = "No publication date restrictions will be imposed." if not s.get("date_restrictions") else "Date restrictions apply."
    out.append(f"\n{lang} {date}")
    return "\n".join(out)


def _queries(d: dict) -> str:
    out = []
    for q in d.get("search_strategy", {}).get("query", []):
        out.append(f"## {q['name']}\n\n```\n{q['text'].strip()}\n```\n")
    return "\n".join(out)


def search_strategy_md(d: dict) -> str:
    ss = d.get("search_strategy", {})
    md = _front("Search Strategy", d, ss.get("version", "Version 1.0"))
    md += "# Information sources\n\n" + _sources(d) + "\n\n# Search strategies\n\n" + _queries(d)
    if ss.get("notes"):
        md += "\n# Adaptation and updating\n\n" + _p(ss["notes"]) + "\n"
    return md


def protocol_md(d: dict) -> str:
    r, e, dc, o = d["review"], d["eligibility"], d["data_collection"], d["outcomes"]
    members = d["team"]["members"]
    guar = d["team"].get("guarantor")
    names = ", ".join(
        f"{m['first']} {m['last']}" + (" (guarantor)" if m["email"] == guar else "") for m in members
    )
    md = _front("Review Protocol", d, d.get("protocol", {}).get("version", "Version 1.0"))
    md += f"# Review team\n\n{names}. {d['affiliation']['text']}.\n\n"
    md += "# 1. Background and rationale\n\n" + _p(r["rationale"]) + "\n\n"
    md += "# 2. Review question and objectives\n\n" + _p(r["objectives"]) + "\n\n"
    md += "# 3. Eligibility criteria\n\n"
    for head, key in [
        ("Population — inclusion", "population_include"),
        ("Population — exclusion", "population_exclude"),
        ("Intervention — inclusion", "intervention_include"),
        ("Intervention — exclusion", "intervention_exclude"),
        ("Comparator", "comparator_include"),
        ("Study design — inclusion", "design_include"),
        ("Study design — exclusion", "design_exclude"),
        ("Context", "context"),
    ]:
        if e.get(key, "").strip():
            md += f"## {head}\n\n{_p(e[key])}\n\n"
    md += "# 4. Information sources and search strategy\n\n" + _sources(d) + "\n\n" + _queries(d) + "\n"
    if d["search"].get("additional"):
        md += "# 5. Study selection\n\n" + _p(d["search"]["additional"]) + "\n\n"
    md += "# 6. Data extraction, risk of bias and certainty of evidence\n\n"
    md += f"Data extraction: {dc['extraction'].replace('_', ' ')}. "
    md += f"Risk of bias tools: {', '.join(dc.get('rob_tools', [])) or 'none'} ({dc['rob_method'].replace('_', ' ')}).\n\n"
    if dc.get("reporting_bias_text"):
        md += _p(dc["reporting_bias_text"]) + "\n\n"
    if dc.get("certainty_text"):
        md += _p(dc["certainty_text"]) + "\n\n"
    md += "# 7. Outcomes\n\n## Main outcome\n\n" + _p(o["main"]) + "\n\n"
    if o.get("additional", "").strip():
        md += "## Additional outcomes\n\n" + _p(o["additional"]) + "\n\n"
    md += "# 8. Data synthesis\n\n" + _p(d["synthesis"].get("text", "No formal synthesis is planned.")) + "\n\n"
    st, tl = d["stage"], d["timeline"]
    md += f"# 9. Review stage and timeline\n\nAnticipated start date: {tl['start']}. Anticipated completion date: {tl['end']}.\n\n"
    md += "| Stage | Status |\n|---|---|\n" + "".join(
        f"| {lab} | {st[k]} |\n"
        for lab, k in [
            ("Pilot work", "pilot"), ("Formal searching", "searching"), ("Screening", "screening"),
            ("Data extraction", "extraction"), ("Risk of bias assessment", "rob"), ("Data synthesis", "synthesis"),
        ]
    ) + "\n"
    md += "# 10. Funding and conflicts of interest\n\n" + _p(d["funding"].get("details", "")) + "\n\n"
    if d.get("conflict", {}).get("declare"):
        md += _p(d["conflict"]["text"]) + "\n\n"
    if d.get("additional", {}).get("info"):
        md += "# 11. Additional information\n\n" + _p(d["additional"]["info"]) + "\n"
    return md


def to_pdf(md: str, pdf: Path) -> Path:
    for tool in ("pandoc", "typst"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found on PATH (needed to build {pdf.name}); install it or supply a .pdf in data.toml")
    src = pdf.with_suffix(".md")
    src.write_text(md, encoding="utf-8")
    subprocess.run(
        ["pandoc", str(src), "-o", str(pdf), "--pdf-engine=typst", "-V", "papersize=a4", "-V", "fontsize=10pt"],
        check=True,
    )
    return pdf


def resolve(d: dict, kind: str, base: Path, out: Path) -> Path | None:
    """Return the PDF path for kind in {'protocol','search_strategy'}, building it if needed."""
    cfg = d.get(kind, {})
    if cfg.get("mode") != "upload":
        return None
    f = cfg.get("file", "auto")
    out.mkdir(parents=True, exist_ok=True)
    if f == "auto":
        md = protocol_md(d) if kind == "protocol" else search_strategy_md(d)
        return to_pdf(md, out / f"{kind}.pdf")
    path = (base / f).resolve()
    if path.suffix.lower() == ".pdf":
        return path
    return to_pdf(path.read_text(encoding="utf-8"), out / f"{kind}.pdf")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("data")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    data = Path(a.data).resolve()
    d = tomllib.loads(data.read_text(encoding="utf-8"))
    out = Path(a.out) if a.out else data.parent / "build"
    for kind in ("protocol", "search_strategy"):
        p = resolve(d, kind, data.parent, out)
        print(f"{kind}: {p if p else 'not uploaded (mode != upload)'}")


if __name__ == "__main__":
    main()
