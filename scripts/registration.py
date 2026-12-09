"""Turn a data.toml into PROSPERO section saves (one GET + one POST per form item)."""
from __future__ import annotations

import re
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

import lint as linter
import previews
import render_docs
from client import CODES, METHODS, SITE, ProsperoError, Session, best, editor, midnight_iso, now_iso, tag_item

SIMILAR_DEPS = (("title", "TemplateTitle"), ("rq", "TemplateReviewQuestion"), ("condition", "TemplateCondition"),
                ("intervention", "TemplateIntervention"), ("comparator", "TemplateComparator"),
                ("outcomes", "TemplateOutcomesMain"))


def _eds(c0: dict, **texts) -> None:
    eds = c0.setdefault("editors", {})
    for name, text in texts.items():
        eds[name] = editor(text)


def _deps(g: dict) -> list:
    return g["content"][1] if len(g["content"]) > 1 else []


def dep_text(deps: list, name: str) -> str:
    for dep in deps or []:
        sec = dep.get("section", {}) if isinstance(dep, dict) else {}
        if sec.get("TemplateSection") == name or dep.get("TemplateSection") == name:
            body = sec if "editors" in sec else dep
            return previews.strip_tags((body.get("editors", {}).get("editor1", {}) or {}).get("datahtml", "") or "")
    return ""


class Registration:
    def __init__(self, s: Session, data: dict, path: Path) -> None:
        self.s, self.d, self.path = s, data, path
        self.rv: str = data["record"].get("recordversion", "")
        self.tzname = data["record"].get("timezone", "UTC")
        self.tz = ZoneInfo(self.tzname)
        self.notes: list[str] = []
        self.incomplete: list[str] = []

    # -- record -------------------------------------------------------------
    def ensure_record(self) -> str:
        if self.rv:
            return self.rv
        rec = self.d["record"]
        r = self.s.request("record/createrecord", {
            "target": rec.get("target", "humans"), "variant": rec.get("variant", "Intervention"),
            "purpose": rec.get("purpose", "live"), "isliving": 1 if rec.get("living") else 0})
        if not r or r.get("status") != "success":
            raise ProsperoError(f"could not create the record: {r}")
        self.rv = r["recordversion"]
        text = self.path.read_text(encoding="utf-8")
        new, n = re.subn(r'(?m)^(recordversion\s*=\s*)"[^"]*"', lambda m: f'{m.group(1)}"{self.rv}"', text, count=1)
        if n:
            self.path.write_text(new, encoding="utf-8")
        else:
            self.notes.append(f'add recordversion = "{self.rv}" under [record] in {self.path.name} to resume this draft')
        print(f"created draft record {self.rv}")
        return self.rv

    def save(self, section: str, mutate, *, complete: bool = True) -> None:
        g = self.s.get_section(self.rv, section)
        c0 = g["content"][0]
        ok = mutate(c0, g)
        ctx = {"tz": self.tzname, "IsLiving": g.get("IsLiving", 0)}
        g["preview"] = previews.build_preview(section, c0, _deps(g), ctx)
        done = complete and ok is not False
        g["status"] = 100 if done else 50
        self.s.post_section(self.rv, g)
        if not done:
            self.incomplete.append(g.get("caption", section))
        print(f"  {'ok ' if done else '...'} {g.get('caption', section)}")

    # -- lookups ------------------------------------------------------------
    def keyword_items(self, words: list[str]) -> list[dict]:
        out = []
        for w in words:
            hit = best(self.s.lookup("keywords", w, 5001), w)
            if hit:
                out.append(tag_item(hit))
            else:  # PROSPERO accepts new free-text keywords
                out.append({"customOption": True, "id": w, "label": w, "display": w, "type": "PROSPEROKEYWORD"})
        return out

    def simple_items(self, endpoint: str, names: list[str], what: str) -> list[dict]:
        out = []
        for n in names:
            res = self.s.lookup(endpoint, n, 500)
            hit = best(res, n) or (res[0] if len(res) == 1 else None)
            if not hit:
                raise ProsperoError(f"{what} {n!r} not found in PROSPERO's list (candidates: {[r['label'] for r in res][:8]})")
            out.append(tag_item(hit))
        return out

    def pico_items(self, kind: str, labels: list[str]) -> list[dict]:
        out = []
        for lab in labels:
            res = self.s.pico(kind, lab)
            hit = best(res, lab)
            if hit:
                out.append(tag_item(hit))
            else:
                self.notes.append(f"PICO tag {lab!r} is not in the Cochrane vocabulary (skipped); "
                                  f"closest: {[x['label'] for x in res[:5]]}")
        return out

    # -- the form -----------------------------------------------------------
    def fill(self) -> None:
        d = self.d
        r, e, s, dc = d["review"], d["eligibility"], d["search"], d["data_collection"]
        def tags(c0):
            c0["tags"] = c0.get("tags") or {}
            return c0["tags"]

        def lists(c0):
            c0["lists"] = c0.get("lists") or {}
            return c0["lists"]

        def text_only(section: str, *texts: str) -> None:
            self.save(section, lambda c0, g: _eds(c0, **{f"editor{i + 1}": t for i, t in enumerate(texts)}))

        self.save("TemplateTitle", lambda c0, g: c0.setdefault("editors", {}).update(editor1=editor(r["title"], plain=True)))
        self.save("TemplateReviewType", lambda c0, g: tags(c0).update(livingyn="livingy" if d["record"].get("living") else "livingn"))

        def tagged(kind, tag_list, include, exclude=None):
            def m(c0, g):
                lists(c0)["list1"] = self.pico_items(kind, tag_list)
                _eds(c0, editor1=include, **({} if exclude is None else {"editor2": exclude}))
                return bool(lists(c0)["list1"] or include.strip())
            return m
        self.save("TemplateCondition", tagged("condition", r.get("condition_tags", []), r.get("condition_text", "")))
        text_only("TemplateRationale", r["rationale"])
        text_only("TemplateReviewQuestion", r["objectives"])
        self.save("TemplateKeywords", lambda c0, g: lists(c0).update(list1=self.keyword_items(r["keywords"])))
        self.save("TemplateCountry", lambda c0, g: lists(c0).update(list1=self.simple_items("countrysearch", r["countries"], "country")))
        text_only("TemplatePopulation", e["population_include"], e.get("population_exclude", ""))
        self.save("TemplateIntervention", tagged("intervention", e.get("intervention_tags", []),
                                                 e.get("intervention_include", ""), e.get("intervention_exclude", "")))

        def comparator(c0, g):
            tags(c0)["comparatoryn"] = CODES["comparator"][e["comparator"]]
            if e["comparator"] == "none":
                lists(c0)["list1"] = []
                _eds(c0, editor1="", editor2="")
                return True
            return tagged("intervention", e.get("comparator_tags", []), e.get("comparator_include", ""),
                          e.get("comparator_exclude", ""))(c0, g)
        self.save("TemplateComparator", comparator)

        def design(c0, g):
            tags(c0).update(randomized="randomized" if e.get("randomized") else "",
                            nonrandomized="nonrandomized" if e.get("nonrandomized") else "")
            _eds(c0, editor1=e.get("design_include", ""), editor2=e.get("design_exclude", ""))
        self.save("TemplateStudyDesign", design)
        text_only("TemplateContext", e["context"])
        self.save("TemplateReviewTimeline", lambda c0, g: tags(c0).update(
            startdate=midnight_iso(d["timeline"]["start"], self.tz), enddate=midnight_iso(d["timeline"]["end"], self.tz)))
        self.save("TemplatePublishedProtocol", self._protocol)

        self.save("TemplateUnpublishedStudies", lambda c0, g: tags(c0).update(
            publishedstudies="publishedstudies" if s.get("published") else "",
            unpublishedstudies="unpublishedstudies" if s.get("unpublished") else ""))
        self.save("TemplateSearchDatabases", self._databases)
        if s.get("language_restrictions") or s.get("date_restrictions"):
            self.notes.append("language/date restrictions are not automated: set those two items on the website")
        else:
            def language(c0, g):
                tags(c0)["searchlanguagerestriction"] = "nosearchlanguagerestriction"
                lists(c0)["list1"] = []
            self.save("TemplateSearchLanguage", language)
            self.save("TemplateStudyDateRestrictions", lambda c0, g: tags(c0).update(
                daterestrictions="nodaterestrictions", startdaterestrictions="nostartdaterestrictions", startdate="",
                enddaterestrictions="noenddaterestrictions", enddate=""))

        def methods(c0, g):
            lists(c0)["list1"] = sorted(METHODS[m] for m in s.get("other_methods", []))
            _eds(c0, editor1=s.get("other_methods_text", ""))
        self.save("TemplateOtherStudyIDMethods", methods)
        self.save("TemplatePublishedSearch", self._search_strategy)

        def screening(c0, g):
            tags(c0)["screeningmethod"] = CODES["screening"][s["screening"]]
            _eds(c0, editor1=s.get("screening_other", "") if s["screening"] == "other" else "")
        self.save("TemplateScreening", screening)
        text_only("TemplateScreeningAdditional", s.get("additional", ""))

        def extraction(c0, g):
            t = tags(c0)
            t["extractionmethod"] = CODES["extraction"][dc["extraction"]]
            if dc["extraction"] == "none":
                t["extractionadditional"] = t["extractiontype"] = ""
            else:
                t["extractionadditional"] = "extractionadditional" if dc.get("contact_authors") else "extractionadditionalno"
                t["extractiontype"] = "extractionipd" if dc.get("ipd") else "extractionno"
            _eds(c0, editor1=dc.get("extraction_other", "") if dc["extraction"] == "other" else "", editor2="")
        self.save("TemplateDataExtraction", extraction)
        self.save("TemplateRiskOfBias", self._rob)

        def yes_no(section, tag, on, text, on_code=None, off_code=None):
            def m(c0, g):
                tags(c0)[tag] = (on_code or tag) if on else (off_code or "no" + tag)
                _eds(c0, editor1=text if on else "")
            self.save(section, m)
        yes_no("TemplateReportingBias", "biastype", dc.get("reporting_bias"), dc.get("reporting_bias_text", ""))
        yes_no("TemplateCertainty", "certaintytype", dc.get("certainty"), dc.get("certainty_text", ""))
        text_only("TemplateOutcomesMain", d["outcomes"]["main"])
        text_only("TemplateOutcomesAdditional", d["outcomes"].get("additional", ""))
        yes_no("TemplateDataSynthesis", "synthesisyn", d["synthesis"].get("formal"), d["synthesis"].get("text", ""),
               "synthesisy", "synthesisn")
        self.save("TemplateReviewStage", lambda c0, g: tags(c0).update(
            {k: d["stage"][k] for k in linter.STAGES}, currentstatus=d["stage"]["status"], livingcurrentstatus="ongoing"))

        def publication(c0, g):
            pub = d["publication"]
            yes = bool(pub.get("will_publish"))
            tags(c0)["willpublish"] = "willpublishy" if yes else "willpublishn"
            lists(c0)["list1"] = self.simple_items("languagesearch", pub.get("languages", []), "language") if yes else []
            _eds(c0, editor1="" if yes else pub.get("reason", ""))
            return yes or bool(pub.get("reason", "").strip())
        self.save("TemplateReviewPublication", publication)

        self.save("TemplateReviewTeam", self._team)
        text_only("TemplateOrgAffil", d["affiliation"]["text"])

        def funding(c0, g):
            f = d["funding"]
            tags(c0).update(fundingtype=CODES["funding"][f["type"]], grantyn="", grantnumber="")
            lists(c0).update(list1=[], list2=[])
            if f["type"] == "funded":
                _eds(c0, editor1=f.get("details", ""), editor2="", editor3="")
                tags(c0).update(grantyn="grant" if f.get("grant_number") else "nogrant", grantnumber=f.get("grant_number", ""))
                return bool(f.get("details", "").strip())
            _eds(c0, editor1="", editor2="", editor3=f.get("details", ""))
        self.save("TemplateFunding", funding)
        yes_no("TemplatePeerReview", "peerreviewed", d["peer_review"].get("peer_reviewed"),
               d["peer_review"].get("details", ""), "peerreviewed", "notpeerreviewed")
        text_only("TemplateAdditionalInfo", d.get("additional", {}).get("info", ""))
        # after Funding and ReviewTeam: the Conflict preview is built from both
        yes_no("TemplateConflict", "conflict", d["conflict"].get("declare"), d["conflict"].get("text", ""),
               "conflicty", "conflictn")
        self.save("TemplateMeSH", self._mesh)
        self.save("TemplateCheckSimilar", self._similar)   # last: it reads the sections above

    def _pdf_tag(self, kind: str, tags: dict, same_mode: bool) -> str:
        """Re-use the PDF already on the record unless data.toml says reupload = true."""
        if same_mode and tags.get("pdf") and not self.d[kind].get("reupload"):
            return tags["pdf"]
        return self.s.upload(render_docs.resolve(self.d, kind, self.path.parent, self.path.parent / "build"))

    def _protocol(self, c0, g):
        p = self.d["protocol"]
        code = CODES["protocol"][p["mode"]]
        t = c0.setdefault("tags", {})
        pdf = self._pdf_tag("protocol", t, t.get("protocolwritten") == code) if p["mode"] == "upload" else ""
        t.update(protocolwritten=code, doi="", doichecked="", doicitation="", pdf=pdf, protocolpermission="")
        _eds(c0, editor1="", editor2="")
        if p["mode"] == "upload":
            t["protocolpermission"] = "protocolpermission" if p.get("public_now") else "noprotocolpermission"
        elif p["mode"] == "doi":
            doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", p["doi"].strip().lower())
            res = self.s.request("record/parsedoi/?doi=" + urllib.parse.quote(doi)) or {}
            t["doi"] = doi
            if "results" not in res:
                self.notes.append(f"protocol DOI {doi} could not be resolved by PROSPERO: {res.get('errormessage')}")
                return False
            t.update(doichecked="checked", doicitation=res["results"])
        elif p["mode"] == "unavailable":
            _eds(c0, editor1=p.get("reason", ""))
            return 5 <= len(p.get("reason", "").split()) <= 50

    def _search_strategy(self, c0, g):
        ss = self.d["search_strategy"]
        code = CODES["search_strategy"][ss["mode"]]
        t = c0.setdefault("tags", {})
        pdf = self._pdf_tag("search_strategy", t, t.get("searchstrategyavailable") == code) if ss["mode"] == "upload" else ""
        t.update(searchstrategyavailable=code, pdf=pdf)

    def _databases(self, c0, g):
        s = self.d["search"]
        avail = (self.s.request("record/searchdbs/?recordversion=" + self.rv) or {}).get("results", [])
        values = []
        for want in s.get("databases", []):
            row = next((x for x in avail if x["DatabaseAcronym"].strip().lower() == want.lower()), None)
            if not row:
                raise ProsperoError(f"database {want!r} is not in PROSPERO's list: {[x['DatabaseAcronym'].strip() for x in avail]}")
            acr, name = row["DatabaseAcronym"], row["DatabaseName"]
            values.append(acr + (" - " + name if name != acr else ""))
        other = s.get("other_sources", "").strip()
        if other:
            values.append("Other")
        c0.setdefault("lists", {})["list1"] = sorted(values)
        _eds(c0, editor1=other)
        return bool(values)

    def _rob(self, c0, g):
        dc = self.d["data_collection"]
        t, lists = c0.setdefault("tags", {}), c0.setdefault("lists", {})
        _eds(c0, editor1="", editor2="")
        if not dc.get("rob_tools"):
            t.update(robtype="norobtype", robmethod="", robadditional="", robrandomised="", robnonrandomised="")
            lists.update(list1=[], list2=[])
            return True
        groups = (self.s.request("record/robtools/?recordversion=" + self.rv) or {}).get("results", [])
        tools = next((grp["Randomised"] for grp in groups if "Randomised" in grp), [])
        values = []
        for want in dc["rob_tools"]:
            row = next((x for x in tools if x["ToolName"].strip().lower() == want.lower()), None)
            if want != "Other" and not row:
                raise ProsperoError(f"risk-of-bias tool {want!r} is not offered: {[x['ToolName'] for x in tools]}")
            values.append("Other" if want == "Other" else row["ToolName"] + (" - " + row["Description"] if row.get("Description") else ""))
        if "Other" in values:
            _eds(c0, editor1=dc.get("rob_other", ""))
        lists["list1"] = sorted(values)
        lists.setdefault("list2", [])
        t.update(robtype="robtype", robmethod=CODES["rob_method"][dc["rob_method"]],
                 robadditional="robadditional" if dc.get("rob_additional_info") else "norobadditional",
                 robrandomised="robrandomised" if tools else "")
        t.setdefault("robnonrandomised", "")

    def _team(self, c0, g):
        team = self.d["team"]
        lst = c0.setdefault("lists", {}).setdefault("list1", [])
        existing = {(m.get("email") or "").lower(): m for m in lst}
        blank = c0.get("default") or {}
        members = []
        for m in team["members"]:
            old = existing.get(m["email"].lower())
            entry = dict(old or blank)   # keep server-side fields (prosperoid, ...)
            conflict = m.get("conflict", "").strip()
            entry.update(status="ok", role=m.get("role", "team"), firstname=m["first"], lastname=m["last"],
                         title=m["title"], orcid=m.get("orcid", ""), email=m["email"],
                         organisation=m["organisation"], country=m["country"],
                         conflictyn="cofi" if conflict else "nocofi", editors={"editor1": editor(conflict)})
            if not old:   # what the form records when a member is typed in
                entry.update(emailok=True, emailchecked=now_iso())
            members.append(entry)
        dropped = sorted(set(existing) - {m["email"].lower() for m in team["members"]} - {""})
        if dropped:
            self.notes.append(f"removed team members that are not in data.toml: {dropped}")
        c0["lists"]["list1"] = members
        c0.setdefault("tags", {}).update(guarantor=team["guarantor"], contact=team["contact"])

    def _mesh(self, c0, g):
        m = self.d["mesh"]
        items = []
        if m.get("auto"):
            target = " ".join(dep_text(_deps(g), n) for _, n in SIMILAR_DEPS[:5])
            try:
                res = self.s.request("record/mod", {"target": target, "variant": "Humans"}, timeout=200) or {}
            except ProsperoError as ex:
                res = {}
                self.notes.append(f"MeSH on Demand did not answer ({ex}); list terms under [mesh] terms instead")
            items = [{"label": t, "display": t, "count": None, "type": "AUTOMESH", "id": t} for t in res.get("results", [])]
        for term in m.get("terms", []):
            if any(i["label"].lower() == term.lower() for i in items):
                continue
            hit = best(self.s.lookup("meshsearch", term, 5001), term)
            if hit:
                items.append(tag_item(hit))
            else:
                self.notes.append(f"MeSH term {term!r} is not in PROSPERO's MeSH list (skipped)")
        c0.setdefault("lists", {})["list1"] = items
        return bool(items)

    def similar_candidates(self, c0, g) -> list[dict]:
        """PROSPERO's similarity search; asked only while the stored list is still empty."""
        lst = c0.setdefault("lists", {}).setdefault("list1", [])
        if lst:
            return lst
        body = {"recordversion": self.rv, "threshold": 0.4}
        body.update({field: dep_text(_deps(g), sec) for field, sec in SIMILAR_DEPS})
        for r in (self.s.request("record/checksimilarrecords", body, timeout=120) or {}).get("results", []):
            lst.append({"recordid": r["RecordID"], "title": r["Title"], "reviewq": r["ReviewQ"],
                        "accessionnumber": r["AccessionNumber"], "datefirstpublished": r["DateFirstPublished"],
                        "score": r.get("percent"), "select1": "", "select2": "", "select3": [],
                        "select3other": "", "select4": [], "select4other": ""})
        lst.sort(key=lambda x: -float(x.get("score") or 0))
        return lst

    def _similar(self, c0, g):
        cfg = self.d.get("similar", {})
        t = c0.setdefault("tags", {})
        if not cfg.get("check", True):
            reason = cfg.get("reason_not_checking", "")
            t["checksimilar"] = "notsimilar"
            c0.setdefault("lists", {})["list1"] = []
            _eds(c0, editor1=reason)
            if not 10 <= len(reason.split()) <= 200:
                self.notes.append("similar.check = false needs similar.reason_not_checking (10-200 words)")
                return False
            return True
        t["checksimilar"] = "similar"
        lst = self.similar_candidates(c0, g)
        need = int(c0.get("mintocheck") or 3)
        decisions = {x["accession"]: x for x in cfg.get("decision", [])}
        for item in lst:
            dec = decisions.get(item["accessionnumber"])
            if not dec:
                continue
            if not dec.get("similar"):
                item.update(select1="bogus", select2="", select3=[], select3other="")
            elif not dec.get("proceed", True):
                item.update(select1="similar", select2="exit", select3=[], select3other="")
            else:
                item.update(select1="similar", select2="continue", select3other=dec.get("other", ""),
                            select3=[CODES["reason"][x] for x in dec.get("reasons", [])])
        undecided = [i for i in lst[:need] if not i["select1"]]
        if undecided:
            self.notes.append("similar reviews that still need a [[similar.decision]] in data.toml:\n" + "\n".join(
                f"        {i['accessionnumber']}  {i['score']}%  {previews.strip_tags(i['title'])}" for i in undecided))
            return False
        if len(lst) < need:
            self.notes.append(f"PROSPERO found only {len(lst)} similar reviews and its form needs {need} decisions: "
                              "finish 'Check for similar records' on the website")
            return False
        if any(i["select2"] == "exit" for i in lst):
            self.notes.append("a [[similar.decision]] has proceed = false: do not submit this registration")
        return True

    # -- reporting ----------------------------------------------------------
    def report(self) -> dict:
        dash = self.s.dashboard(self.rv)
        p = dash["progress"]
        print(f"\n{dash.get('CRDAccessionNumber')}  {dash.get('EditingStatus')}  "
              f"{100 * p['ItemCount'] // p['Total']}% complete ({p['ItemCount']}/{p['Total']})  "
              f"registration: {dash.get('PublicationStatus')}")
        for n in self.notes:
            print(f"  note: {n}")
        if self.incomplete:
            print(f"  left in progress: {', '.join(self.incomplete)}")
        print(f"  review it: {SITE}/myprospero")
        return dash
