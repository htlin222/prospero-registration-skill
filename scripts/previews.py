"""PROSPERO section preview generator (port of the React bundle, v2.0.42).

Ported from the bundle's preview class (minified name ``Mr``; invoked through
``Pn(section_data)``), which every section editor calls after each change and
whose result is POSTed verbatim as ``data.preview``.

    build_preview(section, content0, deps, ctx=None) -> str

* ``content0`` = data["content"][0]
* ``deps``     = data["content"][1]  (list of {"section": {..., "TemplateSection": name}})
* ``ctx``      = optional dict:
    - "IsLiving"        : data["IsLiving"] (0/1)                     default 0
    - "tz"              : IANA zone name or datetime.tzinfo used for date
                          formatting (the bundle uses the *browser's* local
                          zone via toLocaleString("en-GB"))          default: system local zone
    - "now"             : datetime used for "last check made on ..." in
                          TemplateCheckSimilar                       default: now
    - "files_url"       : base of uploaded PDFs                      default FILES_URL
    - "fallback_preview": what data.preview held *before* Pn() ran. In the
                          bundle Pn() swallows exceptions and then leaves
                          data.preview untouched; a few sections ALWAYS throw
                          for some branches (see _fallback below).

JS semantics kept on purpose: "undefined"/"null" string concatenation, loose
vs strict comparisons, and exceptions (-> fallback) on missing objects.

Dependency free, Python 3.11.
"""
from __future__ import annotations

import datetime as _dt
import html as _html
import re as _re
from html.parser import HTMLParser as _HTMLParser

__all__ = ["build_preview", "OPTIONS", "SECTIONS", "FILES_URL", "format_date", "strip_tags",
           "sanitize_editor_html", "number_words"]

FILES_URL = "https://www.crd.york.ac.uk/PROSPEROFILES/"  # Nr.files on (www.)crd.york.ac.uk


# --------------------------------------------------------------------------- #
# JS emulation helpers
# --------------------------------------------------------------------------- #
class _Undef:
    __slots__ = ()

    def __repr__(self):
        return "undefined"

    def __bool__(self):
        return False


U = _Undef()  # JS `undefined` (missing key). JSON null is Python None.


class _JSThrow(Exception):
    """A TypeError the bundle would have thrown (caught by Pn -> preview unchanged)."""


def _g(obj, key):
    """obj[key] with JS semantics: missing -> undefined; undefined/null receiver -> throw."""
    if obj is U or obj is None:
        raise _JSThrow(f"cannot read {key!r} of {obj!r}")
    if isinstance(obj, dict):
        return obj.get(key, U)
    if isinstance(obj, (list, str)):
        if key == "length":
            return len(obj)
        if isinstance(key, int):
            return obj[key] if 0 <= key < len(obj) else U
    return U


def _path(obj, *keys):
    for k in keys:
        obj = _g(obj, k)
    return obj


def _s(x) -> str:
    """JS string coercion used by `+` concatenation."""
    if x is U:
        return "undefined"
    if x is None:
        return "null"
    if x is True:
        return "true"
    if x is False:
        return "false"
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    if isinstance(x, list):
        return ",".join("" if (i is None or i is U) else _s(i) for i in x)
    if isinstance(x, dict):
        return "[object Object]"
    return str(x)


def _has(x) -> bool:
    """`void 0!=x && ""!=x && "<p></p>"!==x`"""
    return x is not U and x is not None and x != "" and x != "<p></p>" and x != 0 and x != []


def _blank(o) -> bool:
    """`void 0==o || ""===o || "<p></p>"===o`"""
    return o is U or o is None or o == "" or o == "<p></p>"


def _keys(x):
    """Object.keys(x) (throws on undefined/null like JS)."""
    if x is U or x is None:
        raise _JSThrow("Object.keys of undefined")
    if isinstance(x, dict):
        return list(x.keys())
    if isinstance(x, (list, str)):
        return list(range(len(x)))
    return []


def _arr(x):
    """Receiver that must be an array (for .length / .map / spread)."""
    if not isinstance(x, list):
        raise _JSThrow("not an array")
    return x


# --------------------------------------------------------------------------- #
# Helpers ported from the bundle
# --------------------------------------------------------------------------- #
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"]


def _tz(ctx):
    tz = (ctx or {}).get("tz")
    if isinstance(tz, str):
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz)
    return tz  # None -> system local zone


_ISO = _re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,9}))?)?)?\s*(Z|[+-]\d{2}:?\d{2})?$")


def _dmy(d) -> str:
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


def format_date(value, ctx=None) -> str:
    """Bundle `Fn`: new Date(v).toLocaleString("en-GB",{year:"numeric",month:"long",day:"numeric"})
    -> e.g. "31 January 2027" in the browser's local zone; "" for an invalid date."""
    tz = _tz(ctx)
    if isinstance(value, _dt.datetime):
        return _dmy(value.astimezone(tz) if value.tzinfo else value)
    if isinstance(value, _dt.date):
        return _dmy(value)
    if value is None:  # new Date(null) is the epoch
        return _dmy(_dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc).astimezone(tz))
    if isinstance(value, bool) or value is U:
        return ""
    if isinstance(value, (int, float)):  # ms since epoch
        return _dmy(_dt.datetime.fromtimestamp(value / 1000, _dt.timezone.utc).astimezone(tz))
    if not isinstance(value, str):
        return ""
    m = _ISO.match(value.strip())
    if not m:
        # Browsers also accept free-form strings; the app only stores ISO strings, so only a few
        # obvious shapes are tried and anything else is treated as "Invalid Date" -> "".
        for fmt in ("%d %B %Y", "%B %d, %Y", "%d %b %Y", "%d/%m/%Y"):
            try:
                return _dmy(_dt.datetime.strptime(value.strip(), fmt))
            except ValueError:
                pass
        return ""
    y, mo, da, hh, mi, ss, frac, off = m.groups()
    try:
        naive = _dt.datetime(int(y), int(mo), int(da), int(hh or 0), int(mi or 0), int(ss or 0),
                             int(((frac or "0") + "000000")[:6]))
    except ValueError:
        return ""
    if off == "Z":
        d = naive.replace(tzinfo=_dt.timezone.utc)
    elif off:
        sign = 1 if off[0] == "+" else -1
        o = off[1:].replace(":", "")
        d = naive.replace(tzinfo=_dt.timezone(sign * _dt.timedelta(hours=int(o[:2]), minutes=int(o[2:]))))
    elif hh is None:
        d = naive.replace(tzinfo=_dt.timezone.utc)  # date-only ISO form is UTC in JS
    else:
        return _dmy(naive)  # date-time without offset is local time in JS
    return _dmy(d.astimezone(tz))


class _TextOnly(_HTMLParser):
    _DROP = {"script", "style", "textarea", "option"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._DROP:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in self._DROP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


_ALLOWED = {"b", "i", "strong", "em", "ul", "ol", "li", "p", "span"}


class _Sanitize(_TextOnly):
    def handle_starttag(self, tag, attrs):
        if tag in self._DROP:
            self._skip += 1
        elif tag in _ALLOWED and not self._skip:
            a = "".join(' class="%s"' % _html.escape(v or "", quote=True)
                        for k, v in attrs if tag == "span" and k == "class")
            self.out.append(f"<{tag}{a}>")

    def handle_endtag(self, tag):
        if tag in self._DROP:
            self._skip = max(0, self._skip - 1)
        elif tag in _ALLOWED and not self._skip:
            self.out.append(f"</{tag}>")


def _run(parser, text):
    parser.feed(text)
    parser.close()
    t = "".join(parser.out)
    # String.replace with a string pattern only replaces the FIRST occurrence
    return t.replace("“", '"', 1).replace("”", '"', 1).replace("<p></p>", "", 1)


def strip_tags(text) -> str:
    """Bundle `Hn`: sanitize-html with allowedTags:[] (text kept, & < > re-escaped), then the
    first curly double quotes -> '"' and the first "<p></p>" removed. Used for word counts,
    the similar-records search fields and the titles in the TemplateCheckSimilar preview."""
    return _run(_TextOnly(), _s(text))


def sanitize_editor_html(datahtml: str) -> str:
    """Bundle `zn`: every rich-text editor's datahtml goes through this before it is stored
    (sanitize-html; allowedTags b/i/strong/em/ul/ol/li/p/span; span[class] only).
    Approximation of sanitize-html that is exact for already-clean editor output."""
    return _run(_Sanitize(), datahtml)


def number_words(e: int) -> str:
    """Bundle `ei` (number -> words, with its capitalisation quirks)."""
    if e < 0:
        return "Error!!!!"
    ones = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    teens = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
             "eighteen", "nineteen"]
    tens = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
    if e == 0:
        return "zero"

    def o(n):
        if n < 10:
            return ones[n] + " "
        if n < 20:
            return teens[n - 10] + " "
        if n < 100:
            return tens[(n - n % 10) // 10 - 2] + " " + o(n % 10)
        if n < 1000:
            return ones[n // 100] + " Hundred " + o(n % 100)
        if n < 10 ** 6:
            return o(n // 1000).strip() + " Thousand " + o(n % 1000)
        if n < 10 ** 9:
            return o(n // 10 ** 6).strip() + " Million " + o(n % 10 ** 6)
        return o(n // 10 ** 9).strip() + " Billion " + o(n % 10 ** 9)

    return o(e).strip()


def _esc(x) -> str:
    """React text/attribute escaping (renderToStaticMarkup)."""
    return (_s(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#x27;"))


def _present(x) -> bool:
    return x is not U and x is not None and x != ""


def _citation_markup(o) -> str:
    """renderToStaticMarkup(<Dr linktodoi="link" data={o}/>): the DOI citation component.
    `o` is the object returned by GET record/parsedoi/?doi=... (tags.doicitation etc.).
    NOT covered by a captured example - ported from the bundle only."""
    parts = []
    if o is not U and o is not None and len(_keys(o)) > 0:
        authors = _g(o, "authors")
        if authors is not U and authors is not None and len(authors) > 0:
            t = 0
            for a in authors:
                r = _s(_g(a, "firstname"))[::-1]
                if len(r) == 2 and r[0] == ".":
                    t = 1
                    break
                if len(r) == 1:
                    t = 2
                    break
            r = ""
            for i, a in enumerate(authors):
                if i > 0:
                    r += ", "
                if t == 0:
                    r = r + _s(_g(a, "firstname")) + " " + _s(_g(a, "lastname"))
                else:
                    r = r + _s(_g(a, "lastname")) + " " + _s(_g(a, "firstname"))
            if t != 1:
                r += ". "
            parts.append('<span class="citation_authors">%s</span>' % _esc(r))
        title = _g(o, "title")
        if _present(title):
            last = _s(title)[-1]
            parts.append('<span class="citation_title">%s</span>' % _esc(_s(title) + (" " if last in "?!)" else ". ")))
        if _present(_g(o, "journal_title")):
            parts.append('<span class="citation_journal_title">%s. </span>' % _esc(_g(o, "journal_title")))
        if _present(_g(o, "year")):
            parts.append('<span class="citation_year">%s</span>' % _esc(_g(o, "year")))
        vol, iss = _g(o, "volume"), _g(o, "issue")
        if _present(vol) or _present(iss):
            parts.append(":")
        if _present(vol):
            parts.append('<span class="citation_volume">%s</span>' % _esc(vol))
        if _present(iss):
            parts.append('<span class="citation_volume">(%s)</span>' % _esc(iss))
        sp, ep = _g(o, "start_page"), _g(o, "end_page")
        if _present(sp) or _present(ep):
            parts.append(":")
        if _present(sp):
            parts.append('<span class="citation_start_page">%s</span>' % _esc(sp))
        if _present(ep):
            parts.append('<span class="citation_end_page">-%s</span>' % _esc(ep))
        parts.append(". ")
        doi = _g(o, "doi")
        if _present(doi):
            parts.append('<span class="citation_doi"> doi:<a target="_blank" rel="noreferrer" href="%s">%s</a></span>'
                         % (_esc("https://dx.doi.org/" + _s(doi)), _esc(doi)))
    if parts:
        return "<div>" + "".join(parts) + "</div>"  # className = props.format, which is undefined
    return '<div class="hide"></div>'


def _ed(c0, n):
    return _path(c0, "editors", n, "datahtml")


def _living(ctx):
    return ctx.get("IsLiving", 0) in (1, "1", True)


def _find_dep(deps, name):
    if deps is U or deps is None:
        return U
    for n in deps:
        sec = _g(n, "section")
        if sec is not U and _g(sec, "TemplateSection") == name:
            return sec
    return U


# --------------------------------------------------------------------------- #
# Section preview functions.  Signature: f(c0, deps, ctx) -> str
# --------------------------------------------------------------------------- #
def _simple(default):
    def f(c0, deps, ctx):
        r = _ed(c0, "editor1")
        return r if _has(r) else default
    return f


def TemplateReviewType(c0, deps, ctx):
    return "<p>This is a living systematic review.</p>" if _path(c0, "tags", "livingyn") == "livingy" else ""


def TemplateTitle(c0, deps, ctx):
    r = _ed(c0, "editor1")  # datahtml already is "<p>..</p>", so the result is "<p><p>..</p></p>"
    return "<p>" + r + "</p>" if _has(r) else "<p>No title available.</p>"


def TemplateOriginalTitle(c0, deps, ctx):
    r = _ed(c0, "editor1")
    return "<p>" + r + "</p>" if _has(r) else ""


def _yes_no_editor(tag, no_code, no_text, yes_text):
    def f(c0, deps, ctx):
        tags = _g(c0, "tags")
        n = _ed(c0, "editor1")
        v = _g(tags, tag)
        if v == "":
            return "<p>No decision made yet</p>"
        if v == no_code:
            return no_text
        return n if _has(n) else yes_text
    return f


TemplateReportingBias = _yes_no_editor(
    "biastype", "nobiastype", "<p>Risk of bias due to missing results will not be assessed</p>",
    "<p>Risk of bias due to missing results will be assessed</p>")
TemplateCertainty = _yes_no_editor(
    "certaintytype", "nocertaintytype", "<p>Certainty of findings will not be assessed</p>",
    "<p>Certainty of findings will be assessed</p>")


def TemplateRationale(c0, deps, ctx):
    r = _ed(c0, "editor1")
    t = r if _has(r) else "<p>No rationale available.</p>"
    if _living(ctx):
        r2 = _ed(c0, "editor2")
        t += "<h3>Rationale for making this a Living Systematic Review</h3>"
        t += r2 if _has(r2) else "<p>No rationale available.</p>"
    return t


def _label_spans(c0, deps, ctx):
    """TemplateKeywords / TemplateCountry / TemplateMeSH"""
    t = ""
    for item in _arr(_path(c0, "lists", "list1")):
        if t != "":
            t += "; "
        t = t + "<span>" + _s(_g(item, "label")) + "</span>"
    return "<p>" + t + "</p>"


def TemplatePopulation(c0, deps, ctx):
    n = _ed(c0, "editor1")
    t = "<h3>Included</h3>"
    t += n if _has(n) else "<p>No inclusion criteria defined yet</p>"
    n = _ed(c0, "editor2")
    if _has(n):
        t += "<h3>Excluded</h3>" + n
    return t


def _labels_joined(c0):
    return "; ".join(_s(_g(e, "label")) for e in _arr(_path(c0, "lists", "list1")))


def TemplateCondition(c0, deps, ctx):
    t = ""
    n = _labels_joined(c0)
    i = _ed(c0, "editor1")
    if n != "":
        t = t + "<p><i>" + n + "</i></p>"
    if _has(i):
        t += i
    return t


def _included_excluded(c0, tag_prefix):
    t = "<h3>Included</h3>"
    n = _labels_joined(c0)
    i = _ed(c0, "editor1")
    if n != "":
        t = t + "<p><i>" + tag_prefix + n + "</i></p>"
    if _has(i):
        t += i
    i = _ed(c0, "editor2")
    if i == "<p></p>":
        i = ""
    if i is not U and i != "":  # strict test: JSON null would still print the heading
        t += "<h3>Excluded</h3>"
        if _has(i):
            t += i
    return t


def TemplateIntervention(c0, deps, ctx):
    return _included_excluded(c0, "")


def TemplateComparator(c0, deps, ctx):
    yn = _path(c0, "tags", "comparatoryn")
    if yn == "":
        return "<p>No comparator decision made yet</p>"
    if yn == "comparatorn":
        return "<p>This review does not have any comparators</p>"
    # NB: "comparators" gets no extra sentence in the current (non-legacy) template.
    return _included_excluded(c0, "<span class='picoselected'>PICO tags selected: </span>")


def TemplateStudyDesign(c0, deps, ctx):
    n = _g(c0, "tags")
    rz, nr = _g(n, "randomized"), _g(n, "nonrandomized")
    if rz == "" and nr == "":
        t = "<p>No data types selected.</p>"
    elif rz != "" and nr == "":
        t = "<p>Only randomized study types will be included.</p>"
    elif rz == "" and nr != "":
        t = "<p>Only nonrandomized study types will be included.</p>"
    else:
        t = "<p>Both randomized and nonrandomized study types will be included.</p>"
    i = _ed(c0, "editor1")
    if _has(i):
        t += "<h3>Included</h3>" + i
    i = _ed(c0, "editor2")
    if _has(i):
        t += "<h3>Excluded</h3>" + i
    return t


def TemplateSearchDatabases(c0, deps, ctx):
    n = _arr(_path(c0, "lists", "list1"))
    t = ""
    if len(n) == 0:
        t += "<p>No databases selected yet.</p>"
    elif len(n) == 1 and n[0] == "Other":
        t += "<p>None of the major databases will be searched but other sources will be, as described below.</p>"
    elif len(n) == 1:
        t = t + "<p>The main source to be searched is <i>" + _s(n[0]) + "</i>.</p>"
    elif len(n) == 2 and n[0] == "Other":
        t = t + "<p>The main sources to be searched are <i>" + _s(n[1]) + "</i>.</p>"  # sic (plural)
    elif len(n) == 2 and n[1] == "Other":
        t = t + "<p>The main source to be searched is <i>" + _s(n[0]) + "</i>.</p>"
    else:
        t += "<p>The main sources to be searched are "
        e = ""
        for k in range(len(n)):
            if n[k] != "Other":
                if e != "" and k == len(n) - 1:
                    e += " and "
                elif e != "":
                    e += ", "
                e = e + "<i>" + _s(n[k]) + "</i>"
        t = t + e + ".</p>"
    d = _ed(c0, "editor1")
    if d is not U and d is not None and d != "":
        t += "<h3>Other sources that will be searched</h3>" + _s(d)
    return t


def TemplatePeerReview(c0, deps, ctx):
    if _path(c0, "tags", "peerreviewed") == "notpeerreviewed":
        return "<p>There has been no peer review of this planned review.</p>"
    e = _ed(c0, "editor1")
    return e if _has(e) else ""


def TemplateConflict(c0, deps, ctx):
    t = "<p>Declared individual interests are recorded under team member details."
    r = _find_dep(deps, "TemplateFunding")
    if r is U:
        r = {}
    lists = _g(r, "lists")
    cond = lists is not U and _g(lists, "list2") is not U and len(_g(lists, "list2")) > 0
    if not cond:
        # throws when the TemplateFunding dependency is absent (r.editors undefined) -> fallback
        d = _path(r, "editors", "editor2", "datahtml")
        cond = d is not U and d != ""
    if cond:
        t += " This review is funded by a commercial organisation."
    n = 0
    team = _find_dep(deps, "TemplateReviewTeam")
    if team is not U:
        for m in _arr(_path(team, "lists", "list1")):
            if _g(m, "role") == "team" and _g(m, "conflictyn") == "cofi":
                n += 1
    if n > 0:
        w = number_words(n)
        t = (t + " " + w[0].upper() + w[1:] + " review team member"
             + ("s have declared a " if n != 1 else " has declared a ") + "potential conflict of interest")
    t += "."
    o = _path(c0, "tags", "conflict")
    if o == "conflictn":
        t += " No additional interests are recorded for this review.</p>"
    elif o == "conflicty":
        t += "This review also notes the following interests:</p>"  # sic: no leading space
        e = _ed(c0, "editor1")
        if _has(e):
            t += e
    else:
        t += "</p>"
    return t


def TemplateReviewPublication(c0, deps, ctx):
    n = _g(c0, "tags")
    o = _arr(_path(c0, "lists", "list1"))
    t = ""
    wp = _g(n, "willpublish")
    if wp == "":
        t += "<p>Decision whether to publish has not been made yet.</p>"
    elif wp == "willpublishn":
        t += "<p>Results of the review will not be published.</p>"
        e = _ed(c0, "editor1")
        if _has(e):
            t += e
    else:
        if len(o) == 0:
            t += "<p>Results of the review will be published.</p>"
        else:
            t += "<p>Results of the review will be published in "
            for k in range(len(o)):
                if k != 0:
                    t += ", " if k < len(o) - 1 else " and "
                t = t + "<span>" + _s(_g(o[k], "label")) + "</span>"
            t += ".</p>"
        if _g(n, "preprintdoi") != "":
            t += "<h3>Preprint publication</h3>"
            if len(_keys(_g(n, "preprintdoicitation"))) > 0:
                t += _citation_markup(_g(n, "preprintdoicitation"))
            else:
                t += _s(_g(n, "preprintdoi"))
        pub = _g(n, "published")
        if pub == "":
            pass
        elif pub == "publishedn":
            t += "<h3>Journal publication</h3><p>Not yet published in a journal but will be in future.</p>"
        else:
            t += "<h3>Journal publication</h3>"
            if len(_keys(_g(n, "publisheddoicitation"))) > 0:
                t += _citation_markup(_g(n, "publisheddoicitation"))
            else:
                t += "<p>Published in an academic journal.</p>"
            e = _ed(c0, "editor2")
            if _has(e):
                t += "<h3>Additional information about publications</h3>" + e
    return t


def TemplateFunding(c0, deps, ctx):
    n = _g(c0, "tags")
    funders = list(_arr(_path(c0, "lists", "list1"))) + list(_arr(_path(c0, "lists", "list2")))
    o = _g(n, "fundingtype")
    t = ""
    if o == "fundingtypenoncom":
        if len(funders) > 0:
            t += "<p>"
            for k in range(len(funders)):
                if k > 0 and k == len(funders) - 1:
                    t += " and "
                elif k > 0:
                    t += ", "
                t = t + "" + _s(funders[k])
            t += ".</p>"
        if _g(n, "grantyn") == "grant":
            t += "<h3>Grant number</h3>" + _s(_g(n, "grantnumber"))
    elif o == "fundingtypesup":
        t += ("<p>Review has no specific/external funding but is supported by guarantor/review team "
              "(non-commercial) institutions.</p>")
    elif o == "fundingtypeno":
        t += ("<p>Review has no funding and no agreed support from an academic institution and is done in "
              "authors’ own time.</p>")
    else:
        t += "<p>No funding option chosen yet</p>"
    a, s, l = _ed(c0, "editor1"), _ed(c0, "editor2"), _ed(c0, "editor3")
    if _has(a):
        t += "<h3>Additional non-commercial funding information</h3>" + a
    if _has(s):
        t += "<h3>Additional commercial funding information</h3>" + s
    if _has(l):
        t += "<h3>Additional information about funding</h3>" + l
    return t


_SELECT3 = {
    "continue-uptodate": "<i>the review will be more up to date</i>",
    "continue-outcomes": "<i>the review looks at additional or different outcomes</i>",
    "continue-methods": "<i>the review uses improved methods</i>",
    "continue-conflict": "<i>there is some concern about potential conflicts of interest</i>",
    "continue-population": "<i>there are differences in population</i>",
    "continue-pico": "<i>there are differences in intervention or comparator</i>",
}


def TemplateCheckSimilar(c0, deps, ctx):
    cs = _path(c0, "tags", "checksimilar")
    t = ""
    if cs == "":
        t += "<p>No checking decision made yet</p>"
    elif cs == "notsimilar":
        # BUNDLE BUG: reads content[0].editor.datahtml (singular "editor" does not exist)
        # -> always throws -> Pn() leaves data.preview as it was (see _fallback).
        d = _path(c0, "editor", "datahtml")
        if d is U or d is None:
            t += "<p>No records were checked. The authors have not given a reason yet</p>"
        else:
            t += ("<p>When this review was registered the review team chose not to examine already registered "
                  "reviews that PROSPERO identified as similar to this review. The team gave the following "
                  "reason(s) for not checking</p>") + _s(d)
    else:
        now = ctx.get("now") or _dt.datetime.now().astimezone()
        t = (t + "<p><i>PROSPERO identified a number of existing PROSPERO records that were similar to this one "
             "(last check made on " + format_date(now, ctx) + "). These are shown below along with the reasons "
             "given by that the review team for the reviews being different and/or proceeding.</i></p>")
        mintocheck = _g(c0, "mintocheck")
        items = []
        for idx, e in enumerate(_arr(_path(c0, "lists", "list1"))):
            below_min = isinstance(mintocheck, (int, float)) and not isinstance(mintocheck, bool) and idx < mintocheck
            s1 = _g(e, "select1")
            if not (below_min or s1 == "similar" or s1 == "bogus"):
                items.append("")  # map() returned undefined; Array.join renders that as ""
                continue
            title = _g(e, "title")
            if not isinstance(title, str):
                raise _JSThrow("title.trim")
            li = "<li><span class='previewchecktitle'>"
            li = li + strip_tags(title.strip()) + " [published " + format_date(_g(e, "datefirstpublished"), ctx) + "]"
            li += "</span><span class='previewcheckaccno'>"
            li = li + " [" + _s(_g(e, "accessionnumber")) + "]. "
            li += "</span>"
            if s1 == "similar":
                li += "<span class='previewcheckreason'>"
                if _g(e, "select2") == "exit":
                    # sic: this branch never closes the <span>
                    li += ("The review was acknowledged as <b>similar</b> to the current review and the authors "
                           "chose to abandon it.")
                else:
                    li += "The review was acknowledged as <b>similar</b> but the authors opted to continue"
                    s3 = _arr(_g(e, "select3"))
                    if len(s3) > 0:
                        li += " because "
                    li += ", ".join(_SELECT3.get(x, "") if isinstance(x, str) else "" for x in s3)
                    other = _g(e, "select3other")
                    if not (other == "" or other is False or other == 0 or other == []):  # JS `"" != other`
                        li = li + '. The authors also noted: <i>"' + _s(other) + '</i>"'  # sic quote placement
                    li += "</span>"
            elif s1 == "bogus":
                li += "<span class='previewcheckreason'>The review was judged <b>not to be similar</b></span>"
            else:
                li += "<span class='previewcheckreason'><b>The authors did not check this review</b></span>"
            li += "</li>"
            items.append(li)
        joined = " ".join(items)
        if joined != "":
            t = t + "<ul>" + joined + "</ul>"
    return t


def _rob_tools(lst, other_code, editor):
    e, other = "", False
    for k in range(len(lst)):
        if lst[k] != other_code:
            if e != "":
                e += " and " if k == len(lst) - 1 else ", "
            e = e + "<i>" + _s(lst[k]).strip() + "</i>"
        else:
            other = True
    if not other:
        return e, ""
    d = _g(editor, "datahtml")  # only evaluated (and only able to throw) when "Other" is ticked
    return e, (_s(d) if (d is not U and d is not None) else "")


def TemplateRiskOfBias(c0, deps, ctx):
    n = _g(c0, "tags")
    l1, l2 = _path(c0, "lists", "list1"), _path(c0, "lists", "list2")
    a, s = _path(c0, "editors", "editor1"), _path(c0, "editors", "editor2")
    rt = _g(n, "robtype")
    if rt == "":
        return "<p>No option selected yet.</p>"
    if rt == "norobtype":
        return "<p>Risk of bias/study quality will not be assessed.</p>"
    t = ""
    if _g(n, "robrandomised") == "robrandomised":
        if len(_arr(l1)) == 0:
            t += "<p>No risk of bias/study quality tools have been selected yet.</p>"
        else:
            e, extra = _rob_tools(l1, "Other", a)
            t += "<p>Risk of bias will be assessed using: " + e + "</p>" + extra  # sic: no full stop
    if _g(n, "robnonrandomised") == "robnonrandomised":
        if len(_arr(l2)) == 0:
            t += "<p>No risk of bias/study quality tools for Nonrandomised studies have been selected yet.</p>"
        else:
            e, extra = _rob_tools(l2, "OtherNonrandomised", s)
            t += "<p>Risk of bias of nonrandomised studies will be assessed using: " + e + ".</p>" + extra
    rm = _g(n, "robmethod")
    if rm == "":
        t += "<p>No RoB method selected yet.</p>"
    elif rm == "robmethod2":
        t += ("<p>Data will be assessed independently by at least two people (or person/machine combination) "
              "with a process to resolve differences.</p>")
    elif rm == "robmethod1m":
        t += "<p>Data will be assessed by one person (or a machine) and checked by at least one other person.</p>"
    elif rm == "robmethod1":
        t += "<p>Data will be assessed by one person (or machine) only.</p>"
    ra = _g(n, "robadditional")
    if ra == "":
        t += "<p>Information not available on how to handle missing information.</p>"
    elif ra == "robadditional":
        t += ("<p>Additional information will be sought from study investigators if required information is "
              "unclear or unavailable in the study publications/reports.</p>")
    elif ra == "norobadditional":
        t += ("<p>Additional information will <b>not</b> be sought from study investigators if required "
              "information is unclear or unavailable in the study publications/reports.</p>")
    return t


def TemplateDataExtraction(c0, deps, ctx):
    n = _g(c0, "tags")
    em = _g(n, "extractionmethod")
    t = ""
    if em == "":
        t += "<p>No option selected yet.</p>"
    else:
        if em == "extractionmethodno":
            t += "Data will not be extracted from publications or reports"  # sic: no <p>
        elif em == "extractionmethod2":
            t += ("<p>Data will be extracted independently by at least two people (or person/machine "
                  "combination) with a process to resolve differences.</p>")
        elif em == "extractionmethod1m":
            t += "<p>Data will be extracted by one person (or a machine) and checked by at least one other person.</p>"
        elif em == "extractionmethod1":
            t += "<p>Data will be extracted by one person (or machine) only.</p>"
        else:
            d = _ed(c0, "editor1") if em == "extractionmethodother" else U
            t += _s(d) if (d is not U and d is not None) else "<p>Information not available.</p>"
        if em != "extractionmethodno":
            ea = _g(n, "extractionadditional")
            if ea == "":
                t += "<p>Information not available on how to handle missing data.</p>"
            elif ea == "extractionadditionalno":
                t += "<p>Authors will not be contacted for further information.</p>"
            elif ea == "extractionadditional":
                t += "<p>Authors will be asked to provide any required data not available in published reports.</p>"
    if _g(n, "extractiontype") == "extractionipd":
        t += "<p>Study datasets/IPD will be obtained from study investigators or via a data repository</p>"
        r = _ed(c0, "editor2")
        if _has(r):
            t += r
    return t


def _person_head(e):
    t = "<span class='person-name'>" + ("" if _g(e, "title") == "" else _s(_g(e, "title")) + " ")
    fn, ln = _g(e, "firstname"), _g(e, "lastname")
    return t + ("No name given." if (fn == "" or ln == "") else _s(fn) + " " + _s(ln)) + "</span>"


def _person_tail(e):
    orcid = _g(e, "orcid")
    t = "" if (orcid is U or orcid == "") else " ORCID: " + _s(orcid) + "."
    # sic: when organisation/country is empty the <span> is opened and never closed
    t = t + "<span>" + ("" if _g(e, "organisation") == "" else " " + _s(_g(e, "organisation")) + ".</span>")
    t = t + "<span>" + ("" if _g(e, "country") == "" else " " + _s(_g(e, "country")) + ".</span>")
    return t


def TemplateReviewTeam(c0, deps, ctx):
    members = _arr(_path(c0, "lists", "list1"))
    tags = _g(c0, "tags")
    t = ""
    for e in members:  # core team only (role == "team"), in list order
        if _g(e, "role") != "team":
            continue
        guarantor, contact, email = _g(tags, "guarantor"), _g(tags, "contact"), _g(e, "email")
        t += "<p>" + _person_head(e)
        if email == guarantor and email == contact:
            t += " (review guarantor and contact)"
        else:
            if email == guarantor:
                t += " (review guarantor)"
            t += ". "
        t += _person_tail(e) + "</p>"
        cy = _g(e, "conflictyn")
        if cy == "":
            t += " <p><span>No conflict of interest decision selected yet.</span></p>"
        elif cy == "cofi":
            t += "<i>Conflict of interest</i>"
            d = _path(e, "editors", "editor1", "datahtml")
            t += _s(d) if d is not U else "<p>Conflict of interest indicated but not yet given.</p>"
        else:
            t += " <p>No conflict of interest declared.</p>"
    for e in members:  # every member (any role) whose email is the named contact
        if _g(e, "email") == _g(tags, "contact"):
            email = _g(e, "email")
            t += " <h2>Named contact</h2><p>" + _person_head(e) + " "
            t += "" if (email is U or email == "") else "(" + _s(email) + ")."
            t += _person_tail(e) + "</p>"
    return t


def TemplateScreeningAdditional(c0, deps, ctx):
    # BUNDLE BUG: reads content[0].editor.datahtml ("editor" does not exist) -> always throws.
    # Effective preview = the sanitised editor1 HTML the editor callback stored just before.
    r = _path(c0, "editor", "datahtml")
    return r if _has(r) else ""


def TemplateOrgAffil(c0, deps, ctx):  # TemplateAdditionalInfo is identical
    r = _ed(c0, "editor1")
    return r if _has(r) else ""


def TemplateScreening(c0, deps, ctx):
    sm = _path(c0, "tags", "screeningmethod")
    if sm == "screeningmethod2":
        return ("<p>Studies will be screened independently by at least two people (or person/machine "
                "combination) with a process to resolve differences.</p>")
    if sm == "screeningmethod1m":
        return "<p>Studies will be screened by one person (or a machine) and checked by at least one other person.</p>"
    if sm == "screeningmethod1":
        return "<p>Studies will be screened by one person (or machine) only.</p>"
    # BUNDLE BUG ("screeningmethodother" or nothing chosen): content[0].editor.datahtml -> throws.
    d = _path(c0, "editor", "datahtml")
    if d is U:
        return "<p>No details supplied.</p>"
    return _s(d) if d != "" else ""


def TemplatePublishedSearch(c0, deps, ctx):
    r = _g(c0, "tags")
    ssa = _g(r, "searchstrategyavailable")
    if ssa == "nosearchstrategyavailable":
        return "<p>A full search strategy is not available.</p>"
    if ssa == "searchstrategyavailableupload":
        link = ctx.get("files_url", FILES_URL) + _s(_g(r, "pdf"))
        return ("<p>A full search strategy has been uploaded to PROSPERO. "
                'The PDF may be accessed through this link <a href="' + link + '" target="_blank">' + link + "</a>.</p>")
    # anything else, including "" (nothing chosen yet)
    return ("<p>A full search strategy is available in the full protocol as described in the "
            "<i>Availability of full protocol</i> section</p>")


def TemplateSearchLanguage(c0, deps, ctx):
    slr = _path(c0, "tags", "searchlanguagerestriction")
    if slr == "":
        return "<p>No selection made.</p>"
    if slr == "nosearchlanguagerestriction":
        return "<p>There are no language restrictions.</p>"
    e = _arr(_path(c0, "lists", "list1"))
    s = ""
    for k in range(len(e)):
        if s != "" and k == len(e) - 1:
            s += " and "
        elif s != "":
            s += ", "
        s += _s(_g(e[k], "label"))
    return "<p>The review will only include studies published in " + s + ".</p>"


def TemplateOtherStudyIDMethods(c0, deps, ctx):
    n = _arr(_path(c0, "lists", "list1"))
    t = ""
    if len(n) == 0:
        t += "No other methods will be used."  # sic: no <p>
    else:
        e = ""
        for k in range(len(n)):
            if e != "" and k == len(n) - 1:
                e += " and "
            elif e != "":
                e += ", "
            e = e + "<i>" + _s(n[k]) + "</i>"
        t = t + "<p>Other studies will be identified by: " + e + ".</p>"
    d = _ed(c0, "editor1")
    if d is not U and d is not None and d != "" and d != "<p></p>":
        t += "<h3>Additional information about identifying studies</h3>" + _s(d)
    return t


def TemplateUnpublishedStudies(c0, deps, ctx):
    r = _g(c0, "tags")
    un, pu = _g(r, "unpublishedstudies"), _g(r, "publishedstudies")
    if un == "unpublishedstudies" and pu == "publishedstudies":
        return "<p>Both published and unpublished studies will be sought.</p>"
    if pu == "publishedstudies":
        return "<p>Only published studies will be sought.</p>"
    if un == "unpublishedstudies":
        return "<p>Only unpublished studies will be sought.</p>"
    return "<p>No selection made.</p>"


def TemplateStudyDateRestrictions(c0, deps, ctx):
    r = _g(c0, "tags")
    if _g(r, "daterestrictions") == "nodaterestrictions":
        return "<p>There are no search date restrictions.</p>"
    sd, ed = _g(r, "startdaterestrictions"), _g(r, "enddaterestrictions")
    if sd == "nostartdaterestrictions" and ed == "noenddaterestrictions":
        return "<p>No search date restrictions specified yet.</p>"
    t = "<p>"
    if sd == "startdaterestrictions" and ed == "noenddaterestrictions":
        t = (t + "Databases will be searched for articles published from " + format_date(_g(r, "startdate"), ctx)
             + ", there are no search end date restrictions.")
    elif sd == "startdaterestrictions" and ed == "enddaterestrictions":
        t = (t + "Databases will be searched for articles published from " + format_date(_g(r, "startdate"), ctx)
             + " and before by " + format_date(_g(r, "enddate"), ctx) + ".")  # sic "before by"
    elif sd == "nostartdaterestrictions" and ed == "enddaterestrictions":
        t = (t + "Databases will be searched for articles published before " + format_date(_g(r, "enddate"), ctx)
             + ", there are no restrictions on search start date.")
    return t + "</p>"  # any other combination (sub-options still "") gives "<p></p>"


def TemplateReviewTimeline(c0, deps, ctx):
    r = _g(c0, "tags")
    liv = _living(ctx)
    t = "<p>"
    if _g(r, "startdate") != "":
        t = t + ("Baseline review s" if liv else "Review s") + "tart date: " + format_date(_g(r, "startdate"), ctx) + ". "
    else:
        t = t + ("No baseline review st" if liv else "No review s") + "tart date given."  # sic "sttart" when living
    t += "<br />"
    if _g(r, "enddate") != "":
        t = t + ("Baseline review e" if liv else "Review e") + "nd date: " + format_date(_g(r, "enddate"), ctx) + ". "
    else:
        t = t + ("No baseline review " if liv else "No review ") + "end date given."
    return t + "</p>"


def TemplatePublishedProtocol(c0, deps, ctx):
    r = _g(c0, "tags")
    pw = _g(r, "protocolwritten")
    t = ""
    if pw == "noprotocolwritten":
        t += "<p>A full protocol has not been written.</p>"
    elif pw == "protocolpublished":
        t += "<p>A full protocol has been written and published. "
        if _g(r, "doi") != "":
            t += "The protocol may be accessed here:"
            if len(_keys(_g(r, "doicitation"))) > 0:
                t += _citation_markup(_g(r, "doicitation"))
        else:
            t += "No link has been provided yet."
        t += "</p>"
    elif pw == "protocolupload":
        t += "<p>A full protocol has been written and uploaded to PROSPERO. "
        if _g(r, "protocolpermission") == "protocolpermission":
            link = ctx.get("files_url", FILES_URL) + _s(_g(r, "pdf"))
            t = t + 'The protocol may be accessed through this link <a href="' + link + '" target="_blank">' + link + "</a>."
        else:
            t += "The protocol will be made available after the review is completed."
        t += "</p>"
    elif pw == "other":  # no radio in the current UI produces this value (legacy/imported records)
        t += "<p>Details of protocol publication:</p><i>" + _s(_ed(c0, "editor2")) + "</i></p>"  # sic stray </p>
    else:
        # "protocolnotavailable" AND "" (nothing chosen yet). An empty editor renders as "undefined".
        t += "<p>A full protocol has been written but is not available because:</p><i>" + _s(_ed(c0, "editor1")) + "</i>"
    return t


_STAGES = [("pilot", "Pilot work"), ("searching", "Formal searching/study identification"),
           ("screening", "Screening search results against inclusion criteria"),
           ("extraction", "Data extraction or receipt of IPD"), ("rob", "Risk of bias/quality assessment"),
           ("synthesis", "Data synthesis")]


def TemplateReviewStage(c0, deps, ctx):
    n = _g(c0, "tags")
    liv = _living(ctx)
    t = "<div style='padding-top: 2rem; overflow-x:auto;''>"  # sic: doubled quote
    t += "<table class='preview-table'><thead><tr><th>Review stage</th><th class='preview-center'>Started</th>"
    t += "<th class='preview-center'>Completed</th></tr></thead><tbody>"
    for idx, (tag, caption) in enumerate(_STAGES):
        v = _g(n, tag)
        started, done = v in ("Started", "Completed"), v == "Completed"
        if idx:
            t += "<tr class='preview-spacer'><td/><td/><td/></tr>"
        t += "<tr class='preview-row'><td class='preview-caption'>" + caption + "</td>"
        t += "<td class='preview-border preview-" + ("green" if started else "blank") + "'>" + ("✓" if started else "") + "&nbsp;</td>"
        t += "<td class='preview-" + ("green" if done else "blank") + "'>" + ("✓" if done else "") + "</td></tr>"
    t += "</tbody></table>"
    if _g(n, "other") is not U:
        t += "<p><br />" + _s(_g(n, "other")) + "</p>"
    t += "</div>"
    i = _path(c0, "editors", "editor1")
    b = "baseline " if liv else ""
    t = t + "<div><h2> " + ("Baseline review status" if liv else "Review status") + "</h2>"
    cs = _g(n, "currentstatus")
    if cs == "ongoing":
        t = t + "<p>The " + b + "review is currently planned or ongoing.</p>"
    elif cs == "completed":
        t = t + "<p>The " + b + "review is completed.</p>"
    elif cs == "discontinued":
        t = t + "<p>The " + b + "review has been discontinued.</p>"
        t = t + "<h3>Reasons for discontinuing the " + b + "review</h3>"
        o = _g(i, "datahtml")
        t += "<p>No content available yet</p>" if _blank(o) else _s(o)
    t += "</div>"
    if liv:
        t += "<div><h2>Living review status</h2>"
        ls = _g(n, "livingcurrentstatus")
        if ls == "planned":
            t += "<p>The living review has not started.</p>"
        elif ls == "ongoing":
            t += "<p>The living review is currently ongoing.</p>"
        elif ls == "completed":
            t += "<p>The living review is completed.</p>"
        elif ls == "baselinediscontinued":
            t += "<p>The living review never started because the baseline review was discontinued.</p>"
        elif ls == "discontinued":
            ld = _g(n, "livingdiscontinued")
            reasons = {"notrelevant": "it is no longer relevant", "funding": "of funding issues",
                       "conclusive": "the evidence is already conclusive",
                       "lack": "there is a consistent lack of new evidence"}
            if isinstance(ld, str) and ld in reasons:
                t += "<p>The living review has been discontinued because " + reasons[ld] + ".</p>"
            else:
                t += "</h3>The living review has been discontinued</h3>"  # sic
                o = _path(c0, "editors", "editor1", "datahtml")  # sic: editor1, although the UI edits editor2
                t += "<p>No content available yet</p>" if _blank(o) else _s(o)
        else:
            t += "<p>The living review has not started.</p>"
        t += "</div>"
    return t


def TemplateDataSynthesis(c0, deps, ctx):
    n = _g(c0, "tags")
    i = _path(c0, "editors", "editor1")
    sy = _g(n, "synthesisyn")
    if sy is U or sy == "":
        return "<p>No decision about data synthesis made yet</p>"
    if sy == "synthesisn":
        return "<p>No formal data synthesis is planned - data will be described but not combined.</p>"
    if sy == "synthesisy":
        o = _g(i, "datahtml")
        return "<p>No content available yet</p>" if _blank(o) else _s(o)
    return ""


def _no_method(c0, deps, ctx):
    # The preview class has NO method for this section, so Pn() throws and data.preview keeps the
    # value the editor callback assigned: the sanitised HTML of editor1.
    raise _JSThrow("no preview method")


_BUILDERS = {
    "TemplateTitle": TemplateTitle,
    "TemplateOriginalTitle": TemplateOriginalTitle,
    "TemplateReviewType": TemplateReviewType,
    "TemplateCondition": TemplateCondition,
    "TemplateRationale": TemplateRationale,
    "TemplateReviewQuestion": _simple("<p>No review question available.</p>"),
    "TemplateKeywords": _label_spans,
    "TemplateCountry": _label_spans,
    "TemplateMeSH": _label_spans,
    "TemplatePopulation": TemplatePopulation,
    "TemplateIntervention": TemplateIntervention,
    "TemplateComparator": TemplateComparator,
    "TemplateStudyDesign": TemplateStudyDesign,
    "TemplateContext": _simple("<p>No context available.</p>"),
    "TemplateCheckSimilar": TemplateCheckSimilar,
    "TemplateReviewTimeline": TemplateReviewTimeline,
    "TemplatePublishedProtocol": TemplatePublishedProtocol,
    "TemplateUnpublishedStudies": TemplateUnpublishedStudies,
    "TemplateSearchDatabases": TemplateSearchDatabases,
    "TemplateSearchLanguage": TemplateSearchLanguage,
    "TemplateStudyDateRestrictions": TemplateStudyDateRestrictions,
    "TemplateOtherStudyIDMethods": TemplateOtherStudyIDMethods,
    "TemplatePublishedSearch": TemplatePublishedSearch,
    "TemplateScreening": TemplateScreening,
    "TemplateScreeningAdditional": TemplateScreeningAdditional,
    "TemplateDataExtraction": TemplateDataExtraction,
    "TemplateRiskOfBias": TemplateRiskOfBias,
    "TemplateReportingBias": TemplateReportingBias,
    "TemplateCertainty": TemplateCertainty,
    "TemplateOutcomesMain": _no_method,
    "TemplateOutcomesAdditional": _simple("<p>There are no additional outcomes.</p>"),
    "TemplateDataSynthesis": TemplateDataSynthesis,
    "TemplateReviewStage": TemplateReviewStage,
    "TemplateReviewPublication": TemplateReviewPublication,
    "TemplateReviewTeam": TemplateReviewTeam,
    "TemplateOrgAffil": TemplateOrgAffil,
    "TemplateFunding": TemplateFunding,
    "TemplatePeerReview": TemplatePeerReview,
    "TemplateAdditionalInfo": TemplateOrgAffil,
    "TemplateConflict": TemplateConflict,
    # not in the standard intervention template, but cheap to support:
    "TemplateRevisionNote": _simple("<p>No revision note entered yet.</p>"),
    "TemplateLiving": _simple("<p>No living review methodology available yet.</p>"),
}

SECTIONS = [s for s in _BUILDERS if s not in ("TemplateOriginalTitle", "TemplateRevisionNote", "TemplateLiving")]


def _fallback(section, c0):
    """What data.preview holds when the bundle's preview method throws.

    Every rich-text editor callback does `data.preview = zn(editor.datahtml)` *before* calling
    Pn(), so after a throw the preview is the sanitised HTML of the editor edited last. The
    sections that always throw (TemplateOutcomesMain, TemplateScreeningAdditional,
    TemplateScreening with "screeningmethodother", TemplateCheckSimilar with "notsimilar") have a
    single editor (editor1). If the user only clicked a radio and never typed, the preview just
    keeps its previous server value, which cannot be known here: pass ctx["fallback_preview"].
    """
    try:
        d = _ed(c0, "editor1")
    except _JSThrow:
        d = U
    return d if isinstance(d, str) else ""


def build_preview(section: str, content0: dict, deps: list, ctx: dict | None = None) -> str:
    ctx = dict(ctx or {})
    fn = _BUILDERS.get(section)
    try:
        if fn is None:
            raise _JSThrow("unknown section")
        out = fn(content0, deps if deps is not None else U, ctx)
        return out if isinstance(out, str) else _s(out)
    except (_JSThrow, TypeError, AttributeError, KeyError, IndexError):
        if ctx.get("fallback_preview") is not None:
            return ctx["fallback_preview"]
        return _fallback(section, content0)


# --------------------------------------------------------------------------- #
# OPTIONS: section -> tag name -> {stored code: UI label}
#   "lists.listN"   : values stored in content[0].lists.listN
#   "list1[].field" : per-item field of content[0].lists.list1
#   codes in <angle brackets> are placeholders for free/derived values
# Checkbox tags hold their own name when ticked and "" when not.
# Changing a top-level radio usually wipes the section first (bundle `Dn`): every
# editor -> {}, every list -> [], every tag -> "" (see API_NOTES.md, section e).
# --------------------------------------------------------------------------- #
_STAGE = {"Not started": "Not started", "Started": "Started", "Completed": "Completed"}
_DOICHK = {"checked": "DOI resolved via GET record/parsedoi/?doi=", "": "not checked"}

OPTIONS: dict = {
    "TemplateReviewType": {
        "livingyn": {"livingn": "This is a standard systematic review",
                     "livingy": "This is a living systematic review"},
    },
    "TemplateComparator": {
        "comparatoryn": {
            "comparatorn": "This review does not have any comparator(s) or control(s)",
            "comparator": "This review compares intervention(s) with a control or other intervention(s)",
            "comparators": "This review includes both comparative and non-comparative studies",
        },
    },
    "TemplateStudyDesign": {
        "randomized": {"randomized": "Randomised studies", "": "(unticked)"},
        "nonrandomized": {"nonrandomized": "Non-randomised studies", "": "(unticked)"},
    },
    "TemplateCheckSimilar": {
        "checksimilar": {"notsimilar": "I do not want to check ANY similar records (needs editor1, 10-200 words)",
                         "similar": "Show similar records"},
        "list1[].select1": {"bogus": "This review is different to our review",
                            "similar": "This review is similar to our review. It addresses a similar research question",
                            "": "(not assessed yet)"},
        "list1[].select2": {"exit": "I do not want to proceed with registration at this point",
                            "continue": "I will proceed with my registration", "": "(n/a)"},
        "list1[].select3": {  # array of codes; only meaningful when select2 == "continue"
            "continue-population": "There are differences in population",
            "continue-pico": "There are differences in intervention or comparator",
            "continue-outcomes": "Our review looks at additional or different outcomes",
            "continue-uptodate": "Our review will be more up to date",
            "continue-methods": "Our review uses improved methods",
            "continue-conflict": "There are concerns about potential conflicts of interest in the other review",
        },
        "list1[].select3other": {"<text>": "free-text other reason for continuing"},
        "list1[].select4": {},  # initialised to [] / "" (select4other); no UI control sets it in v2.0.42
    },
    "TemplateReviewTimeline": {
        "startdate": {"<ISO datetime>": "JSON of a JS Date, e.g. 2027-01-30T16:00:00.000Z = local midnight"},
        "enddate": {"<ISO datetime>": "as startdate; >= start + 1 month and >= today + 28 days"},
        "living": {"0": "set by server", "1": "set by server"},
        "livingendyn": {"livingendn": "The living part of the review does not have an end date",
                        "livingendy": "The living part of the review is expected to finish on: (UI block disabled)"},
    },
    "TemplatePublishedProtocol": {
        "protocolwritten": {
            "noprotocolwritten": "A full protocol has not been written",
            "protocolpublished": "A full protocol has been published and I have the DOI",
            "protocolupload": "Upload a full protocol to PROSPERO in PDF format",
            "protocolnotavailable": "A full protocol has been written but is not available (reason in editor1)",
            "other": "(legacy value, no radio) details of protocol publication in editor2",
        },
        "protocolpermission": {
            "protocolpermission": "I give permission for this file to be made publicly available now",
            "noprotocolpermission": "Do not make this file publicly available until the review end date",
        },
        "doichecked": _DOICHK,
        "pdf": {"<32 hex>.pdf": "filename returned by POST record/upload"},
    },
    "TemplateUnpublishedStudies": {
        "publishedstudies": {"publishedstudies": "We will search for published studies", "": "(unticked)"},
        "unpublishedstudies": {"unpublishedstudies": "We will search for unpublished studies", "": "(unticked)"},
    },
    "TemplateSearchDatabases": {
        # one string per ticked row of GET record/searchdbs/?recordversion= , kept sorted:
        #   DatabaseAcronym + (" - " + DatabaseName  if DatabaseName != DatabaseAcronym)
        "lists.list1": {"<Acronym>[ - <Name>]": "e.g. 'MEDLINE', 'CENTRAL - Cochrane Central Register of Controlled Trials'",
                        "Other": "Other sources (then editor1 is mandatory, 1-50 words)"},
    },
    "TemplateSearchLanguage": {
        "searchlanguagerestriction": {
            "nosearchlanguagerestriction": "No search language restrictions",
            "searchlanguagerestriction": "The review will only include studies published in specified languages",
        },
        "lists.list1": {"<language item>": "{id,label,type:'PROSPEROLANGUAGE'} from record/languagesearch"},
    },
    "TemplateStudyDateRestrictions": {
        "daterestrictions": {"nodaterestrictions": "There are no search date restrictions",
                             "daterestrictions": "There are search date restrictions"},
        "startdaterestrictions": {
            "nostartdaterestrictions": "There are no restrictions on the search start date (databases will be searched from inception)",
            "startdaterestrictions": "Databases will be searched for articles published from: <startdate>",
        },
        "enddaterestrictions": {
            "noenddaterestrictions": "There are no restrictions on search end dates (searches will be up to the date of searching)",
            "enddaterestrictions": "Databases will be searched for articles published up to: <enddate>",
        },
    },
    "TemplateOtherStudyIDMethods": {
        "lists.list1": {v: v for v in [  # stored verbatim; list kept in Array.sort() order
            "contacting authors or experts",
            "reference list checking (backward citation searching)",
            "searching conference proceedings",
            "searching dissertation and thesis databases",
            "searching trial or study registers",
            'looking through all the articles that cite the papers included in the review ("snowballing" or forward citation searching)',
        ]},
    },
    "TemplatePublishedSearch": {
        "searchstrategyavailable": {
            "nosearchstrategyavailable": "A search strategy is not available",
            "searchstrategyavailableupload": "Upload your search strategy to PROSPERO in PDF format",
            "searchstrategyavailable": "A full search strategy is available in the full protocol as described in the Availability of full protocol section",
        },
        # no control in v2.0.42 writes this tag; "searchstrategypermissionn" only appears in a
        # hard-coded legacy fixture inside the bundle. Leave whatever the GET returned.
        "searchstrategypermission": {"searchstrategypermissionn": "(legacy fixture value)"},
        "pdf": {"<32 hex>.pdf": "filename returned by POST record/upload"},
    },
    "TemplateScreening": {
        "screeningmethod": {
            "screeningmethod1": "Studies screened by one person (or machine) only",
            "screeningmethod2": "Studies screened independently by at least 2 people (or person/machine combination) with a process to resolve differences",
            "screeningmethod1m": "Studies screened by one person (or a machine) and checked by at least one other person",
            "screeningmethodother": "Other screening method (details in editor1, 1-50 words)",
        },
    },
    "TemplateDataExtraction": {
        "extractionmethod": {
            "extractionmethodno": "Data will not be extracted from publications or reports",
            "extractionmethod1": "Data will be extracted by one person (or machine) only",
            "extractionmethod2": "Data will be extracted independently by at least two people (or person/machine combination) with a process to resolve differences",
            "extractionmethod1m": "Data will be extracted by one person (or a machine) and checked by at least one other person",
            "extractionmethodother": "Other data extraction method (details in editor1, 5-50 words)",
        },
        "extractionadditional": {
            "extractionadditionalno": "No, authors will not be contacted",
            "extractionadditional": "Yes, authors will be asked to provide any required data not available in published reports",
        },
        "extractiontype": {
            "extractionno": "No - IPD will not be sought",
            "extractionipd": "Yes - study datasets/IPD will be obtained from study investigators or via a data repository (details in editor2)",
        },
    },
    "TemplateRiskOfBias": {
        "robtype": {"robtype": "Risk of bias/study quality will be assessed",
                    "norobtype": "Risk of bias/study quality will not be assessed"},
        # not user-chosen: forced to "robrandomised" when record/robtools returns a "Randomised" group
        "robrandomised": {"robrandomised": "randomised-study tool list applies", "": "does not apply"},
        "robnonrandomised": {"robnonrandomised": "non-randomised tool list applies", "": "does not apply"},
        "robmethod": {
            "robmethod2": "Studies will be assessed independently by at least two people (or person/machine combination) with a process to resolve differences",
            "robmethod1m": "Studies will be assessed by one person (or a machine) and checked by at least one other person",
            "robmethod1": "Studies will be assessed by one person (or machine) only",
        },
        "robadditional": {
            "robadditional": "Yes, additional information will be sought from study investigators",
            "norobadditional": "No, additional information will not be sought from study investigators",
        },
        # one string per ticked tool of GET record/robtools/?recordversion= , kept sorted:
        #   ToolName + (" - " + Description  if the tool has a Description)
        "lists.list1": {"<ToolName>[ - <Description>]": "e.g. 'Cochrane RoB-2'",
                        "Other": "Other (then editor1 is mandatory, 1-50 words)"},
        # v2.0.42 renders NO control for list2 / robnonrandomised (they stay [] / ""). The preview code
        # looks for "OtherNonrandomised" while the validator looks for "Other" + editor2.
        "lists.list2": {"<ToolName>[ - <Description>]": "non-randomised tools (unused by the current UI)",
                        "OtherNonrandomised": "Other (unused by the current UI)"},
    },
    "TemplateReportingBias": {
        "biastype": {"nobiastype": "No - risk of bias due to missing results will not be assessed",
                     "biastype": "Yes - risk of bias due to missing results will be assessed"},
    },
    "TemplateCertainty": {
        "certaintytype": {"nocertaintytype": "No - certainty of findings will not be assessed",
                          "certaintytype": "Yes - certainty of findings will be assessed (editor1 mandatory, 5-250 words)"},
    },
    "TemplateDataSynthesis": {
        "synthesisyn": {"synthesisn": "No formal data synthesis of is planned - data will be described but not combined.",
                        "synthesisy": "Formal synthesis is planned. (editor1 mandatory, 30-500 words)"},
    },
    "TemplateReviewStage": {
        "pilot": _STAGE, "searching": _STAGE, "screening": _STAGE,
        "extraction": _STAGE, "rob": _STAGE, "synthesis": _STAGE,
        "currentstatus": {
            "ongoing": "The review is planned or ongoing",
            "completed": "The review is completed (radio disabled unless PublicationStatus == 'Registered')",
            "discontinued": "The review has been discontinued (reason in editor1, 10-100 words)"},
        "livingcurrentstatus": {
            "planned": "The living review is not started", "ongoing": "The living review is ongoing",
            "completed": "The living review is completed",
            "discontinued": "The living review has been discontinued",
            "baselinediscontinued": "(set automatically when currentstatus becomes 'discontinued')"},
        # BUNDLE BUG: the radios are named "livingcurrentdiscontinued", so the UI writes that tag,
        # while preview + validation read "livingdiscontinued". Set both to be safe (living reviews only).
        "livingdiscontinued": {"notrelevant": "No longer relevant", "funding": "Funding issues",
                               "conclusive": "Evidence is already conclusive",
                               "lack": "Consistent lack of new evidence", "other": "Other (editor2)"},
        "livingcurrentdiscontinued": {"notrelevant": "No longer relevant", "funding": "Funding issues",
                                      "conclusive": "Evidence is already conclusive",
                                      "lack": "Consistent lack of new evidence", "other": "Other"},
        "other": {"<text <= 50 chars>": "only if the tag exists in the GET (legacy records)"},
    },
    "TemplateReviewPublication": {
        "willpublish": {"willpublishn": "We do not plan on publishing the results of this review (reason in editor1, 5-50 words)",
                        "willpublishy": "We plan to publish the results of this review"},
        "lists.list1": {"<language item>": "publication languages, items from record/languagesearch"},
        "preprint": {"preprinty": "The review is published on a preprint server", "": "(unticked)"},
        "published": {"publishedn": "Not yet published in a journal but will be in future",
                      "publishedy": "Published in an academic journal"},
        "preprintdoichecked": _DOICHK, "publisheddoichecked": _DOICHK,
    },
    "TemplateReviewTeam": {
        "list1[].role": {
            "team": "The person is part of the core team and should appear in the team list and citation",
            "admin": "The person is not part of the core team and should not appear in the team list or citation"},
        "list1[].conflictyn": {
            "nocofi": "No potential conflicts of interest to declare for this review",
            "cofi": "Potential conflicts of interest for this review (member editors.editor1, 5-100 words)",
            "": "(not chosen yet - blocks completion)"},
        "list1[].title": {v: (v or "None") for v in ["", "Mr", "Mrs", "Miss", "Ms", "Dr", "Professor",
                                                      "Assistant Professor", "Associate Professor", "Mx", "Misc", "Ind"]},
        "list1[].status": {"ok": "member passed the contact-form validation", "error": "failed validation",
                           "": "untouched"},
        "list1[].country": {"<name>": "one of the fixed <option> names in the contact form, e.g. 'Taiwan (R.O.C)', "
                                      "'United States of America', 'England' (note: differs from record/countrysearch labels)"},
        "guarantor": {"<email>": "email of the core-team member who is review guarantor"},
        "contact": {"<email>": "email of the member who is the named contact"},
    },
    "TemplateFunding": {
        "fundingtype": {
            "fundingtypesup": "Review has no specific/external funding but is supported by guarantor/review team (non-commercial) institutions",
            "fundingtypeno": "Review has no funding and no agreed support from an academic institution and is done in authors’ own time",
            "fundingtypenoncom": "Review is fully or partially funded",
        },
        "grantyn": {"nogrant": "I do not have a grant/award number", "grant": "I have a grant/award number"},
        "lists.list1": {"<Funder>": "non-commercial funder names (strings) from GET record/funders?item=<RecordTemplateID>"},
        "lists.list2": {"<Funder>": "commercial funder names (strings), same endpoint (Region == 'Commercial')"},
    },
    "TemplatePeerReview": {
        "peerreviewed": {"notpeerreviewed": "Not peer reviewed",
                         "peerreviewed": "Peer reviewed (details in editor1, 10-200 words)"},
    },
    "TemplateConflict": {
        "conflict": {"conflictn": "No other potential conflicts of interest to declare for this review",
                     "conflicty": "Other potential conflicts of interest to declare for this review (editor1, 10-200 words)"},
    },
    # list-only sections (item = {id, label, display, type[, count]} built from a lookup result)
    "TemplateKeywords": {"lists.list1": {"<item>": "type 'PROSPEROKEYWORD' (record/keywords; new terms allowed); min 3"}},
    "TemplateCountry": {"lists.list1": {"<item>": "type 'PROSPEROCOUNTRY', id = ISO-2 (record/countrysearch); min 1"}},
    "TemplateMeSH": {"lists.list1": {"<item>": "type 'AUTOMESH' (record/mod) or from record/meshsearch; min 1"}},
    "TemplateCondition": {"lists.list1": {"<item>": "Cochrane PICO concept (data.cochrane.org), type = ontology URL"}},
    "TemplateIntervention": {"lists.list1": {"<item>": "Cochrane PICO concept"}},
}
OPTIONS["TemplateComparator"]["lists.list1"] = {"<item>": "Cochrane PICO concept"}


# --------------------------------------------------------------------------- #
# Self-test against the captured traffic:  python3 previews.py [net_detail.json] [tz]
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import json
    import os
    import sys

    here = os.path.dirname(os.path.abspath(__file__))
    cap = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "net_detail.json")
    tz = sys.argv[2] if len(sys.argv) > 2 else "Asia/Taipei"  # zone of the browser that made the capture
    with open(cap) as fh:
        net = json.load(fh)

    def first_diff(a, b, width=70):
        i = 0
        while i < min(len(a), len(b)) and a[i] == b[i]:
            i += 1
        lo = max(0, i - 25)
        return i, a[lo:i + width], b[lo:i + width]

    results = []
    for key, entry in net.items():
        if entry.get("method") != "POST" or not entry.get("url", "").endswith("/api/record/section"):
            continue
        body = entry["detail"].get("requestBody")  # requestHeaders are never read
        if isinstance(body, str):
            body = json.loads(body)
        data = body["data"]
        content = data["content"]
        want = data.get("preview") or ""
        ctx = {"IsLiving": data.get("IsLiving", 0), "tz": tz}
        if data["section"] == "TemplateCheckSimilar":
            # the preview embeds the browser's "today"; recover it from the captured text
            m = _re.search(r"last check made on (\d{1,2}) (\w+) (\d{4})\)", want)
            if m:
                ctx["now"] = _dt.date(int(m.group(3)), _MONTHS.index(m.group(2)) + 1, int(m.group(1)))
        got = build_preview(data["section"], content[0], content[1] if len(content) > 1 else [], ctx)
        ok = got == want
        results.append((key, data["section"], ok))
        print(f"{'PASS' if ok else 'FAIL'}  {data['section']:<30} status={data.get('status')}  len={len(want)}")
        if not ok:
            i, g, w = first_diff(got, want)
            print(f"      first difference at char {i} (got len {len(got)}, want len {len(want)})")
            print(f"      got : {g!r}")
            print(f"      want: {w!r}")
    n_ok = sum(1 for r in results if r[2])
    secs = {r[1] for r in results}
    print(f"\n{n_ok}/{len(results)} captured POSTs reproduced; "
          f"{len({r[1] for r in results if r[2]})}/{len(secs)} distinct sections have a passing POST")
    # Sections never POSTed in the capture: check against the server-stored PreviewHTML that the
    # captured GET record/template returned for already-completed sections.
    extra = {}
    for entry in net.values():
        if "/api/record/template" not in entry.get("url", ""):
            continue
        tb = entry["detail"].get("body")
        tb = json.loads(tb) if isinstance(tb, str) else tb
        for block in tb.get("json", []):
            for item in block.get("blockcontent", []):
                sec = item.get("TemplateSection")
                if sec in SECTIONS and sec not in secs and item.get("FieldStatus") == 100:
                    c = item.get("content") or [{}]
                    got = build_preview(sec, c[0], c[1] if len(c) > 1 else [],
                                        {"IsLiving": tb["record"].get("IsLiving", 0), "tz": tz})
                    stored = item.get("PreviewHTML") or ""
                    if stored == "None":  # the server renders a NULL/empty preview as the string "None"
                        stored = ""
                    extra[sec] = got == stored
                    print(f"{'PASS' if extra[sec] else 'FAIL'}  {sec:<30} (vs PreviewHTML in GET record/template)")
                    if not extra[sec]:
                        print("      got :", repr(got[:120]))
                        print("      want:", repr(stored[:120]))
    print("sections with no captured evidence at all (ported from the bundle only):",
          ", ".join(s for s in SECTIONS if s not in secs and s not in extra) or "none")
