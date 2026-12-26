#!/usr/bin/env python3
"""Compact access to research databases for the evidence-check skill.

Sources: Europe PMC (includes PubMed), PubMed Central, ClinicalTrials.gov, OpenAlex.
Standard library only. Papers are cached in .evidence/cache so quotes can be verified.

  search -t creatine -t "memory|cognition" --type meta     find papers
  read PMID [PMID ...] [--list | --sections results]       abstract or full-text sections
  check PMID [PMID ...]                                    retractions, errata, comments
  trials --intervention creatine --condition memory        registered trials
  trial NCT01234567                                        registered outcomes of one trial
  verify RUN_DIR                                           check quotes and numbers
  table RUN_DIR                                            merged findings, compact
"""
import argparse, datetime, html, json, os, queue, re, sys, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
NCBI = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
CTGOV = "https://clinicaltrials.gov/api/v2/studies"
OPENALEX = "https://api.openalex.org/works/pmid:"
CACHE = Path(os.environ.get("EVIDENCE_DIR", ".evidence")) / "cache"
TYPES = {
    "meta": '(PUB_TYPE:"meta-analysis" OR PUB_TYPE:"systematic review")',
    "rct": 'PUB_TYPE:"randomized controlled trial"',
    "observational": '(PUB_TYPE:"observational study" OR TITLE_ABS:"cohort" OR TITLE_ABS:"case-control")',
    "animal": '(KW:"Animals" NOT KW:"Humans")',
    "invitro": '(KW:"In Vitro Techniques" OR KW:"Cells, Cultured" OR KW:"Cell Line")',
    "any": "",
}


class SourceError(Exception):
    pass


def fetch(url, params=None, timeout=15, tries=2):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    host = urllib.parse.urlparse(url).netloc
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise SourceError(f"{host}: HTTP {e.code}")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == tries - 1:
                raise SourceError(f"{host}: {getattr(e, 'reason', e)}")
        time.sleep(1.5)


def fetch_json(url, params=None):
    try:
        return json.loads(fetch(url, params))
    except ValueError as e:
        raise SourceError(f"unreadable reply from {urllib.parse.urlparse(url).netloc}: {e}")


def clean(text):
    text = re.sub(r"</?(?:h\d|p|sec|title)[^>]*>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


def cache_path(pmid):
    if not re.fullmatch(r"\d{1,9}", str(pmid)):
        raise SystemExit(f"Not a PMID: {pmid}")
    return CACHE / f"{pmid}.json"


def load(pmid):
    p = cache_path(pmid)
    return json.loads(p.read_text()) if p.exists() else None


def save(paper):
    CACHE.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=CACHE)
    with os.fdopen(fd, "w") as f:
        json.dump(paper, f, ensure_ascii=False)
    os.replace(tmp, cache_path(paper["pmid"]))


def tested_on(mesh, types):
    """Label from PubMed indexing only. New papers are often not indexed yet."""
    names = {m.lower() for m in mesh}
    human, animal = "humans" in names, "animals" in names
    cells = any(n in names for n in ("in vitro techniques", "cells, cultured", "cell line", "cell line, tumor"))
    if human and animal:
        return "human+animal"
    if human:
        return "human+cells" if cells else "human"
    if animal:
        return "animal"
    if cells:
        return "cells"
    if any("clinical trial" in t or "randomized" in t for t in types):
        return "human"
    return "not-indexed"


def to_paper(r):
    types = [t.lower() for t in (r.get("pubTypeList") or {}).get("pubType", [])]
    mesh = [m["descriptorName"] for m in (r.get("meshHeadingList") or {}).get("meshHeading", [])]
    notes = [
        {"type": c.get("type", ""), "id": c.get("id", ""), "ref": c.get("reference", "")}
        for c in (r.get("commentCorrectionList") or {}).get("commentCorrection", [])
    ]
    retracted = "retracted publication" in types or any(n["type"].lower() == "retraction in" for n in notes)
    return {
        "pmid": r.get("pmid") or r.get("id"), "pmcid": r.get("pmcid"), "doi": r.get("doi"),
        "title": clean(r.get("title")), "year": r.get("pubYear"),
        "journal": ((r.get("journalInfo") or {}).get("journal") or {}).get("title", ""),
        "types": types, "tested_on": tested_on(mesh, types), "notes": notes, "retracted": retracted,
        "cited": r.get("citedByCount", 0), "abstract": clean(r.get("abstractText")),
        "registry": sorted(set(re.findall(r"NCT\d{8}", r.get("abstractText") or ""))),
    }


def epmc_search(query, n):
    d = fetch_json(EPMC + "search", {"query": query, "format": "json", "pageSize": n, "resultType": "core"})
    papers = []
    for r in d.get("resultList", {}).get("result", []):
        p = to_paper(r)
        old = load(p["pmid"])
        if old and old.get("sections"):
            p["sections"] = old["sections"]
        save(p)
        papers.append(p)
    return d.get("hitCount", 0), papers


def get_paper(pmid):
    p = load(pmid)
    if p:
        return p
    _, found = epmc_search(f"EXT_ID:{pmid} AND SRC:MED", 1)
    if not found:
        raise SystemExit(f"PMID {pmid} not found")
    return found[0]


def short_type(p):
    for key, label in (("meta-analysis", "META"), ("systematic review", "SYSREV"),
                       ("randomized controlled trial", "RCT"), ("clinical trial", "TRIAL"),
                       ("observational study", "OBS"), ("review", "REVIEW")):
        if any(key in t for t in p["types"]):
            return label
    return "PAPER"


def line(p):
    flags = " **RETRACTED**" if p["retracted"] else ""
    pmc = "pmc" if p["pmcid"] else "abstract-only"
    return (f'{p["pmid"]} | {p["year"]} | {short_type(p)} | {p["tested_on"]} | {pmc} | '
            f'cited {p["cited"]} | {p["title"]}{flags}')


def cmd_search(a):
    groups = []
    for t in a.term:
        words = [w.strip().replace('"', "") for w in t.split("|") if w.strip()]
        groups.append("(" + " OR ".join(f'TITLE_ABS:"{w}"' for w in words) + ")")
    parts = groups + ([TYPES[a.type]] if TYPES[a.type] else []) + ["SRC:MED"]
    if a.since:
        parts.append(f"PUB_YEAR:[{a.since} TO 3000]")
    query = " AND ".join(parts)
    if a.sort == "date":
        query += " sort_date:y"
    elif a.sort == "cited":
        query += " sort_cited:y"
    total, papers = epmc_search(query, a.n)
    print(f"{total} papers match; showing {len(papers)}")
    print("PMID | year | type | tested on | text | citations | title")
    for p in papers:
        print(line(p))


def local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def parse_sections(xml):
    root = ET.fromstring(xml)
    body = next((e for e in root.iter() if local(e.tag) == "body"), None)
    if body is None:
        return {}
    out = {}
    for i, sec in enumerate(c for c in body if local(c.tag) == "sec"):
        title = next((clean("".join(c.itertext())) for c in sec if local(c.tag) == "title"), "") or f"section {i + 1}"
        chunks = []

        def walk(e):
            tag = local(e.tag)
            has_table = any(local(x.tag) == "tr" for x in e.iter())
            if tag in ("p", "title", "caption") and has_table:
                chunks.append((e.text or "").strip())
                for c in e:
                    walk(c)
                    chunks.append((c.tail or "").strip())
            elif tag in ("p", "title", "caption"):
                chunks.append(re.sub(r"\s+", " ", "".join(e.itertext())).strip())
            elif tag == "tr":
                chunks.append(" | ".join(re.sub(r"\s+", " ", "".join(c.itertext())).strip() for c in e))
            else:
                for c in e:
                    walk(c)

        for c in sec:
            if local(c.tag) != "title":
                walk(c)
        while title in out:
            title += " (cont.)"
        out[title] = "\n".join(x for x in chunks if x)
    return out


def full_text(p):
    if p.get("sections"):
        return p["sections"], None
    if not p["pmcid"]:
        return {}, "no free full text in PubMed Central"
    num = p["pmcid"].replace("PMC", "")
    problems = []
    sources = ((EPMC + f'{p["pmcid"]}/fullTextXML', None),
               (NCBI + "efetch.fcgi", {"db": "pmc", "id": num, "retmode": "xml"}))
    # Ask both at once: either can hang, and the first good copy is enough.
    # Daemon threads, so a hanging source doesn't delay exit.
    answers = queue.Queue()

    def ask(url, params):
        try:
            answers.put((parse_sections(fetch(url, params, 12, 1)), None))
        except Exception as e:
            answers.put(({}, str(e)))

    for source in sources:
        threading.Thread(target=ask, args=source, daemon=True).start()
    for _ in sources:
        sections, problem = answers.get()
        if sections:
            p["sections"] = sections
            save(p)
            return sections, None
        problems.append(problem or "publisher does not release the text")
    return {}, "; ".join(problems)


def cmd_read(a):
    for i, pmid in enumerate(a.pmids):
        if i:
            print("\n" + "=" * 40)
        read_one(pmid, a)


def read_one(pmid, a):
    p = get_paper(pmid)
    print(line(p))
    print(f'{p["journal"]} | https://doi.org/{p["doi"]}' if p["doi"] else p["journal"])
    if p["registry"]:
        print("Registered as:", ", ".join(p["registry"]))
    if not (a.list or a.sections):
        print("\nABSTRACT\n" + (p["abstract"] or "(none)"))
        return
    sections, problem = full_text(p)
    if not sections:
        print(f"\nFULL TEXT UNAVAILABLE ({problem}). Mark this paper read=abstract.\n\nABSTRACT\n{p['abstract'] or '(none)'}")
        return
    if a.list:
        for t, s in sections.items():
            print(f"- {t} ({len(s)} characters)")
        return
    wanted = [w.strip().lower() for w in a.sections.split(",") if w.strip()]
    hit = False
    for t, s in sections.items():
        if any(w in t.lower() for w in wanted):
            hit = True
            cut = f"\n[... cut at {a.max_chars} of {len(s)} characters; raise --max-chars]" if len(s) > a.max_chars else ""
            print(f"\n## {t}\n{s[:a.max_chars]}{cut}")
    if not hit:
        print("\nNo section matches. Available:", "; ".join(sections))


def cmd_check(a):
    def one(pmid):
        p = get_paper(pmid)
        try:
            alex = fetch_json(OPENALEX + pmid, {"select": "is_retracted"}).get("is_retracted")
        except SourceError as e:
            alex = f"unknown ({e})"
        return p, alex

    with ThreadPoolExecutor(4) as ex:
        for p, alex in ex.map(one, a.pmids):
            bad = p["retracted"] or alex is True
            print(f'{p["pmid"]} | {"RETRACTED - do not use" if bad else "no retraction found"} | OpenAlex retracted: {alex}')
            for n in p["notes"]:
                if n["type"].lower() not in ("cites", "cited in"):
                    print(f'  {n["type"]}: {n["id"]} {n["ref"]}')


def trial_row(s):
    ps = s["protocolSection"]
    st, ident = ps["statusModule"], ps["identificationModule"]
    refs = ps.get("referencesModule", {}).get("references", [])
    papers = [r["pmid"] for r in refs if r.get("pmid") and r.get("type") in ("RESULT", "DERIVED")]
    done = (st.get("completionDateStruct") or {}).get("date", "")
    old = done[:4].isdigit() and int(done[:4]) <= datetime.date.today().year - 2
    silent = st["overallStatus"] == "COMPLETED" and old and not s.get("hasResults") and not papers
    n = ps.get("designModule", {}).get("enrollmentInfo", {}).get("count", "?")
    out = "results posted" if s.get("hasResults") else ("papers " + ",".join(papers[:5]) if papers else "no linked results")
    return silent, f'{ident["nctId"]} | {st["overallStatus"]} | ended {done or "?"} | n={n} | {out} | {ident["briefTitle"]}'


def cmd_trials(a):
    params = {"pageSize": a.n, "countTotal": "true", "query.intr": a.intervention,
              "fields": "NCTId,BriefTitle,OverallStatus,HasResults,EnrollmentCount,CompletionDate,ReferencePMID,ReferenceType"}
    if a.condition:
        params["query.cond"] = a.condition
    if a.outcome:
        params["query.outc"] = a.outcome
    d = fetch_json(CTGOV, params)
    rows = [trial_row(s) for s in d.get("studies", [])]
    print(f'{d.get("totalCount", 0)} registered trials match; showing {len(rows)}')
    for silent, text in rows:
        print(("[SILENT] " if silent else "") + text)
    if any(s for s, _ in rows):
        print("[SILENT] = finished 2+ years ago, no results posted or linked. Results may still exist unlinked: search before calling it unpublished.")


def cmd_trial(a):
    if not re.fullmatch(r"NCT\d{8}", a.nct):
        raise SystemExit(f"Not an NCT number: {a.nct}")
    s = fetch_json(f"{CTGOV}/{a.nct}")
    print(trial_row(s)[1])
    o = s["protocolSection"].get("outcomesModule", {})
    for key, label in (("primaryOutcomes", "PRIMARY"), ("secondaryOutcomes", "SECONDARY")):
        for x in o.get(key, [])[:12]:
            print(f'{label}: {x.get("measure", "")} [{x.get("timeFrame", "")}]')


def norm(s):
    s = html.unescape(s or "").lower()
    for a, b in (("\u00b7", "."), ("\u2212", "-"), ("\u2013", "-"), ("\u2014", "-"), ("\u2011", "-"),
                 ("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"')):
        s = s.replace(a, b)
    return re.sub(r"\s+", "", s)


def numbers(s):
    s = re.sub(r"(?<=\d)[,\u2009\u00a0 ](?=\d{3}(?!\d))", "", (s or "").replace("\u00b7", "."))
    return {x.lstrip("0") if x.startswith("0.") else x for x in re.findall(r"\d*\.\d+|\d+", s)}


def findings(run):
    files = sorted(Path(run).glob("*.json"))
    if not files:
        raise SystemExit(f"No findings (*.json) in {run}")
    for f in files:
        try:
            rows = json.loads(f.read_text())
        except ValueError as e:
            raise SystemExit(f"{f}: not valid JSON ({e})")
        for r in rows:
            yield f.stem, r


def verify_row(r):
    pmid = str(r.get("pmid", ""))
    p = load(pmid) if pmid.isdigit() else None
    if not p:
        return ["paper was never opened"]
    problems = ["RETRACTED"] if p["retracted"] else []
    source = "\n".join([p["title"], p["abstract"], *p.get("sections", {}).values()])
    quote = r.get("quote", "")
    if len(quote.split()) < 5:
        problems.append("quote missing or too short")
    elif norm(quote) not in norm(source):
        problems.append("quote not in source")
    missing = numbers(f'{r.get("result", "")} {r.get("n", "")}') - numbers(source)
    if missing:
        problems.append("numbers not in source: " + ", ".join(sorted(missing)))
    if r.get("read") == "full" and not p.get("sections"):
        problems.append("marked read=full but only the abstract was opened")
    return problems


def cmd_verify(a):
    total = bad = 0
    for src, r in findings(a.run):
        total += 1
        problems = verify_row(r)
        if problems:
            bad += 1
            print(f'FAIL {src} {r.get("pmid")}: {"; ".join(problems)}')
    print(f"{total - bad} of {total} findings passed")
    sys.exit(1 if bad else 0)


def cmd_table(a):
    for src, r in findings(a.run):
        p = load(r["pmid"]) if str(r.get("pmid", "")).isdigit() else None
        state = "; ".join(verify_row(r)) or "ok"
        print(f'[{src}] {r.get("pmid")} {p["year"] if p else ""} | {r.get("claim", "")} | {r.get("design", "")} | {r.get("tested_on", "")} | '
              f'n={r.get("n", "?")} | {r.get("direction", "")} | {r.get("result", "")} | read={r.get("read", "")} | '
              f'concerns: {r.get("concerns", "") or "-"} | check: {state} | doi:{p["doi"] if p else "?"}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search"); s.set_defaults(f=cmd_search)
    s.add_argument("-t", "--term", action="append", required=True, help="one concept; synonyms split by |")
    s.add_argument("--type", choices=TYPES, default="any"); s.add_argument("-n", type=int, default=12)
    s.add_argument("--since", type=int); s.add_argument("--sort", choices=("relevance", "date", "cited"), default="relevance")
    s = sub.add_parser("read"); s.set_defaults(f=cmd_read)
    s.add_argument("pmids", nargs="+"); s.add_argument("--list", action="store_true"); s.add_argument("--sections")
    s.add_argument("--max-chars", type=int, default=9000)
    s = sub.add_parser("check"); s.set_defaults(f=cmd_check); s.add_argument("pmids", nargs="+")
    s = sub.add_parser("trials"); s.set_defaults(f=cmd_trials)
    s.add_argument("--intervention", required=True); s.add_argument("--condition"); s.add_argument("--outcome")
    s.add_argument("-n", type=int, default=15)
    s = sub.add_parser("trial"); s.set_defaults(f=cmd_trial); s.add_argument("nct")
    s = sub.add_parser("verify"); s.set_defaults(f=cmd_verify); s.add_argument("run")
    s = sub.add_parser("table"); s.set_defaults(f=cmd_table); s.add_argument("run")
    a = ap.parse_args()
    try:
        a.f(a)
    except SourceError as e:
        raise SystemExit(f"SOURCE UNAVAILABLE: {e}. Say so in the report; do not treat this as 'no evidence'.")


if __name__ == "__main__":
    main()
