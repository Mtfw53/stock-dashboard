"""
SEC EDGAR client shared by the Insider Radar and the Bull vs. Bear debate.

SEC rules: every request must send a User-Agent with your name and email
(SEC_USER_AGENT in .streamlit/secrets.toml), and stay under 10 requests/second.
Responses are cached on disk in data/sec_cache so nothing is fetched twice.
"""

import hashlib
import html
import io
import json
import os
import re
import threading
import time
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).parent
DATA = ROOT / "data"
CACHE = DATA / "sec_cache"
DAY = 86400

_session = requests.Session()
_lock = threading.Lock()
_last_request = [0.0]


class SECError(Exception):
    """A problem worth showing to the user as-is."""


def secret(name, default=""):
    """Env variable first, then .streamlit/secrets.toml (works outside Streamlit too)."""
    if os.environ.get(name):
        return os.environ[name].strip()
    try:
        with open(ROOT / ".streamlit" / "secrets.toml", "rb") as f:
            value = tomllib.load(f).get(name, "")
    except (OSError, tomllib.TOMLDecodeError):
        value = ""
    value = str(value).strip()
    return default if not value or "paste" in value.lower() else value


def fetch(url, max_age=DAY):
    """GET a SEC URL as bytes. max_age=None caches forever, 0 always refetches."""
    path = CACHE / hashlib.sha1(url.encode()).hexdigest()
    if path.exists() and (max_age is None or time.time() - path.stat().st_mtime < max_age):
        return path.read_bytes()
    user_agent = secret("SEC_USER_AGENT")
    if not user_agent:
        raise SECError("Add SEC_USER_AGENT = \"Your Name your@email.com\" to "
                       ".streamlit/secrets.toml. The SEC requires it.")
    with _lock:  # 0.12s spacing keeps every thread together under 10 requests/second
        wait = _last_request[0] + 0.12 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request[0] = time.monotonic()
    try:
        response = _session.get(url, headers={"User-Agent": user_agent}, timeout=60)
    except requests.RequestException as err:
        raise SECError(f"Could not reach the SEC: {err}") from err
    if response.status_code != 200:
        raise SECError(f"The SEC returned {response.status_code} for {url}")
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    return response.content


# --- Companies, 10-K text, XBRL financials -----------------------------------

def cik_for(ticker):
    """Ticker -> (CIK, company name)."""
    rows = json.loads(fetch("https://www.sec.gov/files/company_tickers.json", 7 * DAY))
    wanted = ticker.strip().upper().replace(".", "-")  # SEC writes BRK.B as BRK-B
    for row in rows.values():
        if row["ticker"] == wanted:
            return int(row["cik_str"]), row["title"]
    raise SECError(f"{ticker} is not in the SEC's ticker list.")


def latest_10k(cik):
    """{'date', 'accession', 'url'} of the newest 10-K."""
    recent = json.loads(fetch(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
    recent = recent["filings"]["recent"]
    for form, acc, doc, filed in zip(recent["form"], recent["accessionNumber"],
                                     recent["primaryDocument"], recent["filingDate"]):
        if form == "10-K":
            folder = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}"
            return {"date": filed, "accession": acc, "url": f"{folder}/{doc}"}
    raise SECError("No 10-K found. Foreign companies file a 20-F instead, which isn't supported.")


def html_to_text(raw):
    """Filing HTML -> plain text with paragraph breaks."""
    text = raw.decode("utf-8", "ignore")
    text = re.sub(r"(?is)<(script|style|ix:header)\b.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table)>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n\s*", "\n\n", text).strip()


LINE = r"(?im)^[ \t]*"  # headings count only at the start of a line
# Item numbers only: heading words get split by styling tags ("RIS K FACTORS").
RISK_START, RISK_END = r"item\s*1a\b", r"item\s*1b\b|item\s*1c\b|item\s*2\b"
MDA_START, MDA_END = r"item\s*7\b", r"item\s*7a\b|item\s*8\b"


def section(text, start, end):
    """
    The longest span from a heading match to the next section's heading.
    Headings only count at the start of a line, which rules out cross-references
    mid-sentence; the table of contents and running page headers still match,
    but their spans are short.
    """
    best = ""
    end_re = re.compile(f"{LINE}(?:{end})")
    for match in re.finditer(f"{LINE}(?:{start})", text):
        stop = end_re.search(text, match.end())
        if stop and stop.start() - match.start() > len(best):
            best = text[match.start():stop.start()]
    return best.strip()


CONCEPTS = {
    "Revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "SalesRevenueNet"],
    "Gross profit": ["GrossProfit"],
    "Operating income": ["OperatingIncomeLoss"],
    "Net income": ["NetIncomeLoss", "ProfitLoss"],
    "Operating cash flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "Capital expenditure": ["PaymentsToAcquirePropertyPlantAndEquipment",
                            "PaymentsToAcquireProductiveAssets"],
    "Cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "Long-term debt": ["LongTermDebtNoncurrent", "LongTermDebt",
                       "LongTermDebtAndCapitalLeaseObligations"],
    "Total assets": ["Assets"],
    "Stockholders' equity": ["StockholdersEquity"],
}


def financials(cik, years=3):
    """{label: {period_end: value_usd}} for the last few fiscal years, from XBRL."""
    facts = json.loads(fetch(
        f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"))
    gaap = facts.get("facts", {}).get("us-gaap", {})
    out = {}
    for label, names in CONCEPTS.items():
        best = {}
        for name in names:
            rows = [r for r in gaap.get(name, {}).get("units", {}).get("USD", [])
                    if r.get("form") == "10-K" and _is_annual(r)]
            # Later filings win, so restated numbers replace the originals.
            values = {r["end"]: r["val"] for r in sorted(rows, key=lambda r: r["filed"])}
            # Companies switch concepts over time: keep the one with the newest data.
            if values and max(values) > max(best, default=""):
                best = values
        if best:
            out[label] = dict(sorted(best.items())[-years:])
    # A concept the company stopped reporting would show years-old numbers as current.
    newest = max((max(v) for v in out.values()), default="")
    return {label: v for label, v in out.items()
            if (date.fromisoformat(newest) - date.fromisoformat(max(v))).days < 400}


def _is_annual(row):
    if "start" not in row:  # balance-sheet values are a single date
        return True
    days = (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days
    return 330 <= days <= 400


# --- Form 4 (insider trades) -------------------------------------------------

def normalize_name(name):
    """'Smith, John A.' and 'SMITH JOHN A' count as the same insider."""
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", str(name).upper()).split())


def parse_form4(xml_text, accession, filed_at):
    """Open-market purchases (code P) in one Form 4. Other codes are ignored:
    A = awards, M = option exercises, S = sales, and so on."""
    root = ET.fromstring(xml_text)
    if root.findtext("documentType") not in ("4", "4/A"):
        return []
    owner = root.find("reportingOwner")  # joint filers (fund + its GP): first one only
    if owner is None:
        return []
    rel = owner.find("reportingOwnerRelationship")
    title = (rel.findtext("officerTitle") or "").strip() if rel is not None else ""
    if not title and rel is not None:
        title = ", ".join(tag for tag, flag in (("Director", "isDirector"),
                                                ("10% owner", "isTenPercentOwner"))
                          if (rel.findtext(flag) or "").strip() in ("1", "true"))
    trades = []
    for t in root.findall(".//nonDerivativeTransaction"):
        if t.findtext(".//transactionCode") != "P":
            continue
        shares = float(t.findtext(".//transactionShares/value") or 0)
        price = float(t.findtext(".//transactionPricePerShare/value") or 0)
        if shares <= 0 or price <= 0:
            continue
        trades.append({
            "accession": accession,
            "cik": int(root.findtext(".//issuerCik") or 0),
            "ticker": (root.findtext(".//issuerTradingSymbol") or "").strip().upper(),
            "insider": normalize_name(owner.findtext(".//rptOwnerName")),
            "role": title,
            "code": "P",
            "shares": shares,
            "price": price,
            "value": shares * price,
            "trade_date": (t.findtext(".//transactionDate/value") or "")[:10],
            "filed_at": filed_at,
        })
    return trades


ATOM = {"a": "http://www.w3.org/2005/Atom"}
FEED = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=4"
        "&owner=include&count=100&output=atom")


def recent_form4_filings():
    """{accession: (folder_url, filed_date)} from EDGAR's live feed of Form 4s."""
    root = ET.fromstring(fetch(FEED, max_age=0))
    filings = {}
    for entry in root.findall("a:entry", ATOM):
        accession = entry.findtext("a:id", namespaces=ATOM).rsplit("=", 1)[-1]
        folder = entry.find("a:link", ATOM).get("href").rsplit("/", 1)[0]
        filed = re.search(r"Filed:\D*(\d{4}-\d{2}-\d{2})", entry.findtext("a:summary", "", ATOM))
        filings.setdefault(accession, (folder, filed.group(1) if filed else date.today().isoformat()))
    return filings


def form4_trades(folder, accession, filed_at):
    """Download and parse the XML document of one filing."""
    index = json.loads(fetch(f"{folder}/index.json", max_age=None))
    for item in index["directory"]["item"]:
        if item["name"].endswith(".xml"):
            return parse_form4(fetch(f"{folder}/{item['name']}", max_age=None),
                               accession, filed_at)
    return []


DATASETS_PAGE = ("https://www.sec.gov/data-research/sec-markets-data/"
                 "insider-transactions-data-sets")


def quarterly_dataset_urls():
    """Bulk Form 3/4/5 zip files, newest first. Their folder changes between
    quarters, so the links are read off the SEC's page rather than built."""
    page = fetch(DATASETS_PAGE).decode("utf-8", "ignore")
    links = dict.fromkeys(re.findall(r'href="([^"]*?(\d{4}q\d)_form345\.zip)"', page))
    return [("https://www.sec.gov" + href if href.startswith("/") else href)
            for href, _ in sorted(links, key=lambda pair: pair[1], reverse=True)]


def quarterly_purchases(url):
    """Every open-market purchase in one quarterly bulk file, as trade dicts."""
    with zipfile.ZipFile(io.BytesIO(fetch(url, max_age=None))) as z:
        def read(name, cols):
            return pd.read_csv(z.open(name), sep="\t", dtype=str, usecols=cols,
                               keep_default_na=False, quoting=3)
        subs = read("SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE",
                                       "ISSUERCIK", "ISSUERTRADINGSYMBOL"])
        owners = read("REPORTINGOWNER.tsv", ["ACCESSION_NUMBER", "RPTOWNERNAME",
                                             "RPTOWNER_RELATIONSHIP", "RPTOWNER_TITLE"])
        trades = read("NONDERIV_TRANS.tsv", ["ACCESSION_NUMBER", "TRANS_DATE", "TRANS_CODE",
                                             "TRANS_SHARES", "TRANS_PRICEPERSHARE"])
    trades = trades[trades["TRANS_CODE"] == "P"]
    subs = subs[subs["DOCUMENT_TYPE"].isin(["4", "4/A"])]
    owners = owners.drop_duplicates("ACCESSION_NUMBER")  # joint filers: first owner only
    df = trades.merge(subs, on="ACCESSION_NUMBER").merge(owners, on="ACCESSION_NUMBER")
    df["shares"] = pd.to_numeric(df["TRANS_SHARES"], errors="coerce")
    df["price"] = pd.to_numeric(df["TRANS_PRICEPERSHARE"], errors="coerce")
    df = df[(df["shares"] > 0) & (df["price"] > 0)]

    def iso(col):
        return pd.to_datetime(df[col], format="%d-%b-%Y", errors="coerce").dt.strftime("%Y-%m-%d")

    out = pd.DataFrame({
        "accession": df["ACCESSION_NUMBER"],
        "cik": pd.to_numeric(df["ISSUERCIK"], errors="coerce").fillna(0).astype(int),
        "ticker": df["ISSUERTRADINGSYMBOL"].str.strip().str.upper(),
        "insider": df["RPTOWNERNAME"].map(normalize_name),
        "role": df["RPTOWNER_TITLE"].where(df["RPTOWNER_TITLE"] != "", df["RPTOWNER_RELATIONSHIP"]),
        "code": "P",
        "shares": df["shares"],
        "price": df["price"],
        "value": df["shares"] * df["price"],
        "trade_date": iso("TRANS_DATE"),
        "filed_at": iso("FILING_DATE"),
    }).dropna(subset=["trade_date", "filed_at"])
    return out.to_dict("records")
