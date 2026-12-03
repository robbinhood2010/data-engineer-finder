"""Fetch remote data engineering, big data and AML / fraud data jobs from LinkedIn
and build the website into the `site` folder.

Run every day by GitHub Actions (.github/workflows/update.yml).

    python3 update_jobs.py site [URL of the previous jobs.json]
"""
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request

import job_finder as jf

# ---- what to search (matches the CV: senior data engineer, Spark/Hadoop/Hive, SQL, SAS, AML & fraud pipelines) ----
REMOTE_WORDS = '(remote OR "work from home")'
DE = '"Data Engineer" OR "Big Data Engineer" OR "ETL Developer" OR "Data Platform Engineer" OR "Analytics Engineer"'
TOOLS = '("Spark" OR "Databricks" OR "Hadoop" OR "Airflow" OR "Snowflake") AND ("Data Engineer")'
AML = '("Anti-Money Laundering" OR "AML" OR "Fraud" OR "Transaction Monitoring" OR "Financial Crime") AND (data OR SAS OR analytics)'
AML_DE = '("AML" OR "Anti-Money Laundering" OR "Fraud" OR "Actimize" OR "SAS") AND ("Data Engineer" OR "ETL")'
QUERIES = [f"({q}) AND {REMOTE_WORDS}" for q in (DE, TOOLS, AML, AML_DE)]

# region code -> LinkedIn geoId. Every search is remote-only. Checked in this order, so a job
# found in several regions keeps the first one ("WW" ends up holding the rest of the world).
REGIONS = {
    "EG": "106155005",   # Egypt
    "GB": "101165590",   # United Kingdom
    "EU": "91000000",    # European Union
    "ME": "91000007",    # rest of Europe, Middle East & Africa
    "US": "103644278",   # United States
    "CA": "101174742",   # Canada
    "WW": "92000000",    # worldwide
}
LEVELS = "3,4"            # Associate, Mid-Senior
POSTED = "r2592000"       # last month
PAGES = int(os.environ.get("PAGES", "3"))   # 10 jobs per page
MAX_NEW_DETAILS = int(os.environ.get("MAX_NEW_DETAILS", "300"))  # the rest are fetched on later days
jf.MIN_GAP = float(os.environ.get("MIN_GAP", "1.5"))

# Role types, checked in this order on the title
ROLE_TYPES = [
    ("aml", re.compile(r"\baml\b|money laundering|fraud|financial crime|fincrime|transaction monitoring|\bkyc\b"
                       r"|compliance|actimize|quantexa|sanctions|\bsas\b", re.I)),
    ("lead", re.compile(r"\b(lead|principal|staff|architect|head|manager)\b", re.I)),
    ("bigdata", re.compile(r"big data|spark|hadoop|databricks|scala|hive|cloudera|kafka|streaming", re.I)),
    ("de", re.compile(r"data engineer|\betl\b|\belt\b|data platform|pipeline|data integration|data ops|dataops"
                      r"|ingeniero de datos|engenheir[oa].{0,6}dados|dateningenieur", re.I)),
    ("analytics", re.compile(r"analytics engineer|data warehouse|\bdwh\b|\bbi\b|business intelligence|data analyst"
                             r"|sql developer|snowflake|\bdbt\b|database", re.I)),
]

# Skills: id, weight, pattern (matched on title + description)
SKILLS = [
    ("de", 6, r"data engineer|\betl\b|\belt\b|data pipeline|data integration|ingestion|data platform"),
    ("bigdata", 4, r"spark|pyspark|hadoop|\bhive\b|hbase|cloudera|databricks|\bemr\b|big data"),
    ("stream", 3, r"airflow|kafka|streaming|\bnifi\b|flink|dagster"),
    ("sql", 3, r"\bsql\b|postgres|oracle|mysql|pl/sql|nosql|mongodb|cassandra|dynamodb"),
    ("cloud", 2, r"\baws\b|amazon web services|\bgcp\b|google cloud|bigquery|azure|data factory|\bglue\b"),
    ("dwh", 2, r"snowflake|redshift|data warehous|star schema|dimensional model|\bdbt\b|lakehouse"),
    ("python", 2, r"\bpython\b|shell script|\bbash\b"),
    ("sas", 3, r"\bsas\b"),
    ("aml", 4, r"\baml\b|anti[- ]money laundering|fraud|financial crime|transaction monitoring|actimize|regulatory reporting"
               r"|early warning"),
]
TECH = {"de", "bigdata", "sql", "sas", "python", "stream"}
EXTRA = [(1, r"senior|\bsr\b|lead")]
NOT_A_FIT = re.compile(r"intern\b|internship|trainee|junior|\bjr\b|fresh grad|graduate program|sales|account executive"
                       r"|recruit|teacher|tutor|customer service|call center", re.I)

# Is it really remote? Who can apply? (read from the title, location and description)
REMOTE_OK = re.compile(r"\bremote(ly)?\b(?! (sensing|monitoring|control|access|desktop))|work from home|\bwfh\b"
                       r"|teletrabajo|remoto|home[- ]based|fully distributed|work from anywhere", re.I)
FULLY_REMOTE = re.compile(r"fully remote|100% remote|remote[- ]first|remote only|completely remote|work from anywhere"
                          r"|\(remote\)|[-–|] ?remote\b|remote position|remote role|this is a remote", re.I)
HYBRID = re.compile(r"\bhybrid\b|days? (a|per) week (in|at) (the|our) office|on-?site \d", re.I)
OPEN = re.compile(r"(remote|work|hire|hiring|candidates?)[^.\n]{0,40}\b(anywhere|worldwide|globally|any country|any location)"
                  r"|\b(anywhere|worldwide)\b[^.\n]{0,20}remote|\bemea\b|\bmena\b|egypt|cairo|middle east|africa", re.I)
LOCAL = re.compile(r"must (?:be|live|reside)[^.\n]{0,25}\b(?:based|located|resid\w*|living)\b[^.\n]{0,30}"
                   r"|authori[sz]ed to work in[^.\n]{0,30}|right to work in[^.\n]{0,30}|eligib\w+ to work in[^.\n]{0,30}"
                   r"|\bwork permit\b|\b(?:us|u\.s\.) citizen|citizenship|security clearance|green card"
                   r"|this (?:role|position) is based in[^.\n]{0,30}|remote\s*[-–(]\s*(?:usa|us|uk|canada|united states)\b"
                   r"|(?:candidates|applicants) (?:must be )?(?:based|located|residing) in[^.\n]{0,30}"
                   r"|\bw-?2 only|no (?:visa )?sponsorship|unable to sponsor|not (?:be )?able to sponsor", re.I)
LANGS = r"german|french|dutch|portuguese|spanish|italian|polish|hungarian|czech|swedish|danish|norwegian|finnish|japanese|turkish|greek|romanian"
NEEDS_LANG = re.compile(rf"(?:fluent|fluency|native|business[- ]level|proficien\w*|excellent|good)[^.\n]{{0,30}}\b({LANGS})\b"
                        rf"|\b({LANGS})\b[^.\n]{{0,15}}(?:is (?:a )?(?:must|required)|required|mandatory|\(c1|\(b2|c1|b2)", re.I)

# Salary in the ad, turned into US$ per year
FX = {"$": 1, "USD": 1, "€": 1.08, "EUR": 1.08, "£": 1.27, "GBP": 1.27, "CAD": 0.73, "AUD": 0.66, "CHF": 1.12,
      "AED": 0.27, "SAR": 0.27, "PLN": 0.25}
NUM = r"\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?"
PAY = re.compile(rf"(?P<cur>[$€£]|\b(?:USD|EUR|GBP|CAD|AUD|CHF|AED|SAR|PLN)\b)\s?(?P<a>{NUM})\s?(?P<ak>[kK]\b)?"
                 rf"(?:\s?(?:USD|EUR|GBP|CAD)\b)?(?:\s?(?:-|–|—|to)\s?(?:[$€£]|USD|EUR|GBP|CAD)?\s?(?P<b>{NUM})\s?(?P<bk>[kK]\b)?)?(?P<tail>[^\n]{{0,40}})")
PERIODS = [("hr", 2080, r"hour|\bhr\b|hourly"), ("day", 230, r"\bday\b|daily|per diem"),
           ("mo", 12, r"month|monthly|\bmo\b"), ("yr", 1, r"year|annum|annual|\byr\b|\bp\.?a\b|salary|base")]


def num(s, k):
    v = float(re.sub(r"[,.](?=\d{3}\b)", "", s))
    return v * 1000 if k else v


def pay_of(text, region):
    """First believable salary in the text: {"text": "$120k–150k /yr", "usd": 150000} (usd is per year)."""
    for m in PAY.finditer(text or ""):
        cur = m.group("cur").upper()
        cur = "CAD" if cur == "$" and region == "CA" else cur
        a = num(m.group("a"), m.group("ak"))
        b = num(m.group("b"), m.group("bk") or m.group("ak")) if m.group("b") else a
        if b < a:
            a, b = b, a
        tail = m.group("tail")
        unit, mult = next(((u, x) for u, x, p in PERIODS if re.search(p, tail, re.I)), (None, None))
        if not unit:
            if b < 20000:      # "$2,000 bonus", "$50 per…" without a clear period: skip
                continue
            unit, mult = "yr", 1
        usd = b * mult * FX.get(cur, 1)
        if not 15000 <= usd <= 700000:
            continue
        sym = {"USD": "$", "EUR": "€", "GBP": "£"}.get(cur, cur if len(cur) == 1 else cur + " ")
        short = lambda v: f"{v / 1000:.0f}k" if v >= 10000 else f"{v:,.0f}"
        amount = short(a) if a == b else f"{short(a)}–{short(b)}"
        return {"text": f"{sym}{amount} /{unit}", "usd": round(usd)}
    return None


def who_can_apply(job, text):
    """open = anywhere / EMEA / Egypt, local = residents or work permit only, unknown = not stated."""
    if job["country"] == "EG":
        return "open"
    for m in LOCAL.finditer(text):
        if not OPEN.search(m.group(0)):
            return "local"
    return "open" if OPEN.search(text) else "unknown"


def role_type(title):
    for role, pattern in ROLE_TYPES:
        if pattern.search(title):
            return role
    return "other"


def rate(job, detail):
    """Score how well a job fits the CV, and list the skills it asks for."""
    title = job["title"]
    desc = (detail or {}).get("description", "")
    text = title + " " + desc
    score, skills = 0, []
    for skill, weight, pattern in SKILLS:
        if re.search(pattern, text, re.I):
            skills.append(skill)
            score += weight + (2 if re.search(pattern, title, re.I) else 0)
    score += sum(w for w, pattern in EXTRA if re.search(pattern, title, re.I))
    if NOT_A_FIT.search(title):
        score -= 8
    if role_type(title) == "other":
        score -= 5             # e.g. "Java Developer", "Software Engineer"
    if "aml" in skills and not TECH & set(skills):
        score -= 6             # AML investigator / compliance jobs with no data work
    flags = {}
    if detail:
        flags["who"] = who_can_apply(job, text + " " + job["location"])
        score += {"open": 3, "local": -4}.get(flags["who"], 0)
        if HYBRID.search(text) and not FULLY_REMOTE.search(text + " " + job["location"]):
            flags["hybrid"] = True
            score -= 3
        lang = NEEDS_LANG.search(desc)
        if lang:
            flags["lang"] = (lang.group(1) or lang.group(2)).capitalize()
        if desc and len(re.findall(r"\b(the|and|with|you|our|of|to)\b", desc, re.I)) < len(desc.split()) / 15:
            flags["lang"] = flags.get("lang") or "Not English"
        if flags.get("lang"):
            score -= 6         # he works in English and Arabic only
    pay = pay_of(job.get("salary", "") + "\n" + desc, job["country"])
    if pay:
        flags["pay"] = pay
        score += 3 if pay["usd"] >= 100000 else 2 if pay["usd"] >= 60000 else 0
    return score, skills or ["other"], flags


def previous_data(url):
    if not url:
        return {}
    try:
        req = urllib.request.Request(url + "?t=" + str(int(time.time())), headers={"User-Agent": jf.UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except Exception as e:  # first run, or the site is not live yet
        print("No previous jobs:", e)
        return {}


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "site"
    old = previous_data(sys.argv[2] if len(sys.argv) > 2 else "")
    old_ids = {j["id"] for j in old.get("jobs", [])}
    old_details = old.get("details", {})

    found, failed = {}, 0
    for code, geo in REGIONS.items():
        for keywords in QUERIES:
            for page in range(PAGES):
                q = {"keywords": keywords, "geoId": geo, "f_TPR": POSTED, "f_E": LEVELS, "sortBy": "DD", "start": page * 10}
                try:
                    jobs = jf.parse_search(jf.fetch(jf.SEARCH_URL + urllib.parse.urlencode(q)))
                except Exception as e:
                    print(f"  {code} search failed: {e}")
                    failed += 1
                    break
                for j in jobs:
                    if j["id"] not in found:
                        found[j["id"]] = {**j, "country": code, "ptype": role_type(j["title"]),
                                          "isNew": bool(old_ids) and j["id"] not in old_ids}
                if len(jobs) < 10:
                    break
        print(f"{code}: {sum(1 for j in found.values() if j['country'] == code)} jobs")

    if not found:
        sys.exit("LinkedIn returned no jobs, keeping yesterday's page.")

    # every job needs its description checked for "remote", so fetch the best title matches first
    details, fetched = {}, 0
    for j in sorted(found.values(), key=lambda j: -rate(j, None)[0]):
        d = old_details.get(j["id"])
        if (not d or d.get("error")) and fetched < MAX_NEW_DETAILS:
            try:
                d = jf.parse_detail(jf.fetch(jf.DETAIL_URL + j["id"]))
                fetched += 1
            except Exception as e:
                print(f"  details for {j['id']} failed: {e}")
                d = None
        if d:
            details[j["id"]] = d
        j["score"], j["areas"], flags = rate(j, d)
        j.update(flags)

    # keep a job only when the ad really says remote / work from home
    for j in list(found.values()):
        d = details.get(j["id"]) or {}
        if not REMOTE_OK.search(j["title"] + " " + j["location"] + " " + d.get("description", "")):
            del found[j["id"]]
            details.pop(j["id"], None)

    os.makedirs(out, exist_ok=True)
    for f in ("index.html", "icon.png"):
        shutil.copy(f, os.path.join(out, f))
    data = {"updated": int(time.time() * 1000), "time": POSTED, "failed": failed,
            "jobs": list(found.values()), "details": details}
    with open(os.path.join(out, "jobs.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    count = lambda key: {v: sum(1 for j in found.values() if j.get(key) == v) for v in {j.get(key) for j in found.values()}}
    print(f"Done: {len(found)} jobs {count('ptype')} {count('country')} who={count('who')}, "
          f"{sum(1 for j in found.values() if j.get('pay'))} with salary, "
          f"{len(details)} with full details ({fetched} new), {failed} failed searches.")


if __name__ == "__main__":
    main()
