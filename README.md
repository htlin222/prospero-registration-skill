<div align="center">

# prospero-registration-skill

### Register a systematic review on PROSPERO from one `data.toml` — no browser, no clicking

Browser-free command-line client and AI-agent skill for [**PROSPERO**](https://www.crd.york.ac.uk/PROSPERO/), the international prospective register of systematic reviews. One declarative file becomes a complete, lint-checked PROSPERO draft: protocol PDF, search strategy, all 45 form items, and the similar-reviews check — filled over the register's own JSON API.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-%E2%89%A53.11-3776AB.svg?logo=python&logoColor=white)](https://www.python.org)
[![Dependencies: stdlib only](https://img.shields.io/badge/dependencies-stdlib%20only-success.svg)](scripts/)
[![Browser-free](https://img.shields.io/badge/browser-not%20required-success.svg)](docs/API_NOTES.md)
[![Playwright fallback](https://img.shields.io/badge/fallback-Playwright-2EAD33.svg?logo=playwright&logoColor=white)](scripts/prospero_browser.py)
[![AI-agent skill](https://img.shields.io/badge/AI%20agent-SKILL.md-8A2BE2.svg)](SKILL.md)
<br>
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](https://github.com/htlin222/prospero-registration-skill/pulls)
[![GitHub stars](https://img.shields.io/github/stars/htlin222/prospero-registration-skill?style=social)](https://github.com/htlin222/prospero-registration-skill/stargazers)
[![GitHub issues](https://img.shields.io/github/issues/htlin222/prospero-registration-skill.svg)](https://github.com/htlin222/prospero-registration-skill/issues)
[![Last commit](https://img.shields.io/github/last-commit/htlin222/prospero-registration-skill.svg)](https://github.com/htlin222/prospero-registration-skill/commits/main)

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/htlin222/prospero-registration-skill?quickstart=1)

</div>

---

> **TL;DR** — PROSPERO's web form has 45 items across a dozen sections. This tool reads one commented `data.toml`, checks it offline, builds the protocol and search-strategy PDFs from it, logs in, and fills every item through PROSPERO's JSON API. It **never submits by accident**, and ships a Playwright fallback for when the API changes.

## Why

Registering a systematic review or network meta-analysis on PROSPERO means retyping the same protocol into a long, stateful web form, then manually assessing the register's "similar reviews" list before it will let you proceed. This project makes the registration **a reviewable text file in version control** instead:

- 🗂️ **One source of truth** — every PROSPERO field is a documented key in `data.toml`, with its word limit and allowed options inline.
- ✅ **Offline linter** — word limits, option values, ORCID checksums, team rules, dates, placeholders and non-English text, before anything touches the network.
- 🌐 **No browser** — Python 3.11+ standard library talking to PROSPERO's JSON API; the preview HTML the register stores is rebuilt exactly as its own JavaScript does.
- 🧾 **PDFs from the same file** — the protocol and search strategy are generated from `data.toml`, so the uploaded documents always match the registration.
- 🛟 **Browser fallback** — a Playwright script fills the identical web form if the API ever changes.
- 🤖 **Agent-ready** — `SKILL.md` lets Claude Code (or any skill-aware agent) run the whole workflow.

## Pipeline

```mermaid
flowchart LR
    A["📄 data.toml<br/><sub>single source of truth</sub>"] --> B{"lint<br/><sub>offline</sub>"}
    B -- errors --> A
    B -- clean --> C["📑 protocol.pdf<br/>search_strategy.pdf"]
    C --> D["similar<br/><sub>read registered reviews</sub>"]
    D --> E["run<br/><sub>create draft · fill 45 items</sub>"]
    E --> F["👤 you review<br/><sub>on crd.york.ac.uk</sub>"]
    F --> G["submit --yes<br/><sub>locks the record</sub>"]
    G --> H["✉️ co-author approval"]
    H --> I["🌍 published<br/><sub>CRD number</sub>"]

    classDef file fill:#e7f0ff,stroke:#3776AB,color:#0b3d6b;
    classDef gate fill:#fff4e6,stroke:#d9822b,color:#7a3e00;
    classDef human fill:#eafbea,stroke:#2e9e2e,color:#14521a;
    class A,C file;
    class B,D gate;
    class F,H human;
```

> PROSPERO is a public register. Everything you submit is published under your team's names, and PROSPERO treats inaccurate entries as research misconduct. This tool types for you; it does not decide for you. **Register only real reviews, before data extraction starts, with co-authors who have agreed to be named.**

## Quick start

```bash
git clone https://github.com/htlin222/prospero-registration-skill
cd prospero-registration-skill

cp .env.example .env                 # PROSPERO_EMAIL and PROSPERO_PASSWORD
cp data.example.toml data.toml       # describe your review

python scripts/lint.py data.toml             # offline check
python scripts/prospero.py similar data.toml # read PROSPERO's closest registered reviews
python scripts/prospero.py run data.toml     # create and fill the draft (never submits)
python scripts/prospero.py status data.toml  # progress
python scripts/prospero.py submit data.toml --yes   # only when every co-author has agreed
```

Building the PDFs needs [`pandoc`](https://pandoc.org) and [`typst`](https://typst.app) (`brew install pandoc typst`). To upload your own documents instead, point `[protocol] file` and `[search_strategy] file` at a `.pdf`.

You need a PROSPERO account with an ORCID attached, and the ORCID's registered email must be the account's email.

## Open in GitHub Codespaces — register without typing a password

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/htlin222/prospero-registration-skill?quickstart=1)

The dev container installs `pandoc` and `typst` and reads your credentials from Codespaces secrets, so inside a codespace `python scripts/prospero.py run data.toml` works with no `.env`.

**If you forked this repository**, add the two secrets to your fork first:

1. On your fork: **Settings → Secrets and variables → Codespaces → New repository secret**
2. Add `PROSPERO_EMAIL` (your PROSPERO login email)
3. Add `PROSPERO_PASSWORD` (your PROSPERO password)
4. **Code → Codespaces → Create codespace on main**

Or from a terminal with the [GitHub CLI](https://cli.github.com):

```bash
gh secret set PROSPERO_EMAIL    --app codespaces --repo YOU/prospero-registration-skill
gh secret set PROSPERO_PASSWORD --app codespaces --repo YOU/prospero-registration-skill
```

To reuse the same credentials in every repository you own, set them once under **github.com → Settings → Codespaces → Secrets** instead. Codespaces secrets are encrypted, never appear in the repository, and are not passed to forks. A codespace that was already running when you add them must be restarted.

## Commands

| Command | What it does |
|---|---|
| `scripts/lint.py data.toml [--strict]` | Offline checks; `--strict` turns warnings into errors |
| `scripts/render_docs.py data.toml` | Build `build/protocol.pdf` and `build/search_strategy.pdf` |
| `scripts/prospero.py login` | Check the credentials |
| `scripts/prospero.py similar data.toml` | List similar registered reviews |
| `scripts/prospero.py run data.toml` | Create or update the draft; **never submits** |
| `scripts/prospero.py status data.toml` | Progress and co-author approvals |
| `scripts/prospero.py submit data.toml --yes` | Submit for co-author approval |
| `scripts/prospero_browser.py data.toml [--headed] [--submit]` | Fallback: fill the web form with Playwright |

## Similar reviews

PROSPERO compares your title, question and tags with registered reviews and makes you assess the three closest before it will let you register. `prospero.py similar` prints them; you answer in `data.toml`:

```toml
[[similar.decision]]
accession = "CRD42023425760"
similar = true
proceed = true
reasons = ["population", "uptodate"]   # population | intervention | outcomes | uptodate | methods | coi
other = "How your review differs."

[[similar.decision]]
accession = "CRD420261444569"
similar = false
```

Read them properly. If someone has already registered your review, that is worth knowing before you start.

## Files

| Path | Purpose |
|---|---|
| `data.example.toml` | Template for `data.toml`, every field documented |
| `scripts/lint.py` | Offline linter |
| `scripts/render_docs.py` | Protocol and search-strategy PDFs from `data.toml` |
| `scripts/prospero.py` | Command line: `login`, `similar`, `run`, `status`, `submit` |
| `scripts/client.py`, `scripts/registration.py` | HTTP session and the `data.toml` → form mapping |
| `scripts/previews.py` | Rebuilds the preview HTML the website generates in JavaScript |
| `scripts/prospero_browser.py` | Playwright fallback |
| `docs/API_NOTES.md` | The endpoints, as observed from the website |
| `SKILL.md` | Instructions for AI agents |

`data.toml`, `records/`, `build/` and `.env` are git-ignored: they hold unpublished protocols, colleagues' email addresses and credentials.

## Limitations

- Intervention reviews of human studies only (the only type PROSPERO currently offers).
- Search language and date restrictions, funder pick-lists and living-review fields are not automated; set them on the website.
- The API is undocumented and was worked out from the website (release 2.0.42). If PROSPERO changes it, use the browser fallback and open an issue.
- The Playwright fallback has had a smoke test (login, open draft, open/close items) but not a full end-to-end run; `submit` and the Codespaces image have not been exercised against a live submission.
- Co-authors approve through links emailed to them; nobody can approve on their behalf.

## Citation

If you use this project, please cite it. Metadata lives in [`CITATION.cff`](CITATION.cff) (GitHub shows a **"Cite this repository"** button in the sidebar) and [`citation.bib`](citation.bib).

```bibtex
@software{lin2026prosperoregistrationskill,
  author  = {Lin, Hsieh-Ting},
  title   = {prospero-registration-skill: Browser-free PROSPERO systematic-review registration from one data.toml},
  year    = {2026},
  url     = {https://github.com/htlin222/prospero-registration-skill},
  version = {0.1.0}
}
```

<details>
<summary>AMA format</summary>

Lin H-T. *prospero-registration-skill: Browser-free PROSPERO systematic-review registration from one data.toml*. Version 0.1.0. Published online 2026. https://github.com/htlin222/prospero-registration-skill

</details>

<details>
<summary>APA format</summary>

Lin, H.-T. (2026). *prospero-registration-skill: Browser-free PROSPERO systematic-review registration from one data.toml* (Version 0.1.0) [Computer software]. https://github.com/htlin222/prospero-registration-skill

</details>

CSL styles for reference managers are in [`csl/`](csl/) (AMA 11th, APA 7th).

## License

[MIT](LICENSE) © 2026 Hsieh-Ting Lin. Not affiliated with PROSPERO, the Centre for Reviews and Dissemination, or the University of York.

---

<div align="center">

![PROSPERO](https://img.shields.io/badge/PROSPERO-registration-0b3d6b)
![Systematic review](https://img.shields.io/badge/systematic-review-3776AB)
![Meta-analysis](https://img.shields.io/badge/meta--analysis-3776AB)
![Network meta-analysis](https://img.shields.io/badge/network-meta--analysis-3776AB)
![PRISMA](https://img.shields.io/badge/PRISMA-2020-2e9e2e)
![Evidence synthesis](https://img.shields.io/badge/evidence-synthesis-2e9e2e)
![Protocol registration](https://img.shields.io/badge/protocol-registration-d9822b)
![Reproducible research](https://img.shields.io/badge/reproducible-research-8A2BE2)

</div>
