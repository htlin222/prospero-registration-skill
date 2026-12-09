---
name: prospero-registration
description: Register a systematic review on PROSPERO (crd.york.ac.uk) from one data.toml file, without a browser. Lints the data offline, builds the protocol and search-strategy PDFs, creates the draft record, fills all 45 form items over PROSPERO's JSON API, checks similar registered reviews, and reports progress. Use when the user wants to register, pre-register or draft a PROSPERO record, turn a protocol or PICO into a PROSPERO registration, check a PROSPERO draft's status, or says "PROSPERO", "CRD42", "註冊 systematic review", "登記 PROSPERO".
---

# PROSPERO registration

One file, `data.toml`, is the single source of truth for one review. The scripts turn it into a complete PROSPERO draft. Python 3.11+, standard library only; `pandoc` and `typst` are needed only to build PDFs.

## Rules that are not negotiable

PROSPERO is a public register and treats inaccurate entries as research misconduct. So:

- **Never invent content.** Review stage, dates, funding, conflicts of interest and team membership come from the user. If the user has not said, ask; do not fill a plausible default.
- **Never add a person without their agreement.** Every named team member receives an approval email and must approve before publication.
- **Never submit without an explicit instruction from the user in this conversation.** `run` stops at a complete draft. `submit` needs `--yes`, locks the record and emails every co-author.
- **Never print credentials.** Read `PROSPERO_EMAIL` / `PROSPERO_PASSWORD` from the environment or `.env`; do not echo them, and do not commit `.env`, `data.toml` or `records/`.
- Data extraction must not have started. PROSPERO refuses reviews that are already under way, and the linter enforces this.

## Workflow

1. **Write `data.toml`.** Copy `data.example.toml` and fill it from the user's protocol. Every field is commented with its options and word limits. Text must be in English. Leave anything the user has not confirmed out and ask.
2. **Lint.** `python scripts/lint.py data.toml` — checks required fields, word limits, option values, team rules, ORCID checksums, dates, placeholders and non-English text. Fix every error; read every warning to the user.
3. **Find similar reviews.** `python scripts/prospero.py similar data.toml` lists PROSPERO's closest registered reviews. The top three each need a `[[similar.decision]]`. Show them to the user and record the user's decision and reasons; a near-duplicate is a reason to stop and talk, not to tick a box.
4. **Fill the draft.** `python scripts/prospero.py run data.toml` logs in, creates the record if `record.recordversion` is empty (and writes the id back), builds and uploads the PDFs, and saves every item. It is safe to re-run after editing `data.toml`.
5. **Report.** Give the user the CRD number, the completion percentage, every `note:` line, and anything left in progress. Ask them to read the draft at <https://www.crd.york.ac.uk/PROSPERO/myprospero>.
6. **Submit only when told to.** `python scripts/prospero.py submit data.toml --yes`, then `status` to follow co-author approvals.

## Commands

| Command | What it does |
|---|---|
| `scripts/lint.py data.toml [--strict]` | Offline checks; `--strict` turns warnings into errors |
| `scripts/render_docs.py data.toml` | Build `build/protocol.pdf` and `build/search_strategy.pdf` |
| `scripts/prospero.py login` | Check the credentials |
| `scripts/prospero.py similar data.toml` | List similar registered reviews |
| `scripts/prospero.py run data.toml` | Create or update the draft; never submits |
| `scripts/prospero.py status data.toml` | Progress and co-author approvals |
| `scripts/prospero.py submit data.toml --yes` | Submit for co-author approval |
| `scripts/prospero_browser.py data.toml [--headed] [--submit]` | Fallback: fill the web form with Playwright |

## Credentials

`PROSPERO_EMAIL` and `PROSPERO_PASSWORD`, from (in order) the environment, `./.env`, the folder of `data.toml`, the skill folder. In GitHub Codespaces they come from Codespaces secrets (see README). With 1Password: `PROSPERO_EMAIL="op://Vault/Item/username" PROSPERO_PASSWORD="op://Vault/Item/password" op run -- python scripts/prospero.py run data.toml`.

The account needs an ORCID whose registered email matches the account email, or PROSPERO will not create records.

## Protocol and search strategy

`[protocol] file = "auto"` and `[search_strategy] file = "auto"` build the PDFs from `data.toml` itself, so the uploaded documents always match the registration. Point `file` at your own `.md` or `.pdf` to upload that instead. An existing upload is kept on re-runs unless `reupload = true`.

## When something fails

- **`data.toml has errors`**: nothing was sent. Fix what the linter lists.
- **An item is "left in progress"**: the `note:` lines say why, usually undecided similar reviews or a tag that is not in the vocabulary.
- **`PICO tag ... is not in the Cochrane vocabulary`**: use one of the suggested labels, or drop the tag and rely on the text field.
- **`save refused` or HTTP errors on every item**: PROSPERO has probably changed its API. Use the browser fallback (`pip install playwright && playwright install chromium`), then compare with `docs/API_NOTES.md`. The fallback has had less testing than the HTTP path: run it `--headed` and watch.
- **Language or date restrictions on the search** are not automated: set those two items on the website.

## How it works

`docs/API_NOTES.md` documents the endpoints. Each form item is one `GET record/section` and one `POST record/section`; the server stores the preview HTML the client sends, so `scripts/previews.py` rebuilds it exactly as the website's JavaScript does.
