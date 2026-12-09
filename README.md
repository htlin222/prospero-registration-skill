# prospero-registration-skill

Register a systematic review on [PROSPERO](https://www.crd.york.ac.uk/PROSPERO/) from one `data.toml` file, without opening a browser.

```
data.toml ──► lint ──► protocol.pdf + search_strategy.pdf ──► PROSPERO draft (45/45 items) ──► you review ──► submit
```

- **One source of truth.** Everything PROSPERO asks is a commented field in `data.toml`.
- **Offline linter.** Word limits, option values, team rules, ORCID checksums, dates, placeholders.
- **No browser.** Python 3.11+ standard library talking to PROSPERO's own JSON API.
- **Never submits by accident.** `run` stops at a complete draft; `submit` needs `--yes`.
- **Browser fallback.** A Playwright script fills the same form if the API changes.
- **Agent skill.** `SKILL.md` lets Claude Code (or any agent that reads skills) run the workflow.

> PROSPERO is a public register. Everything you submit is published under your team's names, and PROSPERO treats inaccurate entries as research misconduct. This tool types for you; it does not decide for you. Register only real reviews, before data extraction starts, with co-authors who have agreed to be named.

## Quick start

```bash
git clone https://github.com/htlin222/prospero-registration-skill && cd prospero-registration-skill
cp .env.example .env                 # PROSPERO_EMAIL and PROSPERO_PASSWORD
cp data.example.toml data.toml       # describe your review

python scripts/lint.py data.toml             # offline check
python scripts/prospero.py similar data.toml # read PROSPERO's closest registered reviews
python scripts/prospero.py run data.toml     # create and fill the draft
python scripts/prospero.py status data.toml  # progress
python scripts/prospero.py submit data.toml --yes   # only when every co-author has agreed
```

Building the PDFs needs [`pandoc`](https://pandoc.org) and [`typst`](https://typst.app) (`brew install pandoc typst`). To upload your own documents instead, point `[protocol] file` and `[search_strategy] file` at a `.pdf`.

You need a PROSPERO account with an ORCID attached. The ORCID's registered email must be the account's email.

## GitHub Codespaces: register without typing a password

The dev container installs pandoc and typst and reads your credentials from Codespaces secrets.

**If you forked this repository**, add the two secrets to your fork:

1. On your fork: **Settings → Secrets and variables → Codespaces → New repository secret**.
2. Add `PROSPERO_EMAIL` (your PROSPERO login email).
3. Add `PROSPERO_PASSWORD` (your PROSPERO password).
4. **Code → Codespaces → Create codespace on main**.

Or from a terminal:

```bash
gh secret set PROSPERO_EMAIL    --app codespaces --repo YOU/prospero-registration-skill
gh secret set PROSPERO_PASSWORD --app codespaces --repo YOU/prospero-registration-skill
```

To use the same credentials in every repository you own, set them once under your account instead: **github.com → Settings → Codespaces → Secrets**.

Inside the codespace the secrets are ordinary environment variables, so `python scripts/prospero.py run data.toml` works with no `.env`. Secrets are encrypted, never appear in the repository, and are not passed to forks. A codespace that was already running when you added them must be restarted.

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

## Similar reviews

PROSPERO compares your title, question and tags with registered reviews and makes you assess the three closest. `prospero.py similar` prints them; you answer in `data.toml`:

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

## Limits

- Intervention reviews of human studies only (the only type PROSPERO currently offers).
- Search language and date restrictions, funder pick-lists and living-review fields are not automated; set them on the website.
- The API is undocumented and was worked out from the website (release 2.0.42). If PROSPERO changes it, use the browser fallback and open an issue.
- The Playwright fallback is less tested than the HTTP path.
- Co-authors approve through links emailed to them; nobody can approve on their behalf.

## Licence

MIT. Not affiliated with PROSPERO, the Centre for Reviews and Dissemination or the University of York.
