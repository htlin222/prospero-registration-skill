# PROSPERO HTTP API notes (from bundle v2.0.42 `main.js` + captured traffic)

Legend: **[B]** read from the bundle, **[C]** confirmed by a captured request/response, **[?]** inferred / not verifiable offline.
Base URL **[B]**: `https://www.crd.york.ac.uk/PROSPERO/api/` (`Nr.prosperoURL`); uploaded files are served from
`https://www.crd.york.ac.uk/PROSPEROFILES/<name>.pdf`; public record view `https://www.crd.york.ac.uk/PROSPERO/view/<CRD no>`.

## a. Authentication

**Login [B]** — the path is `authenticate/basic`, *not* `user/authenticate/basic` (that string only occurs in a dead
comparison inside the axios error interceptor).

```
POST https://www.crd.york.ac.uk/PROSPERO/api/authenticate/basic
Content-Type: application/json
{"email": "<email>", "password": "<password>"}        # plain text, no client-side hashing/encoding
```
- Response JSON **[C]**: `{title, firstname, lastname, email, orcid, useruuid, role, token}`. On failure the body is
  `{status: 500, errormessage: "PASSWORD"|...}` with **HTTP 200** (every endpoint returns 200; read the body, not the
  status). On success the client sets `sessionStorage.token = response.token` and `sessionStorage.user = JSON.stringify(response)`.
  A missing `orcid` disables creating "live" records. The `token` JWT (`HS256`) carries `{email, role, useruuid, iat}`
  and **no `exp`** — it does not self-expire by claim.
- **Cookie [C]**: the login response sets `Set-Cookie: prospero_jwt=<JWT>; Max-Age=86400; Path=/; HttpOnly; Secure;
  SameSite=None` (confirmed by observing a real login). It is a *different* JWT from the access token, carries `{iat, exp}`,
  and expires 24 h after login — this is the effective session lifetime. Being `HttpOnly` it is invisible to page JS
  (`document.cookie`), so keep a cookie jar. All `fetch()`-based GETs send *only* the cookie + `prospero-auth-token`,
  never `prospero-access-token`; axios POSTs send both headers + the cookie.
- **What each call needs [C]** (bodies, not status codes, since all are 200): `record/getuserrecordlist` and
  `record/recorddashboard` require a **valid `prospero-access-token`** (cookie alone, or a malformed token, returns
  `{status:"error", errorcode:124205x}`); `record/section` GET is served from the **cookie** alone. Omitting the
  `prospero-auth-token` header entirely gives `errormessage: "header value undefined"`. Sending token + cookie +
  auth-token on everything is the safe rule. A second login issues a new token without invalidating the first.
- Headers:
  - axios calls (`Or.get/post`): `prospero-access-token: <sessionStorage token>`, `prospero-auth-token: btoa(String(Date.now()))`,
    plus `Cache-Control: no-cache`, `Pragma: no-cache`, `Expires: 0` (axios global defaults **[B]**; not visible in the
    capture header names, so probably not required).
  - `fetch()` calls: `prospero-auth-token: btoa(String(Date.now()))` + cookie only.
  - Safe client rule: send both headers **and** the cookie on everything.
- Other auth endpoints [B]: `POST authenticate/orcid {"orcid": <ORCID OpenID id_token>}` (same response handling);
  `GET authenticate/user` (returns the user object when sessionStorage is empty; cookie session probe);
  `POST authenticate/basic/password/reset {email}`, `PUT authenticate/basic/password/code {code}` -> `{valid, expired}`,
  `POST authenticate/basic/password/update {pwrd, code}`.
- **Logout [C]**: client-side only, no API call. Observed: it removes `sessionStorage.user` and expires the
  `prospero_jwt` cookie, but leaves `sessionStorage.token` behind (a harmless bundle quirk). **No token refresh** exists;
  when the 24 h cookie lapses, log in again. An HTTP client logs out simply by dropping its token and cookie jar.

## b. Record lifecycle

| Call | Transport | Request | Response / notes |
|---|---|---|---|
| `POST record/createrecord` | axios | `{target:"humans"\|"animals", variant:"Intervention", purpose:"live"\|"training", isliving:0\|1}` | `{status:"success", recordversion:<GUID>}`. Other variants (`dta`, `prognostic`, ...) are disabled in the UI. [B] |
| `GET record/getuserrecordlist` | axios | no params | `{results:[{RecordVersionID, Title, Purpose, utcDateCreated, utcDateLastEdited, ...}]}` [B] |
| `GET record/template` | axios | `?purpose=3048712C-3056-4DA3-A463-24D87E9E509D&recordversion=<GUID>` | `{record:{PublicationStatus, EditingStatus, TemplateName, CRDAccessionNumber, RecordTemplateID, Purpose, IsLiving}, json:[{TemplateBlockCaption, Display, blockcontent:[{TemplateSection, caption, FieldStatus, Mandatory, content, PreviewHTML, PublishedHTML, ErrorCount}]}]}` [C] |
| `GET record/section` | fetch | `?recordversion=<GUID>&section=<TemplateX>&purpose=6d05037c-58a5-4be1-bf6a-44c790bae137` | section object (below); HTTP 204 = nothing. [C] |
| `POST record/section` | axios, 10 s timeout | `{recordversion, data:<section object>}` (a `force` key exists in code but is always `undefined` -> omitted) | `{status:"success", successmessage}` or `{status:"error", errormessage:{message, errorcode, data}}` [C] |
| `GET record/recorddashboard` | axios | `?recordversionid=<GUID>` (note: *recordversionid*) | `{results:[{RecordID, PublicationStatus, EditingStatus, Title, CRDAccessionNumber, progress:{ItemCount, Total}, VersionID, MinorVersionID, TemplateName, TemplateID, AvailableFields, Approval:{results:[]}}]}` [C] |
| `GET record/history` | axios | `?recordversion=` | `[{results:[versions]}, {results:[notes]}]` [C] |
| `GET record/preview/` | fetch | `?recordversion=` | `{html}` whole-record preview [B] |
| `POST record/deleteversion` | axios | `{recordversion}` | permanently deletes this version ("THIS CANNOT BE UNDONE") [B] |
| **`POST record/submitversion`** | axios | `{recordversion}` | **SUBMIT** [B] |
| `GET record/approval/` | fetch | `?recordversion=` | `[]` before submit [C]; afterwards rows `{Title, FirstName, LastName, Email, utcDateFirstSent, ConfirmationStatus: REQUESTED\|REMINDED\|APPROVED\|REJECTED, Reason, UniqueID}` [B] |
| `POST record/resendemail` | axios | `{recordversion, uniqueid:<UniqueID>}` | `{status:"ok"}` [B] |
| `POST record/cancelversion` | axios | `{recordversion}` | cancels a submission awaiting approval (everyone must re-approve later) [B] |
| `POST record/createminorversion` / `createmajorversion` | axios | `{recordversion}` | `{status:"success", recordversion:<new GUID>}` — amend a registered record [B] |
| `POST record/submitnote` / `resolvenote` | axios | `{recordversion, noteid, note}` / `{recordversion, noteid}` | replies to CRD editor notes [B] |

The two **purpose GUIDs** are plain constants: `6d05037c-…` is used by every one of the 73 `GET record/section` call sites
(editing a section), `3048712C-…` only by `GET record/template` (the register/overview page). Their server-side meaning is
not in the bundle **[?]**; no other value is ever sent.

**Section object [C]** (GET returns it; POST sends the same object back, mutated):
```
{EditingToken, TemplateSection, section, caption, FieldStatus, content:[<content0>, <deps>], preview, published,
 ErrorCount, utcDateCreated, utcLastUpdated, RecordTemplateVariant, RecordTemplateID, ReviewStatus,
 PublicationStatus, Purpose, IsLiving}   + on POST:  status: 50 | 100
```
`EditingToken` is issued by each GET and echoed unchanged — always GET immediately before POST. `content[1]` (deps) is
built by the server on GET and posted back untouched.

**Submit flow [B]**: the dashboard shows "Submit this version" only when
`floor(100*progress.ItemCount/progress.Total) == 100` (every mandatory section at FieldStatus 100). The user ticks a
confirmation checkbox (client-side only, not sent) and the app calls `POST record/submitversion {recordversion}`, then
navigates to `/myprospero`. The return value is ignored by the UI (errors are only `console.log`ged) — re-read
`recorddashboard` to confirm `EditingStatus` changed (expected `"Awaiting approval"`).
After submit (TemplateID not 6/7): every review-team member except the submitter is emailed ("within the next hour",
one automatic reminder after three weeks) a link `https://www.crd.york.ac.uk/PROSPERO/authorapproval/<code>`. That page
calls `GET record/authorapproval/?code=` and `GET record/view/?code=`, then `POST record/approvepublication {code}` or
`POST record/rejectpublication {code, reason}` (`{status:"ok"}`). The record is published automatically once all have
approved; one rejection sends it back to editing and everybody must approve again. The owner tracks this with
`GET record/approval/`. The codes exist only in the emails — co-authors must click their own links.
Minor amendments of a registered record publish without approvals. `POST record/releaseversion {recordversion, code}` is admin-only.

## c. Lookups

| Endpoint | Notes |
|---|---|
| `GET record/keywords?count=5001&q=<text>` (fetch) | `{results:[{"@id","label","display","@type":"PROSPEROKEYWORD","count"}]}` [C]. New free-text keywords allowed: item gets `type:"PROSPEROKEYWORD"`, `label = display`, plus typeahead's `customOption:true`. |
| `GET record/countrysearch?count=500&q=` | `{"@id":"TW","label":"Taiwan (R.O.C.)","@type":"PROSPEROCOUNTRY"}` [C] |
| `GET record/languagesearch?count=500&q=` | `{"@id":"eng","label":"English","@type":"PROSPEROLANGUAGE"}` [C]; used by SearchLanguage and ReviewPublication |
| `GET record/meshsearch?count=5001&q=` | manual MeSH entry (same item mapping) [B] |
| `GET record/checkorcid?orcid=<UPPERCASED>` (fetch) | `{ok, err, firstname, lastname, emails:[]}` [C]. Client then requires first/last name to match case-insensitively and, if `emails` is non-empty, the member email to be in it. |
| `POST record/checksimilarrecords` (axios) | `{recordversion, title, rq, condition, intervention, comparator, outcomes, threshold:0.4}` -> `{total, results:[{RecordID, Title, ReviewQ, AccessionNumber, DateFirstPublished, score, percent}]}` [C] |
| `POST record/mod` (axios, **180 s timeout**) | `{target:<text>, variant:"Humans"}` -> `{results:["MeSH term", ...]}` [C] |
| `POST record/upload` (axios) | multipart, single field **`uploaded_file`** (PDF, client limit 2 MB, `application/pdf`); extra request header `enctype: multipart/form-data` [C] -> `{status:"ok", filename:"<32 hex>.pdf"}`; store `filename` in `tags.pdf`. |
| `GET record/robtools/?recordversion=` | `{results:[{Randomised:[{ToolName, Description?, Notes, TemplateVariant, Relevant}]}]}` [C]; list value = `ToolName + (" - "+Description if present)` |
| `GET record/searchdbs/?recordversion=` | `{results:[{DatabaseAcronym, DatabaseName}]}` [C]; list value = `Acronym + (" - "+Name if Name != Acronym)` |
| `GET record/funders?item=<RecordTemplateID>` | `[{Region, funders:[{Funder}]}]`; `Region=="Commercial"` feeds `lists.list2`, the rest `lists.list1`; values are the `Funder` strings [B] |
| `GET record/parsedoi/?doi=<doi>` | `{results:{authors:[{firstname,lastname}], title, journal_title, year, volume, issue, start_page, end_page, doi}}` or `{errormessage}`; result is stored in `tags.doicitation` and `tags.doichecked="checked"`. DOI is normalised: lower-case, trimmed, `http(s)://dx.doi.org/` removed [B] |

**Typeahead item mapping [B]** (keywords/country/language/MeSH/PICO): results are sorted by `count` desc, then mapped to
`{id: r["@id"], label: r.label, display: r.label + (" ("+count+")" if count defined), type: r["@type"], count?}`.
Duplicates (case-insensitive `label`) are dropped. The stored list is exactly these objects, in user order.

**Cochrane PICO concepts [C]** — plain GET, *no* PROSPERO headers or cookies:
`https://data.cochrane.org/search-n/concepts?fields=search&pageSize=100&filters=<F>&filtersOp=should&q=<text>` where, with
`O = http://data.cochrane.org/ontologies/core/`:
- TemplateCondition: `F = O+Condition,O+Drug,O+Event,O+DrugCategory,O+Procedure,O+Investigation`
- TemplateIntervention **and** TemplateComparator: `F = O+AppliedIntervention,O+Investigation`
(filters are comma-joined, unencoded). Result fields used: `@id`, `label`, `@type`, `count` (a string). Min query length 3.

**checksimilarrecords fields [B]**: each is `strip_tags(dep.editors.editor1.datahtml)` (bundle `Hn`: all tags removed,
`& < >` escaped) of the dependency with that name in the CheckSimilar section's own `content[1]`:
`title`<-TemplateTitle, `rq`<-TemplateReviewQuestion, `condition`<-TemplateCondition, `intervention`<-TemplateIntervention,
`comparator`<-TemplateComparator, `outcomes`<-TemplateOutcomesMain ("" when absent). Title and rq must be non-empty.
Only called when `lists.list1` is empty. Each *new* result is appended as
`{recordid:RecordID, title:Title, reviewq:ReviewQ, accessionnumber:AccessionNumber, datefirstpublished:DateFirstPublished,
score:percent, select1:"", select2:"", select3:[], select3other:"", select4:[], select4other:""}` and the list is sorted by
`score` descending. Choosing `checksimilar="notsimilar"` empties the list. Changing `select1` resets select2/3/4 of that item.

**MeSH on demand [B]**: `target = title+" "+rq+" "+condition+" "+intervention+" "+comparator` (same `strip_tags` of
`editor1` of the deps in TemplateMeSH's `content[1]`); title and rq required. Each returned term not already present is
appended as `{label:t, display:t, count:null, type:"AUTOMESH", id:t}`.

**Team member e-mail check [B]**: there is *no* network endpoint. `emailok` = client regex (RFC-5322-ish, no trailing
non-word char, no spaces), run when the email changed; `emailchecked` = `new Date()` (ISO string). Duplicate emails in the
team are rejected in the UI. ORCID must match `^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$` and pass `record/checkorcid`.

## d. Status, validation, word limits

- The client **never computes `FieldStatus` or `ErrorCount`**; both are echoed from the GET. The only thing set on save
  is `data.status`: **50** = "Save for later", **100** = "Mark as complete". The server derives `FieldStatus` from it.
- "Mark as complete" is merely *disabled in the UI* unless the section validator returns `ok`; nothing validation-related
  is sent. Whether the server re-validates is unknown **[?]** — replicate the rules below before sending 100.
- Word count of an editor = `strip_tags(datahtml).split(" ")` without empty strings; must be within `min..max`.
  Empty/absent editor fails only if `min > 0`. `altmin` replaces `min` where noted.

| Section | Complete when (editor limits are words `min-max`) |
|---|---|
| Title | e1 5-30; text must not contain "SCOPING" (any case); if IsLiving, must contain the word "living" |
| ReviewType | `livingyn` chosen |
| Condition | no PICO tags: e1 1-200; with tags: e1 0-200 |
| Rationale | e1 5-250 (+ e2 50-250 if IsLiving) |
| ReviewQuestion | e1 10-200, no "SCOPING" |
| Keywords / Country / MeSH | list1 length >= 3 / >= 1 / >= 1 |
| Population | e1 5-200; e2 0-200 |
| Intervention | as Condition for e1; e2 0-200 |
| Comparator | `comparatorn` -> ok; else choice required, e1 as Condition, e2 0-200 |
| StudyDesign | at least one of randomized/nonrandomized; e1 0-250; e2 0-150 |
| Context | e1 5-250 |
| CheckSimilar | choice required; `notsimilar` -> e1 10-200; `similar` -> list1 length >= `mintocheck` (3) **and** >= `mintocheck` items with `select1 != ""` (so fewer than 3 hits cannot be completed this way) |
| ReviewTimeline | both dates; end >= start; if "Not yet registered": end >= today+28 days and end >= start + 1 month |
| PublishedProtocol | `noprotocolwritten` ok; `protocolpublished`: doi starts with "10." and `doichecked=="checked"`; `protocolupload`: `pdf` and `protocolpermission` set; `protocolnotavailable`/unset: e1 5-50; `other`: e2 5-50 |
| UnpublishedStudies | at least one box |
| SearchDatabases | list1 non-empty; if it contains "Other": e1 1-50 |
| SearchLanguage | choice required; if restricted: list1 non-empty |
| StudyDateRestrictions | `nodaterestrictions` ok; otherwise each "restricted" side needs its date, end >= start, not both sides "no…" |
| OtherStudyIDMethods | e1 0-50 (the list may be empty) |
| PublishedSearch | choice required; upload option needs `pdf` |
| Screening | choice required; `screeningmethodother` -> e1 1-50 |
| ScreeningAdditional | e1 0-250 |
| DataExtraction | method required (`other` -> e1 5-50); unless `extractionmethodno`: `extractionadditional` and `extractiontype` required, e2 0-50 |
| RiskOfBias | `robtype` required; if `robtype`: `robmethod`, `robadditional` required, list1 non-empty when `robrandomised` set, "Other" -> e1 1-50 (same for list2/e2) |
| ReportingBias | choice required (e1 0-50 not enforced) |
| Certainty | choice required; `certaintytype` -> e1 5-250 |
| OutcomesMain / OutcomesAdditional | e1 5-250 / e1 0-300 |
| DataSynthesis | choice required; `synthesisy` -> e1 30-500 |
| ReviewStage | all six stage tags set; if "Not yet registered": extraction, rob, synthesis must be "Not started"; `discontinued` -> e1 10-100 |
| ReviewPublication | choice required; `willpublishn` -> e1 5-50 |
| ReviewTeam | every member passes the contact check (first/last name, organisation <= 50 words, country, role, `conflictyn` chosen, `cofi` -> member e1 5-100, valid email, valid ORCID format or empty); `guarantor` and `contact` set; >= 2 members with `role=="team"` for live records |
| OrgAffil | e1 1-20 |
| Funding | type required; `fundingtypenoncom`: >= 1 funder in list1/list2 or text in e1/e2 (0-50), `grantyn` chosen, `grant` -> `grantnumber`; other types: e3 0-50 |
| PeerReview | choice required; `peerreviewed` -> e1 10-200 |
| AdditionalInfo | e1 0-250 |
| Conflict | choice required; `conflicty` -> e1 10-200 |

## e. Things a pure-HTTP client must replicate

1. **`preview` is client-generated** and stored verbatim -> use `previews.build_preview` (40/40 captured POSTs reproduced).
   Bundle quirks are reproduced on purpose: TemplateOutcomesMain has no preview method, and TemplateScreeningAdditional,
   TemplateScreening(`other`), TemplateCheckSimilar(`notsimilar`) read a non-existent `content[0].editor` and throw, so
   their preview is simply the sanitised `editor1` HTML.
2. **Editor object**: `{dataraw:<draft-js raw>, datahtml, datatext}`; an untouched editor is `{}`.
   - `datahtml` = draft-convert `convertToHTML` (`<p>` per block, `<strong>`/`<em>`, `<ul>/<ol><li>`), then sanitised
     to tags `b i strong em ul ol li p span` (bundle `zn`). Captured data only contains `<p>…</p>` runs; entity handling
     for `& < > " '` is therefore **[?]** (sanitize-html should leave only `&amp; &lt; &gt;`).
   - `dataraw.blocks[]` = `{key:<5 chars>, text, type:"unstyled", depth:0, inlineStyleRanges:[], entityRanges:[], data:{}}`,
     `entityMap:{}`. On reload the editor is rebuilt from `datahtml`, so `dataraw` is not read back by the client.
   - `datatext` was `""` in every capture (it is taken from the previous editor state); safe to send `""`.
3. **TemplateTitle differs**: `datahtml` is *tag-stripped plain text* (bundle `Hn`), not `<p>…</p>` [C via template GET];
   preview = `"<p>"+datahtml+"</p>"`. The title editor is single-line.
4. **Shapes with no captured POST** (from bundle + captured `GET record/template`):
   - TemplateTitle `content[0] = {type:"default", editors:{editor1:{dataraw, datahtml:"Plain title", datatext:""}}}`
   - TemplateReviewType `{type:"default", tags:{livingyn:"livingn"|"livingy"}, editors:{editor1:{}}}`, preview `""`
     (the server shows a NULL preview as the string `"None"`). It is pre-filled by `createrecord` (`isliving`).
   - TemplateCondition `{type:"default", editors:{editor1:{…"<p>…</p>"}}, lists:{list1:[<PICO items>]}}`,
     preview `<p><i>label1; label2</i></p>` + editor html.
5. **Dates**: `tags.startdate/enddate` (ReviewTimeline, StudyDateRestrictions) are `JSON.stringify(Date)` from the date
   picker = UTC ISO with ms, i.e. local midnight (`"2027-01-30T16:00:00.000Z"` = 31 Jan 2027 in UTC+8) or the current
   time for "today". The preview formats them in the **browser's time zone** as `31 January 2027` (`en-GB`) — pass the
   same zone in `ctx["tz"]`. CheckSimilar's preview embeds *today's* date the same way.
6. **No dependent re-save exists client-side.** Each save is a single POST of one section; `content[1]` dependencies
   are assembled by the server at GET time. Consequences: save in dependency order and re-GET before building a preview:
   CheckSimilar and MeSH need Title/ReviewQuestion/Condition/Intervention/Comparator/OutcomesMain saved first; Conflict's
   preview reads TemplateFunding (commercial funders -> extra sentence) and TemplateReviewTeam (count of `cofi` members),
   so re-save Conflict after changing either; ReviewPublication gets TemplateReviewStage as a dep.
7. **Radio changes wipe data** (bundle `Dn`: all editors -> `{}`, lists -> `[]`, tags -> `""`, then the new value is set):
   Screening (unless choosing `other`), Funding `fundingtype`, PublishedProtocol `protocolwritten` (so `doicitation`
   becomes `""`, not `{}`), RiskOfBias `norobtype`. Comparator resets editors and lists on any `comparatoryn` change.
   StudyDateRestrictions `nodaterestrictions` forces both sub-tags to `no…restrictions` and dates to `""`.
   ReviewStage: setting all six stages to "Completed" flips `currentstatus` to `completed`; any stage change otherwise
   sets `currentstatus="ongoing"` and `livingcurrentstatus="ongoing"` (hence `"ongoing"` in the capture of a non-living review).
8. **Lists are kept sorted** (`Array.sort`) for SearchDatabases, OtherStudyIDMethods, RiskOfBias; typeahead lists keep user order.
9. **RiskOfBias**: `tags.robrandomised` is forced to `"robrandomised"` whenever `record/robtools` returns a `Randomised`
   group (otherwise `""` and list1 is cleared). The UI has no control for `robnonrandomised`/`list2`.
10. **ReviewTeam members**: `{prosperoid, status:"ok", role, firstname, lastname, title, orcid, email, emailchecked,
    emailok, organisation, country, conflictyn, editors:{editor1}}`; `tags.guarantor`/`tags.contact` hold member *emails*
    and are rewritten when that member's email is edited. `content[0].default` (blank member template) is posted back unchanged.
11. Unsaved edits are mirrored in `localStorage["<recordversion>_<TemplateSection>"]` — irrelevant for an HTTP client.
