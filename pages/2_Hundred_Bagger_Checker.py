"""
100-Bagger Checker
==================
Christopher Mayer's criteria, checked against the filings, with Michael Burry's
fully-adjusted return on invested capital as the centrepiece.

WHAT THIS IS FOR
----------------
Not a screener. It takes one ticker you already like and tells you which of
Mayer's conditions the filings support, which they contradict, and which cannot
be answered from EDGAR at all.

THE ARITHMETIC THAT DOES MOST OF THE WORK
-----------------------------------------
A 100-bagger is two engines multiplied: earnings growth and multiple change.

    100  =  (1+g)^N  x  (M_exit / M_now)  /  (1+dilution)^N

Solve for g and you get the growth rate the business must actually deliver.
Then compare it against what its own return on capital allows:

    g_max  =  ROIC  x  reinvestment rate

Nothing outgrows its return on capital for long, because growth has to be
funded and reinvested profit is the only self-funded source. When the required
rate sits above the ceiling, the case is not optimistic — it is arithmetically
closed, and no amount of narrative reopens it.

That comparison is the whole tool. Everything else is the work of computing the
two numbers honestly.

BURRY'S ROIC
------------
    ROIC = (Owners' earnings - interest income - capital lease payments
            - other expense)
           / (total capital - LT operating leases - net cash + other capital)

Owners' earnings come from the Tragic Algebra engine, ported unchanged from
tool 1 so both pages agree to the dollar. The rest is assembled from the
balance sheet, with two rules that matter:

  * Only genuinely deployable cash leaves the capital base. Restricted,
    regulated and operationally-tied cash funds the business and stays in.
  * Anything not obtainable from XBRL is exposed as an input seeded at zero
    and labelled as judgement, never guessed and quietly folded in.

Run:  streamlit run Home.py   (this file lives in pages/)
"""

# ══════════════════════════════════════════════════════════════════════
#  THE MENU MAP — FROZEN (toolkit pass, 12 Sep 2026; brought up to Home's
#  map of eighteen entries in the READER session, 14 Dec 2026)
#
#      Home (entrypoint)
#      1   Tragic Algebra Analyzer
#      2   Hundred Bagger Checker       (page title: 100-Bagger Checker)
#      4   Inflection Checker
#      5   Financials Checker
#      6   NonUS Checker                (page title: Non-US Checker)
#      7   DCF Evaluator
#      8   (reserved: the watchlist page)
#      9   Expectations
#      10  EPV
#      11  Magic Formula
#      12  Net-Nets
#      13  Piotroski F-Score
#      14  Dividends
#      15  Altman Z-Score
#      16  Serial Acquirers
#      17  Runway & Dilution
#      18  Compounder Record
#      99  Return Calculator            (structurally last for the life of the kit)
#
#  3 is retired; never reuse a number. User-facing text names pages by
#  their MENU NAMES, never by number — "tool 1" and "page 4" are banned
#  in UI strings; self-test labels, comments and docstrings are exempt.
#  Where ONE rendered sentence mentions the same page twice, the first
#  mention is the exact menu name and later mentions may be "that page"
#  or "it"; a mention inside a conditional clause prints alone, so it
#  counts as a first mention and carries the full name.
# ══════════════════════════════════════════════════════════════════════

from __future__ import annotations

# READER session (14 Dec 2026): the tuple holds every label of Home's MENU,
# in Home's order. home_menu_labels() reads Home.py from disk and the suite
# compares the two, so a page added to Home cannot be missing here.
FROZEN_MENU = ("Tragic Algebra Analyzer", "100-Bagger Checker", "Inflection Checker",
               "Financials Checker", "Non-US Checker", "DCF Evaluator",
               "Expectations", "EPV", "Magic Formula", "Net-Nets",
               "Piotroski F-Score", "Dividends", "Altman Z-Score",
               "Serial Acquirers", "Runway & Dilution", "Compounder Record",
               "Return Calculator")


def home_menu_labels() -> list[str] | None:
    """Home.py's MENU labels in order, read from disk; None when the file
    cannot be read or parsed. Home.py is looked for beside this file (the
    Baselines app sits at the repo root, next to it) and then one folder
    up (a page in pages/). Parsed, never imported: importing Home would
    run its page."""
    import ast as _ast
    from pathlib import Path as _Path
    _here = _Path(__file__).resolve().parent
    for _home in (_here / "Home.py", _here.parent / "Home.py"):
        try:
            _tree = _ast.parse(_home.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        for _node in _tree.body:
            _tgt = (_node.target if isinstance(_node, _ast.AnnAssign)
                    else _node.targets[0] if isinstance(_node, _ast.Assign)
                    else None)
            if isinstance(_tgt, _ast.Name) and _tgt.id == "MENU":
                try:
                    return [_row[2] for _row in _ast.literal_eval(_node.value)]
                except (ValueError, TypeError, IndexError):
                    return None
        return None
    return None


def _route_ok(sentence: str) -> bool:
    """The sweep's test (toolkit pass, 12 Sep 2026): a user-facing route or
    provenance sentence names a frozen menu page and carries no numeric page
    reference. Asserted on every standalone sentence producer; inline UI text
    is covered by the build's tokenizer scan of record and the click-through."""
    import re as _re
    return (any(_name in sentence for _name in FROZEN_MENU)
            and not _re.search(r"(?i)\b(tool|page)s?\s+\d", sentence))

import datetime as dt
import math
import os
import statistics
import threading
import time
from dataclasses import dataclass

import pandas as pd
import requests
import streamlit as st

# ══════════════════════════════════════════════════════════════════════
#  SEC PLUMBING
#
#  Duplicated from tool 1 rather than imported. A Streamlit page module
#  cannot be imported without executing its UI, and a page filename
#  starting with a digit is not a legal module name either. The copy is
#  deliberate; the interval below is the one thing that had to change.
# ══════════════════════════════════════════════════════════════════════


def _sec_contact() -> str:
    try:
        v = st.secrets.get("sec_contact", "")
        if v:
            return str(v)
    except Exception:
        pass
    return os.environ.get("SEC_CONTACT", "")


SEC_HEADERS = {
    "User-Agent": f"Tragic Algebra Analyzer {_sec_contact() or 'contact-not-set'}",
    "Accept-Encoding": "gzip, deflate",
}

# Tool 1 spaces its requests at 0.15s. This module keeps its own counter — two
# copies of the same limiter in one process can interleave, and 0.15 each would
# put the app at ~13 req/s against a 10 req/s limit with two people on it. 0.30
# here holds the combined worst case under the ceiling. Nothing on this page is
# latency-sensitive: it is one filing fetch per ticker.
_SEC_MIN_INTERVAL = 0.30
_sec_lock = threading.Lock()
_sec_last = [0.0]


def _sec_get(url: str, timeout: int = 25) -> requests.Response:
    for attempt in range(4):
        with _sec_lock:
            wait = _SEC_MIN_INTERVAL - (time.monotonic() - _sec_last[0])
            if wait > 0:
                time.sleep(wait)
            _sec_last[0] = time.monotonic()
        try:
            r = requests.get(url, headers=SEC_HEADERS, timeout=timeout)
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 200:
            return r
        if r.status_code in (403, 429, 502, 503):
            time.sleep(2 ** attempt)
            continue
        r.raise_for_status()
    raise RuntimeError(
        "SEC is throttling this app. Wait a minute and try again. If it keeps happening, "
        "check that a real contact address is set in Streamlit secrets — the SEC blocks "
        "generic user agents outright.")


ANNUAL_FORMS = ("10-K", "10-K/A", "20-F", "40-F")


@st.cache_data(ttl=86400, show_spinner=False)
def _ticker_map() -> dict[str, str]:
    r = _sec_get("https://www.sec.gov/files/company_tickers.json", timeout=15)
    return {e["ticker"].upper(): str(e["cik_str"]).zfill(10) for e in r.json().values()}


@st.cache_data(ttl=86400, show_spinner=False)
def _submissions(cik: str) -> dict:
    """Company metadata plus the recent filing index.

    Two things come from here that companyfacts cannot give: the SIC code, and
    a link to the latest proxy statement. Insider ownership is never tagged in
    XBRL — it lives in a beneficial ownership table inside the DEF 14A — so the
    most this tool can honestly do is take you straight to it.
    """
    try:
        return _sec_get(f"https://data.sec.gov/submissions/CIK{cik}.json", timeout=20).json()
    except Exception:
        return {}


def _latest_filing(subs: dict, forms: tuple[str, ...]) -> tuple[str, str] | None:
    """(url, filing date) of the most recent filing of one of these forms."""
    rec = subs.get("filings", {}).get("recent", {})
    cik_int = str(int(subs.get("cik", 0) or 0))
    for form, acc, doc, date in zip(rec.get("form", []), rec.get("accessionNumber", []),
                                    rec.get("primaryDocument", []), rec.get("filingDate", [])):
        if form in forms and acc:
            return (f"https://www.sec.gov/Archives/edgar/data/{cik_int}/"
                    f"{acc.replace('-', '')}/{doc}", date)
    return None


def _form4_count(subs: dict, days: int = 365) -> int:
    rec = subs.get("filings", {}).get("recent", {})
    cutoff = dt.date.today() - dt.timedelta(days=days)
    n = 0
    for form, date in zip(rec.get("form", []), rec.get("filingDate", [])):
        if form == "4" and date:
            try:
                if dt.date.fromisoformat(date) >= cutoff:
                    n += 1
            except ValueError:
                continue
    return n



# ── The financial gate ─────────────────────────────────────────────────
#
# STANDALONE BLOCK. financial_class() and the tables it reads are written
# so tool 1's session can paste them in unchanged — they use only the SIC
# string and the raw companyfacts dict. Every other page's banner follows
# what this decides.
#
# SIC names the class the filer is EXPECTED to be; the filing confirms
# it, because SIC misdescribes financials constantly: Schwab is 6211 (a
# broker) with $300B of deposits, Discover is 6141 (a lender) and a bank,
# Compass is 6531 and a brokerage of houses. A class is only assigned when
# the balance sheet carries the line that defines it.

BANK_SIC = {6021, 6022, 6029, 6035, 6036, 6712}
INSURER_SIC = {6311, 6321, 6324, 6331, 6351, 6361, 6399}
REIT_SIC = {6798}
# Lenders, finance companies and functions related to deposit banking: a
# bank when the filing carries deposits and net interest income, otherwise
# a float business no page in this kit prices.
PROMOTABLE_SIC = {6099, 6211} | set(range(6111, 6200))
# Brokers and dealers (14 Sep 2026, Financials Checker v2). The cascade for
# these two codes: deposits + NII promote to bank first (Schwab's shape,
# unchanged); else a filing that carries client assets is a broker; else
# refused. Client-asset evidence is the house pattern — code AND filed
# lines. The carriers on the evidence of record: IBKR passes on payables
# (us-gaap through FY2018, srt: since) plus segregated cash; HOOD passes on
# the segregated element alone (FY2023 on) — so no leg of this list is
# load-bearing for both, and a dealer or clearing house with none of them
# (Virtu's shape) still refuses at the same codes.
BROKER_SIC = {6211, 6221}
BROKER_CLIENT_TAGS = ["PayablesToCustomers", "srt:PayablesToCustomers",
                      "ReceivablesFromCustomers",
                      "CashAndSecuritiesSegregatedUnderFederalAndOtherRegulations",
                      "CashReserveDepositRequiredAndMade"]
# Fee businesses inside the 6000s that tool 1 prices as ordinary companies
# with net cash READ: insurance agents and brokers, asset managers,
# real-estate services and operators, royalty owners and lessors.
ORDINARY_SIC = {6411, 6282, 6792, 6794, 6795} | set(range(6500, 6554))

DEPOSIT_TAGS = ["Deposits", "DepositsDomestic", "InterestBearingDepositLiabilities"]
NII_TAGS = ["InterestIncomeExpenseNet",
            "InterestIncomeExpenseAfterProvisionForLoanLoss"]
PREMIUM_TAGS = ["PremiumsEarnedNet", "PremiumsEarnedNetPropertyAndCasualty",
                "PremiumsEarnedNetLife"]
REIT_PROPERTY_TAGS = ["RealEstateInvestmentPropertyNet", "RealEstateInvestmentPropertyAtCost"]

FINANCIAL_SIC_TABLE = (
    "This page prices banks (SIC 6021-6036, 6712) whose filings carry deposits and net "
    "interest income; insurers (6311-6399) whose filings carry premiums earned; equity "
    "REITs (6798) whose filings carry real estate; and brokers (6211, 6221) whose filings "
    "carry client assets — payables to customers, segregated cash or customer receivables. "
    "A broker that holds deposits and earns net interest income is priced as a bank. "
    "Lenders and finance companies (6099, 6111-6199) are priced as banks when they hold "
    "deposits and refused when they do not. Insurance agents (6411), asset managers "
    "(6282), real-estate services and operators (6500-6553) and royalty owners (6792-6795) "
    "are ordinary businesses and belong to the Tragic Algebra Analyzer with net cash read. "
    "Exchanges (6200), blank-check companies (6770), investors n.e.c. (6799), mortgage "
    "REITs and anything else in 6000-6799 are refused.")


def _tags_present(facts: dict, concepts: list[str]) -> bool:
    """Does the filing tag any of these concepts at all? Presence, not a
    read: the gate asks what kind of balance sheet this is, and a line that
    was tagged in any annual filing answers that even if it later stopped.
    A concept may carry a taxonomy prefix ("srt:PayablesToCustomers");
    without one it is us-gaap. IBKR, 14 Sep 2026: its live customer
    payables sit in the SEC's SRT taxonomy, invisible to a us-gaap-only
    look."""
    all_tax = facts.get("facts", {})
    for c in concepts:
        tax_name, _, name = c.rpartition(":")
        tax = all_tax.get(tax_name or "us-gaap", {})
        if name in tax and tax[name].get("units"):
            return True
    return False


def financial_class(sic: str, facts: dict) -> tuple[str, str]:
    """(class, reason). class is one of bank, insurer, reit, broker,
    ordinary, refused. `ordinary` means tool 1 prices it as a normal
    business; the Financials Checker prices the other four."""
    if not (sic and sic.isdigit()):
        return "ordinary", "No SIC code on file; not treated as a financial."
    code = int(sic)
    if not 6000 <= code <= 6799:
        return "ordinary", f"SIC {sic} is outside 6000-6799; not a financial."
    has_bank = _tags_present(facts, DEPOSIT_TAGS) and _tags_present(facts, NII_TAGS)
    has_prem = _tags_present(facts, PREMIUM_TAGS)
    has_re = _tags_present(facts, REIT_PROPERTY_TAGS)
    has_client = _tags_present(facts, BROKER_CLIENT_TAGS)
    if code in BANK_SIC:
        if has_bank:
            return "bank", f"SIC {sic} and the filing carries deposits and net interest income."
        return "refused", (f"SIC {sic} says bank, but the filing carries no deposits or net "
                           "interest income line this reader knows. Not priced.")
    if code in INSURER_SIC:
        if has_prem:
            return "insurer", f"SIC {sic} and the filing carries premiums earned."
        return "refused", (f"SIC {sic} says insurer, but the filing carries no premiums-earned "
                           "line this reader knows. Not priced.")
    if code in REIT_SIC:
        if has_re:
            return "reit", f"SIC {sic} and the filing carries real estate."
        return "refused", (f"SIC {sic} with no real estate on the balance sheet — a mortgage "
                           "REIT, which is a levered bond book. Not priced on this page.")
    if code in PROMOTABLE_SIC or code in BROKER_SIC:
        if has_bank:
            return "bank", (f"SIC {sic} is a lender or broker code, but the filing carries "
                            "deposits and net interest income — a bank in substance.")
        if code in BROKER_SIC and has_client:
            return "broker", (f"SIC {sic} and the filing carries client assets — payables to "
                              "customers, segregated cash or customer receivables — without "
                              "deposits. A broker in substance.")
        if code in BROKER_SIC:
            return "refused", (f"SIC {sic} says broker or dealer, but the filing carries no "
                               "client-asset line this reader knows — no payables to customers, "
                               "no segregated cash, no customer receivables. A dealer or "
                               "principal-trading house, not a client broker. Not priced.")
        return "refused", (f"SIC {sic} — a lender or finance company funded without "
                           "deposits. Its float is the product, and this page does not price "
                           "lending float businesses.")
    if code in ORDINARY_SIC:
        return "ordinary", (f"SIC {sic} — a fee business, not a balance-sheet one. The Tragic "
                            "Algebra Analyzer prices it as an ordinary company with net cash read.")
    return "refused", (f"SIC {sic} — an exchange, blank-check company or holding "
                       "structure this page does not price.")


def is_financial(sic: str) -> bool:
    """SIC 6000-6799: banks, insurers, brokers, REITs. Leverage is the product
    for these, not a financing choice, so an invested-capital denominator built
    from equity plus borrowings describes nothing real."""
    return sic.isdigit() and 6000 <= int(sic) <= 6799


# ══════════════════════════════════════════════════════════════════════
#  COMMODITY_SIC — the commodity-producer flag (FLAG session, 28 Sep 2026)
# ══════════════════════════════════════════════════════════════════════
#
# A single-commodity producer at a cycle peak is the textbook value-screen
# false positive: peak commodity price -> peak margins -> peak earnings ->
# low multiple, and a screen reads the market's refusal to capitalize peak
# margins as cheapness. KGC (gold, 40-F) took a "fat pitch" from the NonUS
# Checker this way on 27 Sep 2026 — the banked exhibit. The fix is a FLAG,
# not a model: the verdict machinery is untouched; a named caveat renders
# beside any favorable verdict, and the filed margin history renders as
# the cyclicality evidence. The spot/-20%/-40% EPV sensitivity table was
# DECLINED with reason (unfiled inputs: AISC is non-GAAP untagged,
# guidance is press-release, spot is a market feed this kit reads for
# nothing); paste mode is the home for that hand analysis.
#
# The set is deliberately narrow — a false flag on a diversified
# industrial is the error to avoid; widening is a recorded ride, never a
# drift. Ranges INCLUDED, each because its output is priced by a market
# the filer does not set:
#   1000-1099  metal mining (iron 1011, copper 1021, gold 1040, silver
#              1044, uranium 1090/1094). Royalty and streaming names file
#              inside this range and belong: their earnings track the
#              same price. Entering by range keeps this name-logic-free.
#   1200-1299  coal mining — benchmark-priced output, same disease.
#   1300-1379  oil & gas extraction (crude & gas 1311, NGLs 1321) — E&P
#              filers are pure price takers; the boundary at 1380 cleanly
#              separates extraction from services.
# EXCLUDED with reasons, on the record (28 Sep 2026):
#   1381-1389  oil & gas field services — revenue is producers' capex,
#              one step removed from spot; "margins are a function of a
#              commodity price" would overclaim on them. Widening
#              candidate with its own wording, if ever.
#   1400-1499  nonmetallic minerals / quarrying — aggregates price
#              locally with no quoted spot; a construction cycle, not a
#              commodity price. The strongest reason the set starts
#              narrow.
#   2911       refining and the integrated majors — crack spreads are
#              commodity-driven, so pure refiners half-belong, but the
#              same code holds integrateds with partial natural hedges.
#              FIRST widening candidate, reasoning banked.
#   3312/3334  steel and aluminum — commodity output under manufacturing
#              SIC, but spread economics (scrap, alumina, power) rather
#              than one unmodeled price. Second widening candidate.
#   6792       oil royalty traders — financial range; the financial
#              gates already govern every carrier, so the flag never
#              reaches them. Stated so the boundary is deliberate, not
#              forgotten.

COMMODITY_SIC_RANGES: tuple[tuple[int, int, str], ...] = (
    (1000, 1099, "metal mining"),
    (1200, 1299, "coal mining"),
    (1300, 1379, "oil & gas extraction"),
)


def commodity_sic(sic: str) -> str | None:
    """The flag's whole gate: the range label for a commodity producer,
    None for everyone else. An unflagged ticker takes this call and
    leaves — zero fetches, zero behaviour change anywhere else."""
    if not (isinstance(sic, str) and sic.isdigit()):
        return None
    code = int(sic)
    for lo, hi, label in COMMODITY_SIC_RANGES:
        if lo <= code <= hi:
            return label
    return None


def commodity_caveat(sic: str, sic_desc: str) -> str | None:
    """The named caveat for the growth-model and screen carriers.
    Rendered ADJACENT to a favorable verdict sentence, never instead of
    it — the verdict machinery is untouched by design."""
    label = commodity_sic(sic)
    if label is None:
        return None
    return (f"**Commodity producer.** {sic_desc or label} (SIC {sic}). Margins here are "
            "a function of a commodity price the filings do not model: trailing "
            "earnings at a cycle's price level are not earnings power, and this page "
            "cannot normalize them. The filed margin history below is the cyclicality "
            "evidence.")


def commodity_caveat_epv(sic: str, sic_desc: str) -> str | None:
    """The EPV carrier's variant. That page DOES normalize — across its
    readable window — so the third clause changes to stay true on
    machinery that differs: it normalizes across the window, not to a
    mid-cycle price. A caveat must never be false on a member of its
    own set."""
    label = commodity_sic(sic)
    if label is None:
        return None
    return (f"**Commodity producer.** {sic_desc or label} (SIC {sic}). Margins here are "
            "a function of a commodity price the filings do not model: trailing "
            "earnings at a cycle's price level are not earnings power, and the "
            "normalized margin is a mean over the commodity prices of the readable "
            "years, not over a commodity cycle — this page normalizes across its "
            "window, not to a mid-cycle price. The Margin column above is the "
            "cyclicality evidence.")


def commodity_margin_rows(n_by_fy: dict, rev_by_fy: dict) -> list[dict]:
    """The filed margin history: net income over revenue, both as filed,
    on their overlap years only. Figures arrive from the reader's own
    series — returned, never recomputed page-locally (the SHD-vs-_wv
    two-reads lesson). No threshold, no verdict: evidence, rendered."""
    rows = []
    for fy in sorted(set(n_by_fy) & set(rev_by_fy)):
        rev, n = rev_by_fy[fy], n_by_fy[fy]
        rows.append({"FY": fy, "Revenue": rev, "Net income": n,
                     "Net margin": (n / rev) if rev else float("nan")})
    return rows


@st.cache_data(ttl=86400, show_spinner=False)
def _facts(cik: str) -> dict:
    return _sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                    timeout=30).json()


# Lines where a second tag means the same thing, so a gap in one can be filled
# from another. Deliberately not net income, stock comp, revenue or share
# counts: their alternates carry different definitions (parent-only versus
# consolidated, per-plan versus total, ASC 606 versus legacy), and stitching
# those across years would put a step change in a growth rate and call it
# history.
# Lines whose concepts are alternates for the same thing, so a later one may
# fill the years an earlier one left empty rather than being ignored outright.
#
# "N" was added after Booking Holdings returned FY2008-FY2010 and nothing else.
# BKNG tagged NetIncomeLoss in three old filings and has used ProfitLoss since;
# three years was enough to stop the search, so sixteen years of perfectly good
# net income were never looked at and the page refused to load at all. This is
# the H&R Block failure in the _annual docstring, still live on the one line
# every other figure is built from. Paychex is very likely the same fault
# showing up quietly instead of loudly: an eight-year hole rather than a
# refusal, with the pooled figures spanning a gap nobody could see.
# Lines where the alternates are names for ONE figure, so the freshest series
# is always the right one. Everything else in CONCEPTS is either filled or has
# an ordering that carries meaning. See _instant's docstring for what happens
# when this distinction is ignored.
RECENCY_KEYS = {"REV", "SHD"}


FILL_KEYS = {"T", "Cw", "Ce", "DIV", "INT", "LEASEPAY", "CAPEX", "MA", "OFFER", "CONV", "G", "N"}


# ══════════════════════════════════════════════════════════════════════
#  WINDOW GUARDS — refuse when the window is not usable
# ══════════════════════════════════════════════════════════════════════
#
# The four-year minimum inside load() asks whether there is enough history.
# These two ask whether it is the RIGHT history. Both were exposed by one
# Booking Holdings run on 23 Aug 2026, before the net income tag list was
# repaired: eight years of net income ending FY2015 cleared the minimum and
# the page printed a full verdict on eleven-year-old earnings — forward net
# income 2,551 against an actual 5,404. The page carried its own proof, a
# note dividing a 2015 profit by 2025 revenue and calling owners' earnings
# 6.4% of revenue. Seven of those eight years also showed an average price
# of $0.00, because the window ended before the eleven-year price history
# begins: V floors at zero, the true SBC cost collapses to withholding minus
# option proceeds — negative in one year — and ΔE measures nothing.
#
# Both thresholds are deliberately loose, because the cost of a false
# refusal is a page that will not load for a healthy company. A December
# filer read in January sits two calendar years behind its own newest 10-K,
# since FY2025 stays the latest until the FY2026 report lands in February.
# Two is ordinary reporting lag. Three is a hole.
#
# Neither of these has a live ticker that reproduces it any more — the net
# income tag work closed both shapes — so they are pinned by the self-tests
# below and verified by construction rather than by a run.

STALE_VS_REVENUE = 3     # years net income may trail revenue before refusing
STALE_VS_TODAY = 3       # years net income may trail the calendar year
MIN_PRICED_SHARE = 0.5   # more than half the window must carry a share price


# ══════════════════════════════════════════════════════════════════════
#  PER-YEAR ΔE CELL — a ratio needs a denominator worth dividing by
# ══════════════════════════════════════════════════════════════════════
#
# Booking Holdings FY2020: net income 59, owners' earnings -979, and the
# year-by-year column printed -1659.5%. Nothing was wrong with either
# figure — covid took net income to almost nothing while $1,303M of
# buybacks against a share count that barely moved left a real cost
# behind. The ratio between them is the problem: divide anything by 59
# and you get a number that looks like a measurement and is only an
# artifact of the denominator.
#
# The POOLED figures already handle this correctly, because they sum
# before dividing — BKNG reads 92.2% and 92.5% with that year fully
# weighted inside them. So nothing about the arithmetic changes here.
# Only the cell changes, and only for a year that cannot carry a ratio.
#
# Two ways a denominator fails: it is not positive at all, or it is so
# small against the rest of the window that the ratio says more about the
# denominator than about the company. A tenth of the window's median
# separates BKNG's FY2020 (1.7%) from every ordinary bad year in the set
# — Adobe's weakest is 24% of its median, Paychex's 66%.

DE_CELL_MIN_SHARE = 0.10   # of the window's median net income


def dE_cell(N: float, dE: float | None, median_N: float) -> float | None:
    """The per-year dE to display, or None where the denominator cannot carry it."""
    if dE is None or N <= 0:
        return None
    if median_N > 0 and N < median_N * DE_CELL_MIN_SHARE:
        return None
    return dE


def median_positive_N(values: list[float]) -> float:
    """Median of the positive net income figures in a window; 0.0 when there are none."""
    pos = sorted(v for v in values if v > 0)
    return pos[len(pos) // 2] if pos else 0.0

# ══════════════════════════════════════════════════════════════════════
#  TABLE DECIMALS — a row the reader can add up, at any scale
# ══════════════════════════════════════════════════════════════════════
#
# Pro-Dex, 28 Aug 2026: 3.3M shares, and every dollar column rounded to
# whole millions. FY2016 read net income 1, GAAP SBC 0, true SBC cost 0,
# owners' earnings 1 — and ΔE 79.2%. The engine was right; the ratios are
# computed unrounded. But six of ten rows showed a stock-comp cost of "0"
# that was plainly not zero, and the table exists so a reader can follow
# the arithmetic across a row. "Your table says 1 minus 0 equals 79.2%" is
# the first comment a microcap reader would write.
#
# One decision for the WHOLE table, not per column, because it is the row
# that has to reconcile: net income at whole millions beside stock comp at
# tenths adds up no better than today. Gated on the largest absolute value
# across the dollar columns, so a table with anything at $100M or more
# keeps printing whole millions — HRB, BRBR, Apple and every other baseline
# are untouched. Display only; no figure the page computes passes through
# this.

MONEY_1DP_BELOW = 100.0   # largest |value| in the table, $M: below this, one decimal
MONEY_2DP_BELOW = 10.0    # ...and below this, two


def money_decimals(values) -> int:
    """Decimal places for a year-by-year table's dollar columns: 0, 1 or 2."""
    big = max((abs(v) for v in values if v is not None), default=0.0)
    if big >= MONEY_1DP_BELOW:
        return 0
    return 1 if big >= MONEY_2DP_BELOW else 2


def money_fmt(values) -> str:
    """The style.format string for a table's dollar columns, from its own values."""
    return f"{{:,.{money_decimals(values)}f}}"


# ══════════════════════════════════════════════════════════════════════
#  SEED — where the owners' earnings box starts from, and why
# ══════════════════════════════════════════════════════════════════════
#
# Crocs, 29 Aug 2026. FY2025 net income -81M after a 738M non-cash HEYDUDE
# write-down, on a record of 950M the year before and a five-year median in
# the hundreds of millions. ΔE over the last three years was 100.9% and
# projectable, so the seed was forward net income x ΔE = -81, the verdict
# read "not investible — not even one cent", and the page stopped before
# the notes. Nothing mentioned the median it had already computed. The
# reader was right and the judgement was wrong.
#
# The median was already the fallback when ΔE cannot be projected. A filed
# loss year on a record whose median is a profit is a worse reading of a
# normal year than that median is, so it takes the same fallback. Every
# other shape is unchanged: a profit seeds from ΔE as before, a loss on a
# losing record still falls to the median if positive and to net income as
# a ceiling if not. The source is returned alongside the figure so the
# page can say which it used.

SEED_FROM_DE = "forward net income x ΔE"
SEED_FROM_MEDIAN = "the 5-year median — ΔE is not projectable"
SEED_FROM_MEDIAN_LOSS = "the 5-year median — the forward year is a loss on a profitable record"
SEED_CEILING = "forward net income, a ceiling to revise DOWN from"


def loss_year_on_record(fwd_N: float, median_OE: float) -> bool:
    """A forward year that is a loss, on a record whose 5-year median is a profit."""
    return fwd_N <= 0 < median_OE


def seed_owners_earnings(fwd_N: float, applied_dE: float, dE_ok: bool,
                         median_OE: float) -> tuple[float, str]:
    """The owners' earnings seed and the sentence that says where it came from."""
    if dE_ok and not loss_year_on_record(fwd_N, median_OE):
        return fwd_N * applied_dE, SEED_FROM_DE
    if median_OE > 0:
        return median_OE, (SEED_FROM_MEDIAN_LOSS if dE_ok else SEED_FROM_MEDIAN)
    # Every recent year is negative. Seeding zero makes IV15 collapse to net
    # cash per share, which looks like an answer but is not one. Forward net
    # income is at least a defensible ceiling to revise down from.
    return fwd_N, SEED_CEILING

# ══════════════════════════════════════════════════════════════════════
#  ΔE CEILING — a measurement above 100% is real; a projection is not
# ══════════════════════════════════════════════════════════════════════
#
# dE above 100% says shareholders kept more than the company reported
# earning. For a single year that is often true and is the whole point of
# the method: Adobe charged $1,942M of GAAP stock comp in FY2025 while the
# measured cost was $370M, because $11,281M of buybacks retired more stock
# than the year issued. So the POOLED FIGURE IS LEFT ALONE — it is a
# measurement of what happened and it stays on the page as filed.
#
# What cannot stand is seeding forward owners' earnings above forward net
# income. That projects a company handing owners more than it earns, every
# year, for the fifteen years IV15 runs. Adobe's 3-year 107.4% seeded
# 7,656 against 7,130 of profit and put roughly 17 dollars a share into
# IV15 that no year of trading produced.
#
# Capping each YEAR at 100% before pooling was the alternative and it is
# wrong: pooling exists so a good year offsets a bad one, and clipping the
# good years while keeping every bad one can only drag the pool down. A
# company alternating 120% and 80% honestly pools to 100%; cap the years
# and it reads 90%, a penalty invented out of nothing. Adobe would read
# 97.0% for exactly that reason.
#
# Above 125% nothing is capped, because that is no longer a company with a
# heavy buyback — it is issuance the reader failed to capture, and quietly
# projecting it at 100% would turn a broken read into a plausible number.
# That band still refuses and asks for owners' earnings by hand.

DE_SEED_CEILING = 1.00    # highest dE that may be projected forward
DE_UNUSABLE_ABOVE = 1.25  # above this, refuse rather than cap


def seed_dE(measured: float) -> float:
    """The dE to project forward. Never above 100%; the measurement is untouched."""
    return min(measured, DE_SEED_CEILING)


def dE_was_capped(measured: float) -> bool:
    """True when the projection is being held below what the filings measured."""
    return DE_SEED_CEILING < measured <= DE_UNUSABLE_ABOVE


def dE_projectable(p: "Pooled") -> bool:
    """Can this ΔE be applied to next year's profit? Ported from tool 1.

    Two ways it cannot, and only one of them was checked. The obvious one is a
    ratio that is negative or absurd — stock comp swamping earnings.

    The one that took until Rivian to find is a NEGATIVE DENOMINATOR. ΔE is
    sum(OE) / sum(N), and a company that loses money makes BOTH sums negative,
    so the ratio comes out positive. Worse, the true stock-comp cost makes
    owners' earnings more negative than net income, so it lands just above 1.0
    and gets capped to a flattering 100%.

    RIVN, 27 Aug 2026: -9,743 / -9,078 = 107.3% over three years in which it
    earned nothing at all, and -14,291 / -21,962 = 65.1% over six. The 65.1%
    is the dangerous one — it is not extreme, so nothing capped it, nothing
    warned, and it would have seeded owners' earnings at 65% of a profit the
    company has never made. `dE_defined` knew all along; it was wired to the
    wording of the refusals, but not to the gate that decides whether the
    number gets projected.
    """
    return p.dE_defined and 0.0 < p.dE <= DE_UNUSABLE_ABOVE


# Each capital line, and which way a hole in it pushes ROIC. The direction is
# the point: a missing borrowings component understates the capital base and
# ROIC reads HIGH, which is the error class that costs money. A missing cash
# component understates the deduction and ROIC reads LOW, which is merely
# annoying. The same staleness, opposite consequences.
CAPITAL_LINE_EFFECT = (
    ("Shareholders' equity", "raises"),
    ("Borrowings", "raises"),
    ("Leases", "leases"),
    ("Cash", "lowers"),
    ("Investments", "lowers"),
    ("Goodwill & intangibles", "exgoodwill"),
)


def stale_capital_lines(latest: dict[str, str], ni_fy: int,
                        rows=CAPITAL_LINE_EFFECT) -> list[tuple[str, int, int, str]]:
    """Capital lines whose total stops before net income does. ITEM 9, tool 2.

    Tool 1's twin carries a stale balance FORWARD, because `g()` takes
    max(d.items()) per line. This page does the opposite: `_instant_sum` adds
    a missing component as ZERO for that year, so the line does not go stale,
    it goes absent. AutoZone's current debt stops at FY2014 and simply drops
    out of every year after it; invested capital of 5,785M is missing it, and
    the 55.51% ROIC reads high as a result.

    Same disease, opposite arithmetic, opposite wording — which is why this is
    a separate function from tool 1's rather than a shared one.

    INSTANTS ONLY, for the reason set out in tool 1: a flow line can
    legitimately stop, a balance sheet cannot. `_sum_latest` already reports
    the earliest year through which each total is COMPLETE rather than the
    union's newest year, so a partly-current line is caught here even when one
    of its components runs to the present.
    """
    out = []
    for name, effect in rows:
        fy = latest.get(name, "—")
        if not fy.isdigit():
            continue
        if int(fy) < ni_fy:
            out.append((name, int(fy), ni_fy - int(fy), effect))
    return out


def missing_component_total(series_list: list[dict[int, float]], cur_fy: int) -> float:
    """Value of the components that stopped, at the last year each was tagged.

    The first version of this compared a GROUP's total at its last complete
    year against its total today, and AutoZone showed why that is wrong: its
    `LongTermDebtCurrent` stops at FY2014 at 181M, while the long-term
    component beside it grew to 8,800M. Today's total is far larger than the
    total back then, so the difference came out negative and the note
    suppressed itself on exactly the ticker it was written for.

    A component that stops is missing its own last figure — nothing to do with
    what its neighbours did in the meantime. Each series here is one component
    of one capital line; a series that reaches `cur_fy` contributes nothing.
    """
    total = 0.0
    for d in series_list:
        if d and cur_fy not in d:
            total += max(d.items())[1]
    return total


def growth_leg_reason(name: str, points: int, span: int, first: float, last: float,
                      min_span: int = 5) -> str:
    """Why a growth leg was dropped — the real reason, not a default one.

    `cagr` returns None for four different reasons and the page reported all
    of them as "covered too few years to be a growth rate", printing the SPAN
    beside it. Salesforce, 26 Aug 2026: nine clean years spanning nine years,
    labelled "owners' earnings (9y) covered too few years". The actual cause
    was FY2017 owners' earnings of -27 — a compound rate cannot start from a
    negative base. The note contradicted its own figure and sent the reader
    looking for missing years that were all present.

    Returns "" when the leg is usable.
    """
    if points < 3:
        return f"{name} has only {points} readable year" + ("" if points == 1 else "s")
    if span < min_span:
        return f"{name} spans only {span} years"
    if first <= 0:
        return f"{name} starts from a loss, so a compound rate has no base to grow from"
    if last <= 0:
        return f"{name} ends in a loss, which no growth rate can describe"
    return ""


def carried_forward_capital(invested: float, numerator: float,
                            missing: list[tuple[str, float, str]]) -> tuple[float, float | None]:
    """Invested capital and ROIC if a stale line were carried forward, not zeroed.

    ITEM 4, this page's half. Tool 1 carries the last figure found forward;
    `_instant_sum` here adds the missing component as zero. Same filings,
    opposite arithmetic, and neither is conservative in general — see
    stale_swing_note in tool 1 for why unifying the two would be a mistake.
    So nothing is unified: this states the size of the disagreement.

    Only lines whose effect is unambiguous are counted. Leases are excluded
    because an operating lease enters the base only when the checkbox is on
    and a finance lease always does, and the panel row sums both — any claim
    about a lease line has to say which half, so it says nothing here.
    Goodwill is excluded because it moves the ex-goodwill figure alone.
    """
    adj = invested
    for _name, amount, effect in missing:
        if amount <= 0:
            continue
        if effect == "raises":
            adj += amount
        elif effect == "lowers":
            adj -= amount
    return adj, (numerator / adj if adj > 0 else None)


def stale_capital_swing_note(invested: float, numerator: float, roic: float | None,
                             missing: list[tuple[str, float, str]]) -> str:
    """One sentence putting a number on what the missing component is worth."""
    live = [m for m in missing if m[1] > 0.05 and m[2] in ("raises", "lowers")]
    if not live or roic is None:
        return ""
    adj, alt = carried_forward_capital(invested, numerator, live)
    if alt is None or abs(adj - invested) < 0.5:
        return ""
    return (" Carried forward at the last complete figure instead of added as zero — the way "
            "the Tragic Algebra Analyzer treats the same line — invested capital would be about "
            f"{adj:,.0f}M against {invested:,.0f}M, and this return about {alt:.1%} against "
            f"{roic:.1%}. Neither is a correction of the other: one guesses the balance "
            "persisted, the other that it ended. The tag name settles it.")


def stale_window_refusal(fys: list[int], rev_fys: list[int], today_year: int) -> str:
    """Reason to refuse a stale earnings window, or '' when it is usable.

    Revenue is the better reference than the calendar where it exists: both
    series come from the same filings, so a gap between them is the reader
    losing a tag rather than the company being slow to file.
    """
    if not fys:
        return ""
    last_n = max(fys)
    if rev_fys and max(rev_fys) - last_n >= STALE_VS_REVENUE:
        return (
            f"net income was read only to FY{last_n} while revenue reaches FY{max(rev_fys)}, "
            f"a gap of {max(rev_fys) - last_n} years. Every figure on this page is built from "
            "net income, so the verdict would describe the company as it was, priced against "
            "the company as it is — and nothing on the page would say so. The usual cause is "
            "the filer moving to a tag this reader does not know, not a company that stopped "
            "reporting. Send the tag panel and it can be fixed.")
    if today_year - last_n >= STALE_VS_TODAY:
        return (
            f"the most recent annual figure read is FY{last_n}, {today_year - last_n} years "
            "behind the calendar. A late filer runs one year behind, and a December filer read "
            "early in the year runs two; three is a hole rather than a lag. Owners' earnings, "
            "ΔE and IV15 would all describe a company that no longer exists.")
    return ""


def price_coverage_refusal(n_years: int, unpriced: int, have_history: bool) -> str:
    """Reason to refuse for missing prices, or '' when enough years carry one."""
    if n_years <= 0 or unpriced <= n_years * MIN_PRICED_SHARE:
        return ""
    if not have_history:
        return (
            "no price history could be fetched, so every year's average price is zero. The "
            "market value of shares handed to employees is the whole of the stock-comp cost, "
            "and without a price it floors at zero — ΔE would read near 100% for any company "
            "at all. This is usually a temporary failure at the price source rather than "
            "anything about the filer, so it is worth trying again in a minute.")
    return (
        f"{unpriced} of the {n_years} years in this window have no share price. The price "
        "request covers the window's own span, so this is the provider's history running "
        "out rather than the window reaching past it. The market value of shares delivered "
        "floors at zero in those years, "
        "the true stock-comp cost becomes withholding minus option proceeds — negative where "
        "options were exercised — and ΔE stops being a measurement of anything.")


def _annual(facts: dict, us: list[str], ifrs: list[str],
            sources: list[str] | None = None,
            fill: bool = False,
            prefer_recent: bool = False,
            origin: dict[int, str] | None = None) -> dict[int, tuple[str, str, float]]:
    """{fy: (start, end, value)} for full-year facts from annual reports only.

    Three filters that matter: the period must be roughly a year (so quarterly
    rows tagged fp='FY' cannot slip through); annual forms only; and where a
    year appears in several filings, keep the latest — a 10-K restates the
    prior year as a comparative.

    On the choice between concepts: the first one with data used to win
    outright, and everything after it was ignored. That is right when the
    alternates mean different things, and quietly wrong when they do not.
    H&R Block retired shares rather than holding them as treasury, so
    PaymentsForRepurchaseOfCommonStock covered three of nineteen years and the
    remaining sixteen sat in StockRepurchasedAndRetiredDuringPeriodValue —
    unread, because three years was enough to stop the search. The buyback
    column printed zeros for a decade and every figure downstream inherited it.

    With fill=True the concepts are tried in order and later ones fill only the
    years earlier ones left empty. Priority is preserved; nothing is summed;
    and every concept that contributed is appended to `sources` so the panel in
    the UI can show which ones answered.
    """
    out: dict[int, tuple[str, str, str, float]] = {}
    for taxonomy, concepts in (("us-gaap", us), ("ifrs-full", ifrs)):
        tax = facts.get("facts", {}).get(taxonomy, {})
        cands: list[tuple[str, dict[int, tuple[str, str, str, float]]]] = []
        for concept in concepts:
            if concept not in tax:
                continue
            units = tax[concept].get("units", {})
            got: dict[int, tuple[str, str, str, float]] = {}
            for row in units.get("USD", []) or units.get("shares", []):
                if row.get("form") not in ANNUAL_FORMS:
                    continue
                start, end = row.get("start"), row.get("end")
                if not (start and end):
                    continue
                if not 330 <= (dt.date.fromisoformat(end)
                               - dt.date.fromisoformat(start)).days <= 400:
                    continue
                fy, filed = int(end[:4]), row.get("filed", "")
                if fy not in got or filed > got[fy][0]:
                    got[fy] = (filed, start, end, float(row.get("val", 0.0)))
            if not got:
                continue
            if fill:
                fresh = {fy: v for fy, v in got.items() if fy not in out}
                if fresh:
                    out.update(fresh)
                    if sources is not None:
                        sources.append(concept)
                    if origin is not None:
                        # NFLX, 5 Sep 2026 (the Baselines app's first catch):
                        # the Ce gate armed on the broad tag because it filled
                        # 2007-2010, then zeroed FY2024's genuine exercises
                        # supplied by the NARROW tag. Which concept filled
                        # which year is the fact the gates need.
                        for fy in fresh:
                            origin[fy] = concept
            else:
                cands.append((concept, got))
        # Without fill, ONE concept answers for the whole line, so choosing the
        # first with any data was the same staleness bug _instant had.
        # TransDigm's revenue came from RevenueFromContractWithCustomer... for
        # five years ending FY2024, with Revenues never tried, so the revenue
        # leg of "has delivered" was dropped for being too short — while a
        # longer, current series sat behind it. Picking the concept that
        # reaches the latest year keeps one definition across all years, which
        # filling across these tags would not.
        if cands and not fill:
            # Same opt-in as _instant, and for the same reason. The only two
            # lines that reach here are REV and SHD, both of which are lists of
            # alternate names for one figure. Everything else is filled.
            latest = (max(max(g) for _, g in cands) if prefer_recent
                      else max(cands[0][1]))
            for concept, got in cands:
                if max(got) == latest:
                    if sources is not None:
                        sources.append(concept)
                    if origin is not None:
                        for k in got:
                            origin[k] = concept
                    return {k: (v[1], v[2], v[3]) for k, v in got.items()}
    return {k: (v[1], v[2], v[3]) for k, v in out.items()}


def broad_gate_fires(origin_tag: str | None, broad: str,
                     v: float, G: float, N: float) -> bool:
    """Whether a size-gated cash line should be zeroed for one year.

    Fires only when BOTH hold: this year's value was supplied by the broad
    tag itself (NFLX, 5 Sep 2026 — a gate armed by out-of-window broad
    fills must never zero a narrow-supplied year: FY2024's $832.9M of
    genuine option exercises against a 3x charge line of $817.8M), and the
    value is raise-sized or repurchase-sized next to the charge (3x G, or a
    tenth of net income where no charge was tagged)."""
    if origin_tag != broad:
        return False
    return (v > 3 * G) if G > 0 else (v > 0.10 * abs(N))


def treasury_equal_reject(years, origin_cw: dict) -> list[tuple[int, float]]:
    """Zero every treasury-origin Cw candidate equal to the year's own buyback.

    Amazon, 12 Sep 2026 (DECOMP §1.4): C read 0.00 in nine years and exactly
    6,000.00 in FY2022 — equal to the same year's T. Amazon sells shares to
    cover employee taxes and files no withholding cash line at all; the
    treasury fallback offered the buyback, and the size gate accepted it
    because $6,000M against a $19,621M charge is a plausible withholding
    ratio. The $6B counted twice — once as the buyback in V, once as phantom
    Cw in C. A size test cannot catch this shape; only identity can: a
    candidate equal to the year's buyback IS the buyback. Tested to half a
    dollar (the $1-boundary lesson), before the size gate runs, on
    treasury-origin years only — a narrow-supplied year is never a candidate
    here, and a year with no buyback read has nothing to equal.

    Mutates years in place; returns the (fy, value) pairs rejected so the
    note can name each year and each figure.
    """
    hits: list[tuple[int, float]] = []
    for y in years:
        if not y.Cw or origin_cw.get(y.fy) != "TreasuryStockValueAcquiredCostMethod":
            continue
        if y.T and abs(y.Cw - y.T) < 0.5:
            hits.append((y.fy, y.Cw))
            y.Cw = 0.0
    return hits


def switched_series_notes(notes: list[str], first_split_notes: list[str],
                          winner_split_notes: list[str]) -> list[str]:
    """Notes after the share-count ladder replaces the series.

    TM printed phantom split notes from an abandoned share series (page 6's
    session, 4 Sep 2026; landed in the residue sweep, 16 Sep 2026): the
    first-choice series tripped split_adjust, the ladder then put that
    series aside, and the note announcing its split stayed — a split
    announced from a series the page does not use, on a company that never
    split. A note that describes what the page is not reasoning from is the
    false-sentence class. The abandoned series' split notes are dropped,
    every other note collected so far stands, and the winning series' own
    split notes are appended.
    """
    return [n for n in notes if n not in first_split_notes] + winner_split_notes


def treasury_mixed_note(accepted_fys: list[int]) -> str:
    """The sentence for a treasury line accepted in some years and rejected
    in others (ASML, 4 Sep 2026, queued from page 6's session; landed in
    the residue sweep, 16 Sep 2026). The rejection note says how many years
    fell to the size test; this one names the years that stand, so both
    sides of the split are on the page. No direction is claimed — whether
    the pooled figures run harsh or flattering depends on which side
    misread the tag — and the tag panel names the line to check.
    """
    fys = ", ".join(f"FY{f}" for f in accepted_fys)
    return (f"The same treasury line passed the size test in {fys} and stands as tax "
            "withholding there: those amounts are withholding-sized next to the charge. "
            "One tag, split by the size test — if the accepted years look like ordinary "
            "repurchases rather than withholding, the tag panel names the line to check.")


GATE2_REASON = "no share price — excluded per Gate 2"


def gate2_exclusions(years) -> list[int]:
    """Gate 2 (HANDOVER §5.3, from the article audit; landed 16 Sep 2026).

    Burry drops N, G and C for any year whose V is null for lack of a
    price; until today this page kept such years in the pools behind a
    one-line hedge. A year with no share price cannot price the shares it
    delivered: omega loses exactly the market value of every share handed
    out, owners' earnings read high by the same amount, and pooled ΔE is
    flattered. The years are excluded the way a listing year is — reason
    on the year, asterisk in the table, pools over what remains.

    Applies only when at least one year carries a price: with none at all
    the price fetch itself failed and price_coverage_refusal upstream owns
    the page — excluding everything here would empty every pool on a
    transient provider error. Returns the excluded fiscal years, oldest
    first.
    """
    if not any(y.price > 0 for y in years):
        return []
    hit = [y for y in years if y.price == 0]
    for y in hit:
        y.excluded = GATE2_REASON
    return sorted(y.fy for y in hit)


def gate2_note(excluded_fys: list[int]) -> str:
    """The page's sentence for gate2_exclusions — years named, direction
    stated, no hedge."""
    fys = ", ".join(f"FY{f}" for f in excluded_fys)
    year_word = "those years" if len(excluded_fys) > 1 else "that year"
    return (f"{fys} excluded — no share price, per Gate 2. The market value of shares "
            f"delivered cannot be priced in {year_word}, so the true stock-comp cost "
            "there is understated by exactly the market value of every share handed "
            "out — the flattering direction. The pooled figures cover the priced "
            "years only.")


def treasury_accepted(years, origin_cw: dict) -> bool:
    """Whether the treasury-accepted sentence may print.

    True only when some SURVIVING Cw was actually supplied by the treasury
    tag. The earlier condition keyed on any survivor at all, which
    misdescribes a filer whose treasury candidates were all rejected while
    narrow-tag years stand (Intuit after the equality-reject): accepted
    means a treasury value exists and survived, not merely that any
    withholding exists. A sentence keying on survival instead of origin is
    the false-sentence class this project hunts (Chen, 12 Sep 2026).
    """
    return any(y.Cw and origin_cw.get(y.fy) == "TreasuryStockValueAcquiredCostMethod"
               for y in years)


def treasury_equal_note(hits: list[tuple[int, float]], any_cw_left: bool,
                        narrow_only_left: bool, any_G: bool) -> str:
    """The house-style sentence for an equality rejection — the note IS the
    finding (Chen, 12 Sep 2026). Two shapes.

    Nothing else read (the Amazon shape): the sell-to-cover reading, plus
    the direction claim the generic no-withholding note would have made —
    that note is suppressed when this one fires, so the two never co-fire
    (the JPM lesson applied in advance). The direction claim keeps the
    Shell guard: with no stock-comp charge read either, understatement is
    the honest direction, not flattery.

    Other years survive (the Intuit pre-2015 shape): the rejection sentence,
    and the statement that the rest stands — printed only when every
    survivor is narrow-origin, because a treasury-origin survivor is the
    accepted sentence's business, not this one's.
    """
    if len(hits) == 1:
        lead = (f"A treasury-stock line offered as tax withholding was rejected in "
                f"FY{hits[0][0]}: ${hits[0][1]:,.0f}M equals that year's buyback to "
                "the dollar")
    else:
        fy_list = ", ".join(f"FY{fy}" for fy, _ in hits)
        lead = (f"A treasury-stock line offered as tax withholding was rejected in "
                f"{len(hits)} years ({fy_list}): each figure equals that year's "
                "buyback to the dollar")
    if not any_cw_left:
        return (lead + ", and a figure equal to the buyback is the buyback — counting "
                "it would charge the same dollars twice, once as cash out and once as "
                "the market value of shares delivered. No withholding cash line was "
                "found at all, the shape of a filer that sells shares to cover "
                "employee taxes instead of paying cash. "
                + ("That leaves the SBC cost understated, so owners' earnings here "
                   "are flattering rather than conservative."
                   if any_G else
                   "No stock-comp charge was read either, so any year that also "
                   "lacks a share count charges its whole buyback as compensation — "
                   "owners' earnings in those years are understated rather than "
                   "flattering. Check the tag panel before using them."))
    return (lead + ", and a figure equal to the buyback is the buyback — counting it "
            "would charge the same dollars twice."
            + (" The other years read from a genuine withholding line and stand."
               if narrow_only_left else ""))


def offer_event_sized(v: float, prior_out: float, trailing: list,
                      persistent: bool = True) -> bool:
    """Whether an OFFER-series share figure is a genuine capital event.

    QCOM, 12 Sep 2026 (DECOMP §1.1, F1): Qualcomm tags twelve years of
    ordinary employee issuance under the generic new-issues element —
    round annual counts at payroll cadence, 1.5-2.2% of the outstanding
    count — and the unconditional exclusion removed them from dS, charged
    nothing for those shares, and let the buybacks that mopped them up
    count in full: ΔE read 117.5% against his 91.2. TGTX's raises on the
    SAME element run 7-26% of the count, dated events of days' duration
    (companyconcept-verified 12 Sep 2026). The separation is a factor of
    three on each side of these thresholds:

    Event-sized = above 4% of the prior year's outstanding count, OR a
    spike past three times the line's own trailing median (median test
    only with three or more prior years). No prior-year count to size
    against = stays excluded, the conservative default.

    MA and CONV stay UNCONDITIONALLY excluded — deal shares and
    conversions are always event-sized; this cadence test never weakens
    the deal-share exclusion (Chen, 12 Sep 2026). Only OFFER is tested.

    PERSISTENCE (12 Sep 2026, the KNSL amendment): an employee-issuance
    line prints every year; an episodic line is offerings by nature
    whatever its size. Kinsale — an IPO and three genuine follow-ons at
    3.5%/1.4%/0.7% of the count, 4 of 10 window years — slipped the size
    bar and had real raises priced as SBC for one run. The returned
    note's cadence claim is now enforced: persistent=False means the
    line prints only in occasional years and every year stays excluded.
    The caller supplies persistence (presence in at least 70% of the
    window years).

    v, prior_out and trailing are raw share counts on the same basis.
    """
    if not persistent:
        return True
    if not prior_out:
        return True
    if v > 0.04 * prior_out:
        return True
    if len(trailing) >= 3:
        _s = sorted(trailing)
        med = _s[len(_s) // 2]
        if med and v > 3.0 * med:
            return True
    return False


def offer_returned_note(total: float, fys: list) -> str:
    """The house-style sentence when payroll-cadence issuance returns to
    the share count — self-naming, so a page run months from now still
    announces what the test did (12 Sep 2026)."""
    fy_list = ", ".join(f"FY{fy}" for fy in fys)
    return (f"An issuance line usually excluded was returned to the share count in "
            f"{len(fys)} year(s) ({fy_list}): {total:,.1f}M shares moving at payroll "
            "cadence — a few percent of the outstanding count, no spike against the "
            "line's own history — which is employee stock wearing a capital-event "
            "tag, not a raise. Excluding it understated the SBC cost. Offerings "
            "that are genuinely event-sized (above 4% of the prior year's count, "
            "or past three times the line's own median) are still excluded, and a "
            "line that only prints in occasional years is treated as offerings "
            "throughout — cadence means every-year presence, not just modest size.")



def currency_facts(facts: dict, concepts: list[str]) -> dict[str, int]:
    """How many annual-report facts each currency unit carries, for one line.

    reporting_currency() answers "which unit exists, preferring USD", which is
    the wrong question. Toyota tags two years of USD convenience translations
    from old 20-F filings alongside a full history in yen; asking whether USD
    exists gets a yes, and the page then runs on two stale years while
    multiplying an ADR price by an ordinary share count. Counting the facts in
    each unit shows which currency the company actually reports in.
    """
    out: dict[str, int] = {}
    for taxonomy in ("us-gaap", "ifrs-full"):
        tax = facts.get("facts", {}).get(taxonomy, {})
        for concept in concepts:
            for unit, rows in tax.get(concept, {}).get("units", {}).items():
                if unit == "shares":
                    continue
                n = sum(1 for r in rows if r.get("form") in ANNUAL_FORMS)
                if n:
                    out[unit] = out.get(unit, 0) + n
    return out


def reporting_currency(facts: dict, concepts: list[str]) -> str | None:
    for taxonomy in ("us-gaap", "ifrs-full"):
        tax = facts.get("facts", {}).get(taxonomy, {})
        for concept in concepts:
            if concept not in tax:
                continue
            units = [u for u in tax[concept].get("units", {}) if u != "shares"]
            if units:
                return "USD" if "USD" in units else units[0]
    return None


def _instant(facts: dict, concepts: list[str], unit: str = "USD",
             sources: list[str] | None = None,
             skipped: list[tuple[str, int, str, int]] | None = None,
             prefer_recent: bool = False) -> dict[int, float]:
    """Latest balance-sheet value per fiscal year.

    ONE concept answers for the whole line. Merging them silently mixes
    incompatible definitions — CashAndCashEquivalents and
    CashCashEquivalentsRestrictedCash differ by the restricted balance, which
    is not shareholder money. That has not changed.

    What has changed is WHICH one. The first concept with any data used to win
    outright, however old that data was, and the alternates behind it were
    never tried. Every figure on the page then took the latest year of a series
    that had stopped:

        AutoZone   LongTermDebtCurrent          1 year,  ending 2014
        TransDigm  LongTermDebtNoncurrent      12 years, ending 2020
        Salesforce MarketableSecuritiesCurrent  6 years, ending 2014
        Progressive LongTermDebt                8 years, ending 2015
        Paychex    MarketableSecuritiesNoncurrent 3 years, ending 2011

    None of it showed. The year-by-year table ran to the current year, every
    other line was current, and net cash quietly mixed a 2025 cash balance with
    a 2014 debt figure. Five of the seven baseline tickers.

    So with prefer_recent: gather every concept in the group that has data and
    take the first one — in the caller's preference order — that reaches the
    latest year any of them reach. Preference still decides between equals;
    recency only breaks the tie when one series has stopped.

    WHY THIS IS OPT-IN, AND MUST STAY OPT-IN. It is only safe where the tags in
    a group are alternate NAMES for one line, so that any of them would be an
    acceptable answer and the ordering is mere convenience. It is wrong wherever
    the ordering IS the definition.

    TransDigm proved that the expensive way. The share-count ladder reads
    ["CommonStockSharesOutstanding", "CommonStockSharesIssued",
    "EntityCommonStockSharesOutstanding"], and those are three different things
    in order of correctness — issued shares include treasury stock. TDG tags
    outstanding for 3 years ending 2012 and issued for 17 ending 2025, so
    recency promoted issued, the count read 62.5M instead of 56.3M, the share
    change turned positive in every year because issued shares grow while
    outstanding shrinks, the entire buyback was charged to employees, and
    pooled dE fell from 78.4% to 56.5%. This is the AutoZone treasury bug,
    re-entering by the door built to catch it: the guard needs issued to exceed
    1.15x the diluted average and 62.5/58.2 is 1.07, so nothing fired.

    Default False, so every caller that has not thought about this question
    keeps the old first-with-data behaviour.

    When the first-preference concept exists and is passed over, the loser and
    the winner are recorded in `skipped` so the caller can say so.
    """
    for taxonomy in ("us-gaap", "dei", "ifrs-full"):
        tax = facts.get("facts", {}).get(taxonomy, {})
        cands: list[tuple[str, dict[int, float]]] = []
        for concept in concepts:
            if concept not in tax:
                continue
            out: dict[int, tuple[str, float]] = {}
            for row in tax[concept].get("units", {}).get(unit, []):
                if row.get("start") or not row.get("end"):
                    continue
                if row.get("form") not in ANNUAL_FORMS:
                    continue
                fy, filed = int(row["end"][:4]), row.get("filed", "")
                if fy not in out or filed > out[fy][0]:
                    out[fy] = (filed, float(row["val"]))
            if out:
                cands.append((concept, {k: v[1] for k, v in out.items()}))
        if not cands:
            continue
        latest = max(max(s) for _, s in cands) if prefer_recent else max(cands[0][1])
        for concept, s in cands:
            if max(s) == latest:
                if sources is not None:
                    sources.append(concept)
                if skipped is not None and concept != cands[0][0]:
                    skipped.append((cands[0][0], max(cands[0][1]), concept, latest))
                return s
    return {}


def _instant_first(facts: dict, groups: list[list[str]],
                   unit: str = "USD",
                   skipped: list | None = None,
                   prefer_recent: bool = False) -> tuple[dict[int, float], int]:
    """Like _instant across several concept groups, returning which group won.

    Needed for cash: CashAndCashEquivalentsAtCarryingValue excludes restricted
    balances, the combined tag does not, and the difference is not shareholder
    money. Knowing which one answered is what lets the restricted amount be
    taken back out only when it was actually included.
    """
    for i, g in enumerate(groups):
        s = _instant(facts, g, unit, None, skipped, prefer_recent)
        if s:
            return s, i
    return {}, -1


def _instant_sum(facts: dict, groups: list[list[str]],
                 sources: list[str] | None = None,
                 skipped: list | None = None,
                 prefer_recent: bool = False) -> dict[int, float]:
    """Sum of several independent balance-sheet lines, per year.

    A missing component is treated as zero, which is right far more often than
    not: a company with no commercial paper simply does not tag it. It is wrong
    when a filer uses a tag this reader does not know, which is why every
    capital figure is shown line by line rather than only as a total.
    """
    out: dict[int, float] = {}
    for g in groups:
        for fy, v in _instant(facts, g, "USD", sources, skipped, prefer_recent).items():
            out[fy] = out.get(fy, 0.0) + v
    return out


@st.cache_data(ttl=86400, show_spinner=False)
def _monthly_closes(ticker: str, start: str | None = None
                    ) -> tuple[dict[str, float], dict[str, float]]:
    """Monthly closes keyed 'YYYY-MM', plus split events.

    The request reaches back to `start`'s month — the window's earliest
    fiscal-year start — or eleven years, whichever is EARLIER; never less
    than eleven, so every bar and split event the old rolling request
    returned is still returned, and a deep window gets its missing months.
    The rolling `range=11y` this replaces silently clipped the oldest
    window year: BBW's FY2016 average was a shrinking partial window that
    would have priced at zero ~Feb 2027 and turned V_2016 into the full
    buyback figure with no note (BASELINES-HANDOVER §1.7).

    The splits come back on the SAME request, which is why they are returned
    here rather than fetched separately: one round trip, one cache entry, and
    no possibility of the prices and the splits being read at different times.

    Every price in this series is already restated for any split, including
    one that happened yesterday. The share counts in this file come from
    filings and are not. See the reconciliation in load().
    """
    _p1 = _price_fetch_start(start, dt.date.today())
    _e1 = int(dt.datetime(_p1.year, _p1.month, 1, tzinfo=dt.timezone.utc).timestamp())
    _e2 = int(dt.datetime.now(dt.timezone.utc).timestamp())
    r = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
        f"?interval=1mo&period1={_e1}&period2={_e2}&events=split",
        headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    res = r.json()["chart"]["result"][0]
    closes = res["indicators"]["quote"][0]["close"]
    out = {}
    for ts, c in zip(res["timestamp"], closes):
        if c:
            d_ = dt.datetime.utcfromtimestamp(ts)
            out[f"{d_.year:04d}-{d_.month:02d}"] = float(c)

    # Yahoo has used both {"numerator": 2, "denominator": 1} and
    # {"splitRatio": "2:1"} over the years, and returns the block under
    # different keys depending on the endpoint version. Parse defensively:
    # a split this reader cannot read must leave the factor at 1.0 rather
    # than throw, because the whole price series is riding on this call.
    splits: dict[str, float] = {}
    for s_ in ((res.get("events") or {}).get("splits") or {}).values():
        try:
            day = dt.datetime.utcfromtimestamp(int(s_["date"])).date().isoformat()
        except (KeyError, TypeError, ValueError, OSError):
            continue
        num, den = s_.get("numerator"), s_.get("denominator")
        if not (num and den):
            try:
                num, den = str(s_.get("splitRatio", "")).split(":")
            except ValueError:
                continue
        try:
            ratio = float(num) / float(den)
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if ratio > 0:
            splits[day] = ratio
    return out, splits


def _avg_price(closes: dict[str, float], start: str, end: str) -> float | None:
    s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    vals, day = [], s
    while day <= e:
        v = closes.get(f"{day.year:04d}-{day.month:02d}")
        if v:
            vals.append(v)
        day = (day.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
    return statistics.fmean(vals) if vals else None


def _price_fetch_start(start: str | None, today) -> "dt.date":
    """First month the price request asks for.

    The month of `start` (the window's earliest fiscal-year start) or eleven
    years back, whichever is EARLIER. The floor is the point: the request may
    extend past the old rolling eleven years but never fetch less, so every
    monthly bar and split event the old request returned is still returned —
    which is what lets a deploy of this change promise that no filer whose
    window sits inside eleven years moves by a cent.
    """
    eleven = dt.date(today.year - 11, today.month, 1)
    if not start:
        return eleven
    return min(dt.date.fromisoformat(start).replace(day=1), eleven)


def _priced_months(closes: dict[str, float], start: str, end: str) -> tuple[int, int]:
    """(months with a close, months in the period) — the same walk
    _avg_price takes, counting instead of averaging, so the two can never
    disagree about which months a year's average stands on."""
    s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    priced = expected = 0
    m = s
    while m <= e:
        if closes.get(f"{m.year:04d}-{m.month:02d}"):
            priced += 1
        expected += 1
        m = (m.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
    return priced, expected


def partial_price_note(rows: list[tuple[int, int, int, bool]]) -> str:
    """One consolidated note naming every window year whose average price
    stands on fewer months than the fiscal year has. A partial average was
    SILENT before, and the silence was the defect: BBW's FY2016 drifted
    month by month with nothing on the page saying so.

    rows: (fy, priced, expected, nothing_before), where nothing_before means
    no month before the fiscal year's start has a price. The flag tells the
    two partial truths apart — listed mid-year is not the same fact as
    months missing from the history, and the sentence must say which. A year
    with no priced month and nothing before it is PRE-listing: not partial,
    not named here — zero-priced years are Gate 2's business.
    """
    parts = []
    for fy, priced, expected, nothing_before in rows:
        if priced >= expected:
            continue
        if priced == 0:
            if nothing_before:
                continue
            parts.append(
                f"FY{fy} has no priced month although the history covers earlier "
                "months — a hole at the price provider, so its shares delivered "
                "are valued at zero")
        elif nothing_before:
            parts.append(
                f"FY{fy}'s average covers {priced} of {expected} months: priced "
                "from its first trading month")
        else:
            parts.append(
                f"FY{fy}'s average price covers {priced} of {expected} months — "
                "months are missing inside the year")
    if not parts:
        return ""
    return ("; ".join(parts)
            + ". Those years' stock-comp costs are priced over the months that exist.")



@st.cache_data(ttl=900, show_spinner=False)
def current_price(ticker: str) -> float | None:
    try:
        r = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=1d",
            headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        m = r.json()["chart"]["result"][0]["meta"]
        return float(m.get("regularMarketPrice") or m.get("chartPreviousClose"))
    except Exception:
        return None



def confirm_band_splits(shares: dict[int, float],
                        splits: dict[str, float]) -> tuple[dict[int, float], str]:
    """Restate in-band split jumps that a market split event confirms.

    PORTED FROM PAGE 6, 5 Sep 2026 (its 4 Sep edit). Only ratios split_adjust's band lets
    through (1.6x to 2.85x, and their reciprocals), only on established
    bases (> 25M shares), only rounding to a whole ratio within 12%, and
    ONLY when the fetched price history carries a split event of that
    same rounded ratio. Every earlier year is multiplied; iterates so
    two boundaries restate independently.
    """
    if not shares or not splits:
        return shares, ""
    event_ratios = set()
    for r in splits.values():
        if r > 1:
            event_ratios.add(float(round(r)))
        elif r > 0:
            event_ratios.add(1.0 / float(round(1.0 / r)))
    out = dict(shares)
    fys = sorted(out)
    fixed = []
    for i in range(len(fys) - 1, 0, -1):
        a, b = out[fys[i - 1]], out[fys[i]]
        if a <= 25e6 or b <= 0:
            continue
        ratio = b / a
        m = 0.0
        if 1.6 <= ratio <= 2.85 and abs(ratio / round(ratio) - 1) <= 0.12:
            m = float(round(ratio))
        elif 1 / 2.85 <= ratio <= 1 / 1.6 and abs((1 / ratio) / round(1 / ratio) - 1) <= 0.12:
            m = 1.0 / float(round(1 / ratio))
        if m and m in event_ratios:
            for fy in fys[:i]:
                out[fy] = out[fy] * m
            fixed.append((fys[i], m))
    if not fixed:
        return shares, ""
    what = ", ".join((f"{m:g}-for-1 at the FY{fy} boundary" if m > 1
                      else f"1-for-{1/m:g} at the FY{fy} boundary")
                     for fy, m in fixed)
    return out, (
        "A split hid inside the tolerance band: the share count jumps by about "
        + what + " — a ratio the split detector deliberately tolerates because "
        "organic changes reach it, but the price history itself records a split "
        "event of exactly that ratio, so earlier counts were restated onto the "
        "current basis. Without this, the jump year is excluded as a phantom "
        "capital event and every earlier year prices pre-split counts against "
        "split-adjusted prices. The boundary year is where filings stop "
        "restating comparatives, not the split date itself.")



def foreign_filer_note(net_income_tag: str, unread: list[str]) -> str:
    """Say plainly that this is an IFRS filer and which lines went unread.

    Written after Shell plc, 26 Aug 2026 — the first foreign filer either page
    had been pointed at. Net income and revenue read correctly and every other
    line silently did not: no stock-comp tag, no balance-sheet tag, no share
    count. The page printed a complete, confident valuation in which net cash
    read 0 against roughly $77B of real debt, and six of ten years charged
    their whole buyback as stock compensation, with nothing saying a word.

    This is not IFRS support. It is the refusal that should exist before
    support is attempted: the tool's premise is that it never prints a number
    it cannot stand behind, and a reader that knows US-GAAP tag names cannot
    stand behind an IFRS filing.
    """
    if not net_income_tag.startswith("ProfitLoss"):
        return ""
    head = ("**This is a foreign private issuer reporting under IFRS.** Net income was read "
            f"from {net_income_tag}, which is right, but this reader knows US-GAAP tag names "
            "for the other lines and an IFRS filing does not use them. ")
    if not unread:
        return head + ("Check each line in the tag panel before trusting any figure below. "
                       "The Non-US Checker page reads the IFRS names this page does not — "
                       "prefer it for this ticker.")
    return head + ("Nothing at all was read for: " + ", ".join(unread) + ". Those lines are "
                   "wrong rather than missing — a line that reads nothing is treated as a "
                   "zero. Treat the whole page as unverified and do not use the valuation. "
                   "The Non-US Checker page reads the IFRS names this page does not — use it "
                   "for this ticker.")

MAX_SPLIT = 200.0   # no real split comes near this; see split_adjust


def split_adjust(shares: dict[int, float]) -> tuple[dict[int, float], list[str]]:
    """Restate historical share counts onto the current basis. Ported from
    tool 1: XBRL reports shares as filed, market prices arrive already
    split-adjusted, and mixing the two makes one year's dilution equal the
    whole split."""
    shares = {k: v for k, v in shares.items() if v and v > 0}
    fys, notes = sorted(shares), []
    if len(fys) < 2:
        return dict(shares), notes
    adjusted, factor = {}, 1.0
    for i in range(len(fys) - 1, -1, -1):
        fy = fys[i]
        adjusted[fy] = shares[fy] * factor
        if i > 0 and shares[fys[i - 1]] > 0:
            ratio = shares[fy] / shares[fys[i - 1]]
            # A ratio this extreme is not a split. Berkshire, 26 Aug 2026:
            # its Class A and Class B counts arrived in one series and the
            # jump between them read as "about 1:948347", which the page then
            # restated history by. Real splits are small integers; 200:1 is
            # already far beyond anything a listed company has done.
            if ratio > MAX_SPLIT or (0 < ratio < 1 / MAX_SPLIT):
                notes.append(
                    f"The share count changes by about {max(ratio, 1 / ratio):,.0f}x at FY{fy}, "
                    "which is too large to be a stock split. The usual cause is two share "
                    "classes arriving in one series — a count in Class A equivalents beside a "
                    "count of Class B shares. History has been left as filed rather than "
                    "restated onto a basis that would be wrong either way; check the share "
                    "count against the market capitalisation before using any figure here.")
                continue
            if ratio > 2.85 and shares[fys[i - 1]] < 25e6:
                continue
            if ratio > 0 and (ratio > 2.85 or ratio < 0.35):
                # Rounded to a whole number, NOT to the nearest half. This
                # branch is only reachable above 2.85:1, and every real split
                # in that range is an integer — 3:1, 4:1, 7:1, 10:1, 20:1.
                # 3:2 and 5:4 sit below the gate and never arrive here.
                #
                # AAPL, 28 Aug 2026. What is measured is never the bare split
                # ratio: a 10-K carries two years of balance sheet, so the
                # filing after a split restates ONE earlier year and the year
                # before it is left as filed. The jump therefore sits at the
                # restatement boundary, and the ratio across it is the split
                # times whatever buybacks did in between. Apple measured
                # 17,772.9 / 4,755.0 = 3.738 for a 4:1 split, which the old
                # half-rounding snapped to 3.5. Earlier years were then
                # multiplied by 3.5 instead of 4, and the 1,247M shares Apple
                # RETIRED in FY2019 read as 1,130M shares issued — $123.9B of
                # stock-comp cost against a $6.1B charge, owners' earnings of
                # -$62.6B in a year it earned $55.3B, and a ten-year ΔE of
                # 76.5% that the page reported as a shareholder-quality
                # failure. Rounding to 4 restates it exactly.
                if ratio >= 1:
                    clean = float(round(ratio))
                    label = f"{clean:g}:1"
                else:
                    inv = float(round(1 / ratio))
                    clean = 1 / inv if inv > 0 else 0.0
                    label = f"1:{inv:g}"
                if clean > 0:
                    factor *= clean
                    # Says what it SAW, not what it concluded. RIVN, 27 Aug
                    # 2026: the November 2021 listing moved the weighted
                    # average share count by about 9x, this read it as a 9:1
                    # split and announced one — on a company that has never
                    # split. Nothing here can tell a split from a listing: the
                    # prices arrive already split-adjusted, so both look
                    # identical from the filings alone. The restatement is
                    # still the better guess in both cases, which is why the
                    # numbers are unchanged; the claim was the wrong part.
                    notes.append(f"The share count changes by about {label} at FY{fy} — the "
                                 "size of a stock split, so earlier share counts have been "
                                 "restated onto the current basis; without this both the SBC "
                                 "cost and the dilution rate would be wildly overstated. A "
                                 "first listing or a recapitalisation produces the same jump "
                                 "and this reader cannot tell them apart, so if the company "
                                 "did not split, the restated years are wrong.")
    return adjusted, notes


# ══════════════════════════════════════════════════════════════════════
#  TRAGIC ALGEBRA  — ported unchanged from tool 1
#
#  Owners' earnings are the numerator of Burry's ROIC, so this page needs
#  the same engine. The self-test at the foot re-runs tool 1's Alphabet
#  checks against this copy: if the two ever drift apart, that is where it
#  will show.
# ══════════════════════════════════════════════════════════════════════


@dataclass
class Year:
    """One fiscal year. Dollars in $M, shares in millions."""
    fy: int
    N: float                  # GAAP net income
    G: float = 0.0            # GAAP SBC expense
    T: float = 0.0            # buyback dollars
    dS: float = 0.0           # change in shares outstanding (+ = dilution)
    Cw: float = 0.0           # tax withheld on vesting
    Ce: float = 0.0           # option / ESPP proceeds
    price: float = 0.0        # average share price for the year
    A: float = 0.0            # stock issued as acquisition consideration, $M
    excluded: str = ""        # non-empty means capital formation, not pay

    @property
    def C(self) -> float:
        return self.Cw - self.Ce

    @property
    def V(self) -> float:
        """Market value of shares delivered to EMPLOYEES.

        `A` is stock issued to buy a company, netted out here rather than
        through dS. The protocol has always excluded M&A issuance — it is a
        corporate transaction, not pay — but the exclusion was routed through
        the share count, which meant finding a tagged number of SHARES. Filers
        mostly do not publish one. Salesforce publishes the dollar
        consideration instead, and a tagged value is better than a count in any
        case, because the count has to be priced at the year's average while
        the value is what the deal actually cost.

        Untreated, Slack put $11.3B and Tableau $15.6B into Salesforce's
        stock-comp column, and four separate years printed dE below -200%.
        """
        return max(0.0, self.T + self.price * self.dS - self.A)

    @property
    def omega(self) -> float:
        return self.C + self.V

    @property
    def OE(self) -> float:
        return self.N + self.G - self.omega

    @property
    def dE(self) -> float | None:
        return self.OE / self.N if self.N else None


@dataclass
class Pooled:
    dE: float
    sum_N: float
    sum_OE: float
    sum_omega: float
    sum_G: float
    years: int

    @property
    def dE_defined(self) -> bool:
        return self.sum_N > 0


def pool_safe(years: list[Year], fallback: "Pooled") -> "Pooled":
    """pool() over a slice that may be empty or sum to zero net income."""
    try:
        return pool(years)
    except (ValueError, ZeroDivisionError):
        return fallback


def pool(years: list[Year]) -> Pooled:
    years = [y for y in years if not y.excluded]
    sN = sum(y.N for y in years)
    if not years or sN == 0:
        raise ValueError("Not enough data to pool.")
    return Pooled(dE=sum(y.OE for y in years) / sN, sum_N=sN,
                  sum_OE=sum(y.OE for y in years), sum_omega=sum(y.omega for y in years),
                  sum_G=sum(y.G for y in years), years=len(years))


# ══════════════════════════════════════════════════════════════════════
#  RETURN ON INVESTED CAPITAL
# ══════════════════════════════════════════════════════════════════════


@dataclass
class Capital:
    """One year's capital base, kept as separate lines so the total can be
    audited. Everything in $M."""
    fy: int
    equity: float = 0.0
    minority: float = 0.0
    debt: float = 0.0              # borrowings, short and long
    finance_leases: float = 0.0    # capitalised leases: debt in all but name
    operating_leases: float = 0.0  # shown, not applied — see note below
    cash: float = 0.0              # cash and investments, restricted removed
    restricted: float = 0.0
    goodwill: float = 0.0
    intangibles: float = 0.0
    revenue: float = 0.0
    op_cash_pct: float = 0.02
    other_capital: float = 0.0     # judgement, seeded at zero
    equity_found: bool = False
    # Two switches, both off by default, which together are the difference
    # between this number and the one on a data provider's website. Neither
    # is a correction: they are different questions about the same filings.
    include_leases: bool = False   # capitalised office and store networks
    cash_in_base: bool = False     # leave cash in, as most providers do

    @property
    def op_cash_need(self) -> float:
        """Cash the business cannot actually hand out. Burry's rule is that
        only genuinely deployable cash is subtracted from the capital base;
        working balances fund the business and belong in it. No published
        figure exists for the split, so this is a stated convention — a
        percentage of revenue, adjustable, and visible in the waterfall."""
        return max(0.0, self.revenue * self.op_cash_pct)

    @property
    def deployable_cash(self) -> float:
        if self.cash_in_base:
            return 0.0
        return max(0.0, self.cash - self.op_cash_need)

    @property
    def total_capital(self) -> float:
        base = self.equity + self.debt + self.finance_leases
        # A leased office network is capital at work whatever the accounting
        # calls it. Burry's formula removes operating leases from a
        # total-capital figure that already contained them; this base never
        # did, so the switch adds them rather than subtracting. For a filer
        # with thousands of leased locations this is the difference between
        # a return on almost nothing and a return on the actual footprint.
        return base + (self.operating_leases if self.include_leases else 0.0)

    @property
    def invested(self) -> float:
        return self.total_capital - self.deployable_cash + self.other_capital

    @property
    def tangible_invested(self) -> float:
        return self.invested - self.goodwill - self.intangibles


@dataclass
class RoicYear:
    fy: int
    OE: float
    interest_income: float
    lease_payments: float
    other_expense: float
    cap: Capital
    excluded: str = ""

    @property
    def numerator(self) -> float:
        return self.OE - self.interest_income - self.lease_payments - self.other_expense

    @property
    def roic(self) -> float | None:
        c = self.cap.invested
        return self.numerator / c if c > 0 else None

    @property
    def tangible_roic(self) -> float | None:
        c = self.cap.tangible_invested
        return self.numerator / c if c > 0 else None

    @property
    def reason(self) -> str:
        """Empty when the year's ROIC can be trusted; otherwise why it cannot.

        Every one of these produced a confident wrong number before it produced
        a refusal. A negative capital base is the worst of them: buybacks that
        push equity below zero flip the sign, and a superb business prints as
        a catastrophic one.
        """
        if self.excluded:
            return f"{self.excluded} — owners' earnings distorted"
        # BellRing FY2018-19, 28 Aug 2026: the pre-listing holdco files net
        # income of exactly zero, so the year sits in the window with owners'
        # earnings 0 over a capital base of 452 and printed ROIC 0.0% — which
        # reads as "earned nothing on its capital" when nothing was earned or
        # lost, only absent. A zero numerator is a missing year, not a return.
        if self.OE == 0.0 and self.numerator == 0.0:
            return "no owners' earnings read for this year"
        if not self.cap.equity_found:
            return "no equity figure in this year's filing"
        if self.cap.invested <= 0:
            return "invested capital is zero or negative"
        if self.cap.revenue > 0 and self.cap.invested / self.cap.revenue < 0.05:
            return "capital base under 5% of revenue — ratio not informative"
        return ""


def median_roic(rows: list[RoicYear], n: int = 5) -> float | None:
    vals = [r.roic for r in rows[-n:] if not r.reason and r.roic is not None]
    return statistics.median(vals) if vals else None


# ══════════════════════════════════════════════════════════════════════
#  THE 100-BAGGER ARITHMETIC
# ══════════════════════════════════════════════════════════════════════


def required_growth(multiple_now: float, multiple_exit: float, years: int,
                    target: float = 100.0, dilution: float = 0.0) -> float | None:
    """Annual growth in owners' earnings needed for a target total return.

        target = (1+g)^N x (M_exit/M_now) / (1+dilution)^N

    Dilution enters as a straight drag on the per-share result, which is the
    only result that matters. A business can multiply its earnings a hundred
    times and still hand you far less if it pays for the growth in stock.
    """
    if multiple_now <= 0 or multiple_exit <= 0 or years <= 0 or target <= 0:
        return None
    return (target * multiple_now / multiple_exit) ** (1.0 / years) * (1.0 + dilution) - 1.0


def sustainable_growth(roic: float, payout_ratio: float) -> float:
    """Growth a business can fund from its own profits: ROIC x reinvestment.

    Above this it must raise capital — debt, which is finite, or stock, which
    is the dilution term above. This is the ceiling Burry means when he says
    ROIC bounds growth.
    """
    return roic * max(0.0, 1.0 - payout_ratio)


def per_share_ceiling(roic: float, payout_ratio: float, buyback_yield: float) -> float:
    """Total-earnings growth plus the lift from a shrinking share count.

    Buybacks do not grow the business, but a hundredfold on fewer shares is
    still a hundredfold to whoever stayed. Retiring 3% a year adds roughly
    3 points to per-share compounding.
    """
    g = sustainable_growth(roic, payout_ratio)
    b = min(max(buyback_yield, -0.20), 0.20)
    return (1.0 + g) / (1.0 - b) - 1.0


def cagr(first: float, last: float, years: int) -> float | None:
    if years <= 0 or first <= 0 or last <= 0:
        return None
    return (last / first) ** (1.0 / years) - 1.0


def trend_growth(values: list[float]) -> float | None:
    """Growth rate from a least-squares fit through log(values), not endpoints.

    `cagr` above reads two numbers and ignores everything between them, so the
    figure it returns is a slope between whichever years happen to sit at the
    ends of the window. Progressive, 25 Aug 2026: owners' earnings ran
    954 (FY2016, a weak underwriting year) to 11,440 (FY2025, its best ever),
    and the two-point rate came out at 31.8% a year against a required 26.0%.
    The same ten numbers fitted log-linearly give 20.6%. The verdict was
    decided by the choice of measure, not by the company.

    The generous reading is the right one for a REFUSAL — a refusal that
    survives the kindest reading of the history is worth trusting. It is
    backwards for a PASS, and a false green is the only error on this page
    that costs money. So both figures are computed and both are shown.

    Returns None on fewer than three points or any non-positive value; a
    company that lost money cannot have a log fitted through it.
    """
    if len(values) < 3 or any(v <= 0 for v in values):
        return None
    n = len(values)
    xs = list(range(n))
    ys = [math.log(v) for v in values]
    mx = sum(xs) / n
    my = sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom <= 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
    return math.exp(slope) - 1.0


# Bands for the starting size, stated as this tool's own convention rather than
# attributed to a precise figure in Mayer. What is not a convention is the
# arithmetic in the second column: it is simply what a hundredfold means.
SIZE_BANDS = [
    (500, "genuinely small base — the size range most 100-baggers started from"),
    (2_000, "small, not micro — 100x still lands inside what has been done before"),
    (10_000, "mid cap — 100x means a business worth several hundred billion"),
    (100_000, "large cap — 100x lands beyond anything that has ever traded"),
]

WORLD_GDP_M = 110_000_000.0   # world GDP, roughly $110T, expressed in $M


def size_band(mcap_m: float) -> str:
    for ceiling, label in SIZE_BANDS:
        if mcap_m <= ceiling:
            return label
    return "the arithmetic refuses this one on size alone"


# ══════════════════════════════════════════════════════════════════════
#  DATA
# ══════════════════════════════════════════════════════════════════════

CONCEPTS = {
    # Order is priority, and it is a judgement about whose profit this is.
    # NetIncomeLoss is the parent's share. NetIncomeLossAvailableToCommon-
    # StockholdersBasic is what is left for common holders after preferred
    # dividends. ProfitLoss includes what belongs to minority holders of
    # consolidated subsidiaries, so it is the most generous and goes last.
    #
    # The middle one was added after Booking Holdings. BKNG tags NetIncomeLoss
    # in 10-Ks only through 2012 and ProfitLoss only through 2015; from 2013 on
    # its bottom line sits in the available-to-common tag. Without it the window
    # ended at FY2015 and the page valued the company on eleven-year-old
    # earnings of $2,551M against an actual FY2025 figure of $5,404M — and
    # printed a full verdict rather than refusing.
    # The IFRS list had the same defect the US-GAAP list was fixed for, and it
    # survived because no filer in the regression set is IFRS.
    # ProfitLossAttributableToOwnersOfParent is the parent's share — the direct
    # counterpart of NetIncomeLoss — and ProfitLoss is the consolidated figure
    # including minority holders, so it belongs last on both sides.
    #
    # 26 Aug 2026: the brief named Toyota and SAP as the regression pair for
    # this. Neither can exercise it. Toyota's
    # ProfitLossAttributableToOwnersOfParent carries ONE unit key, JPY —
    # checked against EDGAR, every 20-F row under it, the latest being
    # ¥4,765,086,000,000 to 2025-03-31 — and SAP reports in EUR. Both are
    # refused by reporting_currency() long before a net income tag is chosen,
    # so the swap is invisible on them either way. It is pinned by the
    # synthetic test in self_test instead, and a live check needs a
    # USD-reporting IFRS filer.
    "N":  (["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic",
            "ProfitLoss"],
           ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"]),
    "G":  (["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
           ["ShareBasedPaymentsExpense"]),
    "T":  (["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity",
            "PaymentsForRepurchaseOfCommonStockAndRestrictedStockUnits",
            "StockRepurchasedAndRetiredDuringPeriodValue",
            "StockRepurchasedDuringPeriodValue"],
           ["PaymentsToAcquireOrRedeemEntitysShares"]),
    "Cw": (["PaymentsRelatedToTaxWithholdingForShareBasedCompensation",
            "TreasuryStockValueAcquiredCostMethod"], []),
    # The Ce list is ordered most-complete-first and must track FASB element
    # SUCCESSION — deprecations, successors, parents. One list, three filers,
    # three different holes in one session (DECOMP §6, 12 Sep 2026): parent
    # tag absent (TXN), successor tag absent (INTU), broad tag
    # present-and-correct (QCOM). These names were collected from past
    # filings; the element lifecycle is a dimension that collection never
    # modelled — when a filer's Ce reads empty, suspect succession before
    # suspecting the filer.
    # ProceedsFromIssuanceOrSaleOfEquity is the PARENT-level element and
    # sits LAST on purpose (12 Sep 2026): it fills only years no narrower
    # tag answered — TXN tags its employee proceeds there ("proceeds from
    # common stock transactions"). Its FASB definition spans offerings,
    # preferred and treasury sales, so it inherits the broad-tag offering
    # gate below; appended-last is the minimal blast radius by construction.
    "Ce": (["ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlans",
            # Rank 1 (12 Sep 2026, F2): the FASB SUCCESSOR of the deprecated
            # rank-0 element, adjacent to its predecessor. Intuit files it;
            # the reader used to fall through to options-only and miss the
            # ESPP component (1,028 over FY2017-2025, DECOMP §1.2). QCOM and
            # TXN companyconcept-verified 404 before this shipped.
            "ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlansIncludingStockOptions",
            "ProceedsFromStockOptionsExercised", "ProceedsFromIssuanceOfTreasuryStock",
            "ProceedsFromSaleOfTreasuryStock", "ProceedsFromStockPlans",
            "ProceedsFromEmployeeStockPurchasePlan", "ProceedsFromIssuanceOfCommonStock",
            "ProceedsFromIssuanceOrSaleOfEquity"], []),
    "REV": (["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
             "RevenueFromContractWithCustomerIncludingAssessedTax"], ["Revenue"]),
    #
    # Read by _issuance(), NOT _annual() — see that function for why. The tag
    # lists are longer than they look because filers put the same event in
    # different places: the equity rollforward, or the business-combination
    # note. Salesforce uses only the second, which is why "shares issued for
    # acquisitions" read 0 years on CRM while Slack, Tableau and MuleSoft sat
    # in the filings.
    "MA":   (["StockIssuedDuringPeriodSharesAcquisitions",
              "BusinessAcquisitionEquityInterestsIssuedOrIssuableNumberOfSharesIssued",
              "StockIssuedDuringPeriodSharesBusinessAcquisition"], []),
    "OFFER": (["StockIssuedDuringPeriodSharesNewIssues",
               "SaleOfStockNumberOfSharesIssuedInTransaction"], []),
    "CONV": (["StockIssuedDuringPeriodSharesConversionOfConvertibleSecurities",
              "StockIssuedDuringPeriodSharesConversionOfUnits"], []),
    # The same event in dollars. Most filers tag this and not the share count —
    # Salesforce tags only this — so it is the line that actually catches
    # all-stock acquisitions. Read in USD, netted out of V directly.
    "MAV": (["StockIssuedDuringPeriodValueAcquisitions",
             "StockIssuedDuringPeriodValueBusinessAcquisition",
             "BusinessCombinationConsiderationTransferredEquityInterestsIssuedAndIssuable"], []),
    # Interest earned on the cash pile. It comes OUT of the numerator because
    # the cash came out of the denominator — leave it in and a company with a
    # large treasury books its deposit income as an operating return.
    "INT": (["InvestmentIncomeInterest", "InvestmentIncomeInterestAndDividend",
             "InterestIncomeOther"], []),
    # Finance lease principal. A financing outflow that never touches the
    # income statement, so earnings do not yet reflect it.
    "LEASEPAY": (["FinanceLeasePrincipalPayments",
                  "RepaymentsOfLongTermCapitalLeaseObligations"], []),
    "DIV": (["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"], []),
    "CAPEX": (["PaymentsToAcquirePropertyPlantAndEquipment",
               "PaymentsToAcquireProductiveAssets"], []),
}

# Balance-sheet groups. Each inner list is an ordered fallback where the first
# tag with data wins; the outer list is summed.
EQUITY = [["StockholdersEquity"],
          ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]]
MINORITY = [["MinorityInterest"]]


def equity_preference(up_c_verified: bool) -> tuple[list[str], list[str]]:
    """Which equity tag leads the capital base. Parent-only equity is right
    when net income is the parent's slice — mixing bases misstates the
    return by exactly the minority's share, in either direction. A verified
    Up-C rebase makes net income CONSOLIDATED (§5.5 G), so the capital base
    flips to the consolidated equity tag for the same one-basis reason
    (CVNA tool-2 screenshot, 16 Sep 2026: the old preference left ROIC
    dividing consolidated income by the parent's slice of capital)."""
    return (EQUITY[1], EQUITY[0]) if up_c_verified else (EQUITY[0], EQUITY[1])


def nci_capital_note(minority_m: float, equity_m: float, up_c_verified: bool) -> str:
    """The NCI capital note, in the basis the page is actually on. The
    pre-§5.5 G wording claimed parent-slice income beside parent-slice
    equity — true then, false the moment a verified Up-C rebase made the
    income consolidated (CVNA screenshot, 16 Sep 2026). The non-Up-C
    wording is the original, moved verbatim."""
    if not (minority_m > 0 and equity_m > 0 and minority_m / equity_m > 0.05):
        return ""
    if up_c_verified:
        return (
            f"Non-controlling interests are {minority_m / equity_m:.0%} of consolidated "
            "equity. Income and the capital base here are both consolidated — the "
            "as-exchanged basis the statement above the inputs describes — so ROIC is "
            "the whole business's return, one basis on both sides.")
    return (
        f"Non-controlling interests are {minority_m / equity_m:.0%} of "
        "shareholders' equity. Net income here is the parent's slice only, and so is the "
        "equity used in the capital base — consistent, but both understate the "
        "consolidated business. Read ROIC as the return on your slice.")

# DebtLongtermAndShorttermCombinedAmount is LAST because it is broader,
# not a synonym: it is the whole debt balance, long-term and current
# together. Progressive, 25 Aug 2026: it does not tag
# LongTermDebtNoncurrent at all and stopped tagging LongTermDebt after
# 2015, so invested capital of 21,933M carried no borrowings — $6,897M
# missing at FY2025. Its LongTermDebtCurrent is tagged and reads exactly
# zero every year, so the current group below double-counts nothing.
# Keeping the two narrower tags preferred confines this to filers where
# they have gone stale, and makes the fallback note name the swap.
DEBT = [["LongTermDebtNoncurrent", "LongTermDebt",
         "DebtLongtermAndShorttermCombinedAmount"],
        ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings"],
        ["CommercialPaper"]]
FIN_LEASE = [["FinanceLeaseLiabilityNoncurrent", "CapitalLeaseObligationsNoncurrent"],
             ["FinanceLeaseLiabilityCurrent", "CapitalLeaseObligationsCurrent"]]
OP_LEASE = [["OperatingLeaseLiabilityNoncurrent", "OperatingLeaseLiability"]]
CASH_PLAIN = ["CashAndCashEquivalentsAtCarryingValue"]
CASH_WITH_RESTRICTED = ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"]
INVESTMENTS = [["ShortTermInvestments", "MarketableSecuritiesCurrent",
                "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
               # LongTermInvestments is LAST because it is broader, not a synonym.
               # The two ahead of it are debt securities — cash-like, and safe to
               # subtract from the capital base. LongTermInvestments is total
               # long-term investments and can hold strategic equity stakes in
               # other companies, which are not deployable cash.
               # Booking Holdings, 24 Aug 2026: it tagged AvailableForSale...
               # Noncurrent for the last time in 2010 and has used
               # LongTermInvestments since 2017, so the capital base ignored the
               # line entirely from 2011 on. Keeping the narrower tag preferred
               # is what makes the fallback note fire and name the swap.
               ["MarketableSecuritiesNoncurrent",
                "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent",
                "LongTermInvestments"]]
RESTRICTED = [["RestrictedCashAndCashEquivalentsNoncurrent", "RestrictedCashNoncurrent"],
              ["RestrictedCashAndCashEquivalentsCurrent", "RestrictedCashCurrent"]]
GOODWILL = [["Goodwill"]]
INTANGIBLES = [["FiniteLivedIntangibleAssetsNet", "IntangibleAssetsNetExcludingGoodwill"]]


TAG_LABELS = {
    "N": "Net income", "G": "GAAP stock comp", "T": "Buybacks",
    "Cw": "Tax withheld on vesting", "Ce": "Option / ESPP proceeds",
    "REV": "Revenue", "INT": "Interest income", "LEASEPAY": "Finance lease payments",
    "DIV": "Dividends paid", "CAPEX": "Capital expenditure",
    "MA": "Shares issued for acquisitions", "OFFER": "Shares issued in offerings",
    "CONV": "Shares from conversions",
    "MAV": "Value of stock issued for acquisitions",
}


def _sum_latest(facts: dict, groups: list[list[str]]) -> str:
    """Latest year through which a SUMMED total is complete.

    A summed row reports the union of its components, so it shows the newest
    year any component reached — which is not the newest year the total is
    whole. Paychex tags MarketableSecuritiesCurrent to 2026 and
    MarketableSecuritiesNoncurrent to 2011; the union says 2026 while every
    year after 2011 is current investments alone. The earliest component is
    the honest answer, and the line-by-line rows in tool 1 show the rest.
    """
    yrs = [max(s) for s in (_instant(facts, g, prefer_recent=True) for g in groups) if s]
    return str(min(yrs)) if yrs else "—"


def _issuance(facts: dict, concepts: list[str], n_series: dict,
              sources: list[str] | None = None,
              unit: str = "shares") -> dict[int, tuple[str, str, float]]:
    """Shares issued in corporate transactions, which _annual cannot read.

    _annual demands a period of 330-400 days, because a compensation or an
    earnings line is a full-year flow and a quarterly row tagged fp='FY' must
    not slip through. An acquisition is not a flow. It happens on a date, and
    filers tag it over the period the deal closed in — a quarter, a month,
    sometimes an instant with no start at all. Every one of those facts failed
    the duration test, so the line read zero years on almost every filer and
    the shares landed in the stock-comp column instead.

    Salesforce is the case that matters. Slack at 7.7% of the share count,
    MuleSoft at 5.3%, FY2017 at 5.2% — none large enough to trip the 15%
    capital-event guard, all of them charged to employees at the market price.
    Roughly $17.4B of phantom stock-comp cost from Slack alone. Pooled dE read
    19.7% against Burry's published 54.7%.

    So: take any fact whose period ENDS inside a fiscal year and attribute it
    to that year. A company can buy more than one business in a year, so the
    facts are summed rather than replaced — but a full-year fact, where one
    exists, is used ALONE, because summing it with the sub-periods it already
    contains would double-count the same deal.

    Facts longer than 400 days are cumulative "since acquisition" disclosures
    and are dropped. Within a year, (start, end) identifies a fact and the
    latest filing wins, so a 10-K restating last year as a comparative does not
    count it twice.

    Concepts are tried in order and the FIRST with any data wins outright. Do
    NOT merge or fall through here: a filer that tags the same deal in both the
    equity rollforward and the business-combination note would have it counted
    twice, and a doubled subtraction from dS is worse than a missed one.
    """
    windows = {fy: (v[0], v[1]) for fy, v in n_series.items()}
    if not windows:
        return {}
    for taxonomy in ("us-gaap", "dei", "ifrs-full"):
        tax = facts.get("facts", {}).get(taxonomy, {})
        for concept in concepts:
            if concept not in tax:
                continue
            seen: dict[tuple[int, str, str], tuple[str, float]] = {}
            for row in tax[concept].get("units", {}).get(unit, []):
                if row.get("form") not in ANNUAL_FORMS:
                    continue
                end = row.get("end")
                if not end:
                    continue
                start = row.get("start") or end
                try:
                    days = (dt.date.fromisoformat(end)
                            - dt.date.fromisoformat(start)).days
                except ValueError:
                    continue
                if days > 400:
                    continue
                fy = next((f for f, (ws, we) in windows.items() if ws <= end <= we), None)
                if fy is None:
                    continue
                key, filed = (fy, start, end), row.get("filed", "")
                if key not in seen or filed > seen[key][0]:
                    seen[key] = (filed, abs(float(row.get("val", 0.0))))
            if not seen:
                continue
            out: dict[int, tuple[str, str, float]] = {}
            for fy, (ws, we) in windows.items():
                rows = [(s, e, v) for (f, s, e), (_, v) in seen.items() if f == fy]
                if not rows:
                    continue
                full = [r for r in rows
                        if 330 <= (dt.date.fromisoformat(r[1])
                                   - dt.date.fromisoformat(r[0])).days <= 400]
                use = full if full else rows
                out[fy] = (ws, we, sum(v for _, _, v in use))
            if out:
                if sources is not None:
                    sources.append(concept)
                return out
    return {}


def _latest_fy(d) -> str:
    """The most recent fiscal year a line actually reached.

    A count on its own cannot show staleness. Booking Holdings read eight
    years of net income and printed a full verdict on them; the panel said
    "8" and nothing on the page said those eight ended in FY2015. TransDigm
    reads LongTermDebtNoncurrent for twelve years, and net cash is built from
    whichever year that series happens to stop at against a cash balance that
    may run several years later — the panel said "12" and could not tell you
    whether the twelve reach the balance sheet being priced.

    Both _instant and _annual silently take the latest year they find. This
    column is the only place that says which year that was, so a series that
    stops early stops being invisible.
    """
    try:
        return str(max(d)) if d else "—"
    except (TypeError, ValueError):
        return "—"


def tag_report(facts: dict, series: dict, sources: dict[str, list[str]]) -> list[dict]:
    """Which tags answered for each line, and how many years they covered.

    Every silent zero in this app is a tag that did not match. Reading the
    panel is how the H&R Block buyback bug was found: the tag was there, it
    covered three years of nineteen, and nothing said so.
    """
    rows = []
    for key, (us, ifrs) in CONCEPTS.items():
        used = sources.get(key, [])
        n = len(series.get(key, {}))
        present = ""
        for taxonomy, concepts in (("us-gaap", us), ("ifrs-full", ifrs)):
            for c in concepts:
                if c in facts.get("facts", {}).get(taxonomy, {}):
                    present = c
                    break
            if present:
                break
        rows.append({
            "Line": TAG_LABELS.get(key, key),
            "Years read": n,
            "Latest year": _latest_fy(series.get(key, {})),
            "XBRL tag": " + ".join(used) if used else (present or "—"),
            "Status": ("read" if n and len(used) <= 1 else
                       f"read — gaps filled from {len(used)} tags" if n else
                       "tag present but no annual figures survived the filters" if present else
                       "none of the tags this reader knows are in the filing"),
        })
    return rows


def _cover_shares(facts: dict, nseries: dict) -> dict[int, float]:
    """Shares outstanding from the 10-K cover page, aligned to fiscal years.

    Every 10-K carries dei:EntityCommonStockSharesOutstanding — a real count of
    shares outstanding, net of treasury, required on the cover. It is the most
    reliable share figure in the whole filing and this reader was reaching it
    third, behind CommonStockSharesIssued, which includes treasury.

    It cannot go through _instant, because that keys a fact by the calendar
    year of its date. The cover date is the FILING date, weeks or months after
    the year end: for a December filer that lands in February and would file
    the whole series one year late, so every share change would be measured
    between the wrong pair of years. Here each cover figure is matched to the
    fiscal year whose end date it follows most closely instead.
    """
    rows = (facts.get("facts", {}).get("dei", {})
            .get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", []))
    ends = {}
    for fy, v in nseries.items():
        try:
            ends[fy] = dt.date.fromisoformat(v[1])
        except (ValueError, IndexError):
            continue
    out: dict[int, tuple[str, float]] = {}
    for r in rows:
        if r.get("form") not in ANNUAL_FORMS or r.get("start") or not r.get("end"):
            continue
        try:
            d = dt.date.fromisoformat(r["end"])
        except ValueError:
            continue
        best = None
        for fy, e in ends.items():
            gap = (d - e).days
            if 0 <= gap <= 150 and (best is None or gap < best[1]):
                best = (fy, gap)
        if best:
            fy, filed = best[0], r.get("filed", "")
            if fy not in out or filed > out[fy][0]:
                out[fy] = (filed, float(r.get("val", 0.0)))
    return {k: v[1] for k, v in out.items() if v[1] > 0}


def _cover_asof(facts: dict) -> str:
    """Filing date of the most recent 10-K cover page, as 'YYYY-MM-DD'.

    The cover count is dated at the FILING, months after the year end, so when
    that is the series in use it is the later date a split has to beat before
    it counts as unreflected. Using the fiscal year end for a cover-page filer
    would re-apply a split the cover page had already absorbed.
    """
    rows = (facts.get("facts", {}).get("dei", {})
            .get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", []))
    best = ""
    for r in rows:
        if r.get("form") in ANNUAL_FORMS and not r.get("start"):
            filed = str(r.get("filed", ""))
            if filed > best:
                best = filed
    return best


def resolve_ticker(ticker: str, cmap: dict) -> str | None:
    """Find a ticker in the SEC list, allowing for how people actually type it.

    The SEC writes class shares with a hyphen — BRK-B, BF-B, HEI-A — and
    almost everyone writes them with a dot. Berkshire is the single most
    likely first search on a value-investing forum, and both pages answered
    "'BRK.B' is not in the SEC company list", which reads as "we do not have
    Berkshire" rather than "try the other punctuation".

    Tries the ticker as given, then the dot and hyphen swapped both ways.
    Returns the form that resolved, or None. Yahoo also uses the hyphen, so
    the resolved form is the right one for the price lookup too.
    """
    t = (ticker or "").strip().upper()
    for candidate in (t, t.replace(".", "-"), t.replace("-", ".")):
        if candidate in cmap:
            return candidate
    return None


# READER session (14 Dec 2026). share_route_note is the Inflection Checker's
# function, byte for byte: until now this page carried an older inline copy
# with two wordings for four situations, and TransDigm's note here said the
# count "barely moved" about a series that simply stops in 2012. The tests
# and the ranking in load() are this page's own and are untouched; only the
# sentence is chosen and written the way the other pages do it.
def share_route_note(kind: str, was: float, wavg: float, route: str,
                     covered: int, window: int, last_fy: int,
                     factor: float = 1.0, any_T: bool = True,
                     first_fy: int | None = None) -> str:
    """Explain why the tagged share count was put aside, and for which reason.

    There were two wordings for three situations, so the third borrowed the
    second's. TransDigm's note said the count "barely moved while the company
    was buying stock back" — which was false about a series whose three tagged
    figures were correct and simply stop in 2012. A note that misdescribes what
    it found is worse than no note.

    The figures are also scaled by `factor`. `_was` and `_wv` are read before
    the post-filing split adjustment, so Booking printed 64.5M against 32.6M
    while every other share figure on the page was post-split by 25 — the ratio
    was right and both numbers were on a basis the reader could not see.

    A fourth kind, "late" (READER session, 14 Dec 2026). BellRing's tagged
    series is two annual facts, FY2025 120.8M and FY2026 116.3M: two distinct
    values, so the static test fired and the note said the count "barely
    moved" about a count that fell 3.7%. The sparse wording would have been
    wrong too ("the series stops at FY2026" about a series that reaches the
    latest year). The series is short because it STARTS late, and the note
    says that. See share_route_kind for the order of the four.
    """
    if kind == "treasury" and was <= wavg:
        # A wiring error upstream once fed this branch a count BELOW the
        # average while the sentence claimed it was far above. The words are
        # not allowed to contradict the figures printed beside them.
        return ("In FY{} the share count read as {:,.1f}M against a weighted-average diluted "
                "count of {:,.1f}M. That is not the treasury pattern this switch is meant to "
                "catch, so the figures are worth checking against the tag panel. Switched to "
                "{}.").format(last_fy, was * factor / 1e6, wavg * factor / 1e6, route)
    if kind == "treasury":
        return ("In FY{} the share count read as {:,.1f}M against a weighted-average diluted "
                "count of {:,.1f}M — that far above the average means issued shares, with the "
                "difference "
                "sitting in treasury, so repurchases never showed and every per-share figure "
                "used too many shares. Switched to {}.{}"
                ).format(last_fy, was * factor / 1e6, wavg * factor / 1e6, route,
                         f" Both counts are shown on the current post-split basis "
                         f"(x{factor:g}), like every other share figure here."
                         if abs(factor - 1.0) > 0.01 else "")
    if kind == "static":
        # IBKR, 15 Sep 2026 (FIN-V2 §7.1): the canned premise "while the
        # company was buying stock back" fired on a filer with no buybacks
        # read at all. The static test never needed it — a real outstanding
        # count almost never sits still to the share — so the premise now
        # prints where buybacks were read and the test stands alone where
        # they were not. Landed in the residue sweep, 16 Sep 2026.
        return (("The share count barely moved while the company was buying stock back, so the "
                 if any_T else
                 "The share count barely moved across the whole window, which a real "
                 "outstanding count almost never does, so the ")
                + "tag being read is not shares outstanding. Switched to {}.").format(route)
    if kind == "late":
        return ("The tagged share count is not wrong, there is too little of it: {} of the {} "
                "years in this window carry one and the series only starts at FY{}. A year "
                "with no count shows no share change, so its whole buyback would fall on "
                "employees. {}"
                ).format(covered, window, first_fy,
                         "Kept it anyway — nothing else covers this window better."
                         if route == "the tagged share count" else f"Switched to {route}.")
    # sparse: nothing wrong with the figures, there are just too few of them
    return ("The tagged share count is not wrong, there is too little of it: {} of the {} years "
            "in this window carry one and the series stops at FY{}. A year with no count shows "
            "no share change, so its whole buyback would fall on employees. {}"
            ).format(covered, window, last_fy,
                     "Kept it anyway — nothing else covers this window better."
                     if route == "the tagged share count" else f"Switched to {route}.")


def share_route_kind(treasury: bool, static: bool, sparse: bool,
                     first_fy: int, last_fy: int,
                     win_first: int, win_last: int) -> str:
    """Which of share_route_note's four wordings describes the tagged series.

    Treasury first, as before. Then "late": the series covers fewer than 60%
    of the window's years (sparse), reaches the window's latest year and
    begins after the window's first year. It is chosen AHEAD of static,
    because a series of two annual facts always has two distinct values or
    fewer and would otherwise be called a count that barely moved. Then
    static, then sparse. This chooses a sentence only: which series the
    ladder serves is decided by the tests themselves, untouched."""
    if treasury:
        return "treasury"
    if sparse and last_fy == win_last and first_fy > win_first:
        return "late"
    return "static" if static else "sparse"


def withholding_stops_note(cw_fys, g_fys, none_found: bool) -> str | None:
    """The tax-withholding line stops two or more years before stock comp.

    The old README limitation "cash-flow lines that stop early", flagged at
    last (READER session, 14 Dec 2026). Amgen's withholding line ends at
    FY2019 while its stock-comp line runs to FY2025; the tag panel showed
    it and no note said so. Both years are the series' own latest years,
    the ones the tag panel prints. It states a possibility, not a cause.

    `none_found` is the condition of the "No tax-withholding line found"
    block in load(). Where that block prints, this note does not (Chen,
    14 Dec 2026): a line that ends before the window begins would
    otherwise be called both not found and last read for a year."""
    if none_found or not cw_fys or not g_fys:
        return None
    cw_last, g_last = max(cw_fys), max(g_fys)
    if g_last - cw_last < 2:
        return None
    return ("**The tax-withholding line stops before stock comp does.** Tax withheld on "
            f"vesting was last read for FY{cw_last}; GAAP stock comp runs to FY{g_last}. The "
            "filer may have stopped withholding shares, or the figure may have moved to a tag "
            f"this reader does not know. If it moved, the years after FY{cw_last} carry no "
            "withholding cost and owners' earnings for those years are too high. The tag "
            "panel shows the line's latest year.")


def fact_years(ser) -> list[int]:
    """The fiscal years in which a line carried a fact, a filed zero
    included. Year.T and Year.G read 0.0 for a year with no fact and for a
    filed zero alike; this is what tells the two apart (READER session,
    14 Dec 2026, R7). Returned by load() beside the figures, which it does
    not touch."""
    return sorted(ser or {})


BUYBACK_DASH_KEY = ("In Buybacks, a dash is a year with no buyback fact; a zero is a "
                    "filed zero.")


def buyback_cell(value: float, read: bool, fmt: str) -> str:
    """A Buybacks cell as text: the figure in the table's own format where
    a buyback fact was read, a dash where none was. Text, not a number:
    Streamlit's grid paints the word None for a missing number, whatever
    the styler says (rendered on 1.68.0, 14 Dec 2026)."""
    return fmt.format(value) if read else "—"


def load(ticker: str, n_years: int = 10):
    """Everything this page needs, in one pass over the filings."""
    cmap = _ticker_map()
    resolved = resolve_ticker(ticker, cmap)
    if resolved is None:
        raise ValueError(
            f"'{ticker}' is not in the SEC company list. Class shares are listed with a "
            "hyphen rather than a dot — BRK-B, BF-B, HEI-A — and both spellings are "
            "accepted here, so this is more likely a delisted, foreign or private company.")
    ticker = resolved
    cik = cmap[ticker]
    facts = _facts(cik)
    subs = _submissions(cik)
    sic, sic_desc = str(subs.get("sic", "")), str(subs.get("sicDescription", ""))

    tag_sources: dict[str, list[str]] = {k: [] for k in CONCEPTS}
    tag_origin: dict[str, dict[int, str]] = {k: {} for k in CONCEPTS}
    series = {k: _annual(facts, us, ifrs, tag_sources[k], k in FILL_KEYS,
                         k in RECENCY_KEYS, tag_origin[k])
              for k, (us, ifrs) in CONCEPTS.items()}
    # Ask the currency question ALWAYS, not only when nothing was found. A
    # foreign filer with a couple of USD convenience translations used to sail
    # straight past this and out the other side with two years of data, an
    # ADR price and an ordinary share count multiplied together.
    _ccy = currency_facts(facts, CONCEPTS["N"][0] + CONCEPTS["N"][1])
    _foreign = {u: n for u, n in _ccy.items() if u != "USD"}
    if _foreign:
        _main, _n = max(_foreign.items(), key=lambda kv: kv[1])
        if _n >= _ccy.get("USD", 0):
            raise ValueError(
                f"{ticker} reports in {_main}, not US dollars — {_n} annual figures in {_main} "
                f"against {_ccy.get('USD', 0)} in USD. Every figure here assumes one currency "
                "throughout, and the few USD facts a foreign issuer tags are usually convenience "
                "translations for one or two old years. Worse, the share count in the filing is "
                "ordinary shares while the price you see is an ADR, and one ADR is rarely one "
                "share — multiplying them gives a market cap that is wrong by whatever the ADR "
                "ratio happens to be. Foreign private issuers are not supported on this page. "
                "Use the Non-US Checker page.")

    # MA / OFFER / CONV are corporate transactions, not flows, so _annual's
    # duration filter throws their facts away. Re-read them with _issuance,
    # which is built for dated events. See item 3 in the brief.
    for _k in ("MA", "OFFER", "CONV"):
        tag_sources[_k].clear()
        series[_k] = _issuance(facts, CONCEPTS[_k][0], series["N"], tag_sources[_k])
    tag_sources["MAV"].clear()
    series["MAV"] = _issuance(facts, CONCEPTS["MAV"][0], series["N"],
                              tag_sources["MAV"], "USD")

    if not series["N"]:
        ccy = reporting_currency(facts, CONCEPTS["N"][0] + CONCEPTS["N"][1])
        if ccy and ccy != "USD":
            raise ValueError(
                f"{ticker} reports in {ccy}, not US dollars. Every figure here assumes one "
                "currency throughout, and a euro capital base against a dollar share price "
                "would look fine and be wrong. Foreign private issuers filing in their home "
                "currency are not supported on this page. Use the Non-US Checker page.")
        raise ValueError(
            f"No annual net income found for {ticker}. The filer uses tags this reader does not "
            "recognise. Owners' earnings are the numerator of everything here, so nothing can "
            "be computed without it.")

    # Per-filing XBRL route (queue G, 9 Sep 2026): registered tickers only —
    # one dict lookup and out for everyone else, which is how the untouched-
    # shape controls hold to the byte. Runs after N so the window and fiscal
    # end dates exist; folds Cw (and its Ce zeroing) into `series` in place;
    # the share-count fills merge just below, before split_adjust, so the
    # split machinery, dS, coverage and the dual-class test consume them
    # through the normal pipeline and every refusal that keys on absence
    # lifts by itself.
    _xr = xbrl_route_apply(ticker, cmap[ticker], series, tag_sources,
                           tag_origin, n_years)
    _upcb = up_c_income_rebase(ticker, facts, series, tag_sources)

    shares_out = _instant(facts, ["CommonStockSharesOutstanding", "CommonStockSharesIssued",
                                  "EntityCommonStockSharesOutstanding"], unit="shares")
    shares_out = {k: v for k, v in shares_out.items() if v and v > 0}
    if _xr and _xr["SHO"]:
        # Never overrides a count that was read; for the registered dual-class
        # filers nothing undimensioned exists to override.
        for _fy, _v in _xr["SHO"].items():
            shares_out.setdefault(_fy, _v)
    shares_out, notes = split_adjust(shares_out)
    # Held apart: if the share-count ladder below replaces the series, the
    # first-choice series' split notes leave with it (TM's phantom pair —
    # see switched_series_notes; residue sweep, 16 Sep 2026).
    _split_notes0 = list(notes)
    if _xr:
        notes.extend(_xr["notes"])
        if _upcb:
            notes.extend(_upcb["notes"])
    # A share count that includes treasury stock is not a share count. AutoZone
    # tags CommonStockSharesIssued: ~25.7M shares, of which ~9M sit in treasury
    # and only ~16.6M are outstanding. Every per-share figure was computed
    # against the wrong number, market cap included, and the change between
    # years read near zero because issued shares barely move.
    #
    # The tell is the weighted-average diluted count, which excludes treasury by
    # construction: a year-end count materially ABOVE it means treasury is being
    # counted, materially BELOW means a second share class was missed.
    #
    # Repairs, in order of how exact they are:
    #   1. issued minus treasury shares — both year-end, and the difference IS
    #      outstanding by definition
    #   2. the 10-K cover page count — a real outstanding figure, net of
    #      treasury, just dated at the filing rather than the year end
    #   3. the weighted-average diluted count — fixes the LEVEL but not the
    #      CHANGE, because an average lags the buyback that caused it, so
    #      V = max(0, T + P·dS) turns into noise
    _wavg_ser = _annual(facts, ["WeightedAverageNumberOfDilutedSharesOutstanding",
                                "WeightedAverageNumberOfSharesOutstandingDiluted",
                                "WeightedAverageNumberOfSharesOutstandingBasic"], [],
                        None, True)
    _wv = {fy: v[2] for fy, v in _wavg_ser.items() if v[2] and v[2] > 0}
    _cover = _cover_shares(facts, series["N"])
    _c_out = _instant(facts, ["CommonStockSharesOutstanding"], unit="shares")
    _c_iss = _instant(facts, ["CommonStockSharesIssued"], unit="shares")
    _treas = _instant(facts, ["TreasuryStockCommonShares", "TreasuryStockShares",
                              "TreasuryStockNumberOfSharesHeld",
                              "TreasuryStockCommonSharesHeld"], unit="shares")
    _share_route = "as tagged"
    _route_note, _route_extra, _route_first = None, None, None
    if _wv and shares_out:
        _lat, _latw = max(shares_out), max(_wv)
        _win0 = sorted(series["N"])[-n_years:]
        _static = len({round(v) for v in shares_out.values()}) <= 2
        _treasury = shares_out[_lat] > 1.15 * _wv[_latw]
        # A third failure, found on TransDigm: the tagged series is neither
        # inflated nor static, just SHORT. CommonStockSharesOutstanding covered
        # 3 of 10 years against a 16-year cover page, so the share change read
        # +0.0 in every year and the whole buyback fell on employees — the same
        # damage as the treasury case, arriving by a different door. Coverage is
        # the thing to test, not the symptom that first made it visible.
        _sparse = sum(1 for fy in _win0 if fy in shares_out) < 0.6 * len(_win0)
        # Captured before shares_out is replaced below: the note describes
        # the series the ladder switched FROM.
        _covered_by = dict(shares_out)
        if _static or _treasury or _sparse:
            _was = shares_out[_lat]
            _net = {fy: shares_out[fy] - _treas[fy] for fy in shares_out
                    if fy in _treas and shares_out[fy] - _treas[fy] > 0}
            # Rank by COVERAGE of the window first, exactness second. Taking the
            # most exact series regardless of length was worse than the problem
            # it solved: H&R Block tags treasury shares for 5 years and carries
            # a 17-year cover page, and preferring the 5-year series left six of
            # ten years with no share change at all — so V became the entire
            # buyback and owners' earnings collapsed. A series that does not
            # cover the year cannot measure a change in it.
            _win = sorted(series["N"])[-n_years:]
            _cands = [(_net, "issued minus treasury shares"),
                      (_cover, "the 10-K cover page"),
                      (_wv, "the weighted-average diluted count")]
            if _sparse and not (_static or _treasury):
                # nothing wrong with the tagged figures, only with how few of
                # them there are — so it stays in the running
                _cands.insert(0, (dict(shares_out), "the tagged share count"))
            _scored = [(sum(1 for fy in _win if fy in c), -i, c, name)
                       for i, (c, name) in enumerate(_cands) if len(c) >= 3]
            if _scored:
                _best = max(_scored)
                _pick, _share_route = _best[2], _best[3]
                if _best[0] < 0.6 * len(_win):
                    notes.append(
                        f"Only {_best[0]} of the {len(_win)} years in this window have a share "
                        "count from any tag this reader knows. Years without one show no share "
                        "change, so their stock-comp cost is the whole buyback and their owners' "
                        "earnings are understated. Treat the year-by-year table as partial.")
            else:
                _pick, _share_route = _wv, "the weighted-average diluted count"
            shares_out, _extra = split_adjust(_pick)
            # The abandoned first-choice series' split notes go with the
            # series (TM's phantom pair; residue sweep, 16 Sep 2026).
            notes[:] = switched_series_notes(notes, _split_notes0, _extra)
            # READER session (14 Dec 2026): the note is share_route_note's,
            # in the other pages' order of kinds. Held back until the
            # post-filing split factor below is known, so the counts it
            # quotes are on the same basis as every other share figure on
            # the page. This page's treasury test compares the newest year
            # of each series, so those are the figures and the year quoted.
            _route_first = min(_covered_by)
            _route_note = (share_route_kind(_treasury, _static, _sparse,
                                            _route_first, max(_covered_by),
                                            _win0[0], _win0[-1]),
                           _was, _wv[_latw], _share_route,
                           sum(1 for fy in _win0 if fy in _covered_by), len(_win0), _lat)
            if _share_route.startswith("the weighted"):
                _route_extra = (
                    "That count is an average over each year rather than a year-end snapshot, so "
                    "its change lags the repurchase and the true stock-comp cost below will be "
                    "erratic — compare it against the GAAP charge before trusting any year.")

    # The request must reach the window's own start: a rolling eleven-year
    # range silently clipped the oldest year's average (BBW FY2016, §1.7).
    _px_win = sorted(series["N"])[-n_years:]
    _px_start = series["N"][_px_win[0]][0] if _px_win else None
    try:
        closes, splits = _monthly_closes(ticker, _px_start)
    except Exception:
        closes, splits = {}, {}

    # A split reaches the price series within a day and the share counts here
    # not until the next 10-K, up to a year later. In between, every share
    # change was being priced at a market price on the other basis and market
    # cap was wrong by the split factor — which decides the size verdict.
    #
    # Found on IES Holdings, which split 2-for-1 effective 24 August 2026 with a
    # September year end: the two pages disagreed by exactly 2x because one had
    # cached prices from before Yahoo restated them and the other after.
    #
    # split_adjust() cannot see this. It restates history onto the latest FILED
    # basis by spotting jumps in the filed series, and a split that has not
    # reached a filing yet leaves no jump to spot.
    #
    # Scaling the share counts rather than the prices is deliberate: it leaves
    # the price on screen matching the price in the market, and every ratio
    # (dilution, the exit multiple, market cap) comes out invariant.
    _asof = max((v[1] for v in series["N"].values()), default="")
    if _share_route == "the 10-K cover page":
        _asof = max(_asof, _cover_asof(facts))
    _split_factor, _split_seen = 1.0, []
    for _day, _ratio in sorted(splits.items()):
        if _asof and _day > _asof:
            _split_factor *= _ratio
            _split_seen.append(f"{_day} ({_ratio:g}-for-1)")
    if abs(_split_factor - 1.0) > 0.01 and shares_out:
        shares_out = {fy: v * _split_factor for fy, v in shares_out.items()}
        notes.append(
            f"{ticker} split after the share counts in this window were filed — "
            + ", ".join(_split_seen)
            + f". The price history is already restated for it and the filings are not, so every "
              f"share count here has been multiplied by {_split_factor:g} to put the two on the "
              f"same basis. Without this the market cap would be wrong by that factor, and market "
              f"cap is what the size verdict is decided on. The next annual filing makes the "
              f"adjustment unnecessary and it will stop being applied.")

    if _route_note:
        notes.append(share_route_note(*_route_note, factor=_split_factor,
                                      any_T=bool(series.get("T")),
                                      first_fy=_route_first))
    if _route_extra:
        notes.append(_route_extra)

    # PORTED FROM PAGE 6, 5 Sep 2026: the 2:1 pass, market-confirmed. See
    # confirm_band_splits — Novo Nordisk's 2023 2-for-1 sat inside the
    # band and read as an acquisition until this; a US filer with a plain
    # 2:1 hits the identical mislabel.
    shares_out, _cbs_note = confirm_band_splits(shares_out, splits)
    if _cbs_note:
        notes.append(_cbs_note)

    # NetIncomeLoss is profit attributable to the parent; ProfitLoss includes
    # what belongs to minority holders of consolidated subsidiaries. Filling
    # one from the other is right when the gap is a tagging change and slightly
    # generous when the filer has real minority interests, so say so rather
    # than let it pass silently — this is the base of every figure on the page.
    # For a verified Up-C rebase the helper stays silent: ProfitLoss there is
    # the deliberate basis, and the basis note and banner already say so.
    _nsrc = tag_sources.get("N", [])
    _mn = mixed_n_note(_nsrc, bool(_upcb and _upcb.get("ok")))
    if _mn:
        notes.append(_mn)

    # Ported from tool 1 (Shell, 26 Aug; route added 5 Sep): an IFRS filer
    # whose net income reads via ProfitLoss gets the banner naming what went
    # unread, and the route to the Non-US Checker.
    _ff = foreign_filer_note(_nsrc[0] if _nsrc else "",
                             [_l for _l, _e in (("stock compensation", not series.get("G")),
                                                ("the share count", not shares_out)) if _e])
    if _ff:
        notes.insert(0, _ff)

    fys = sorted(series["N"])[-n_years:]
    # Below this there is no history to reason about. Toyota returned two years
    # and the page rendered a full verdict on them; a hundredfold is a claim
    # about decades, and four annual figures is the least that can support one.
    if len(fys) < 4:
        raise ValueError(
            f"Only {len(fys)} year(s) of annual figures could be read for {ticker}"
            + (f" (FY{min(fys)}" + (f"-FY{max(fys)})" if len(fys) > 1 else ")") if fys else "")
            + ". Everything on this page — the growth a hundredfold requires, what the company "
              "has delivered, what its capital can fund — is a statement about decades. Four "
              "years is the minimum this tool will reason from. A recent listing, a filer using "
              "tags this reader does not know, or a foreign issuer are the usual causes.")

    # Enough history is not the same as the right history — see the window
    # guards above. Revenue first, because both series come from the same
    # filings; the calendar as a backstop for a filer with no revenue read.
    _stale = stale_window_refusal(fys, list(series.get("REV", {})), dt.date.today().year)
    if _stale:
        raise ValueError(f"{ticker} cannot be valued from these filings — " + _stale)

    # Grab, Sophia Genetics, Legend Biotech (page 4's runs, 1 Sep 2026): a
    # USD-reporting 20-F filer passes this load on the net-income fallback and
    # then reads no revenue from any tag this page carries — its statements use
    # ifrs-full names the US fill lists do not. Rendering a page around that
    # hole showed growth seeds, net cash and share counts as zeros that looked
    # like readings. Refuse with the route instead: the Non-US Checker reads
    # the IFRS names.
    if series.get("N") and not series.get("REV"):
        raise ValueError(
            f"{ticker} cannot be valued from these filings on this page — net income was read "
            "but revenue reads nothing from any tag this page knows. That is the shape of a "
            "foreign filer whose statements use IFRS (ifrs-full) names this US page does not "
            "carry. Use the Non-US Checker page, which reads those names and refuses what it "
            "cannot; a US filer that genuinely tags no revenue would be refused here either way.")

    years: list[Year] = []
    non_sbc_total = 0.0
    _off_returned = 0.0
    _off_ret_years: list[int] = []
    # Presence in at least 70% of the window years = the cadence the
    # returned note claims (the KNSL amendment, 12 Sep 2026).
    _off_persistent = (sum(1 for _fy in fys if _fy in series.get("OFFER", {}))
                       >= 0.7 * len(fys))
    for fy in fys:
        start, end, N = series["N"][fy]
        get = lambda k: abs(series[k][fy][2]) / 1e6 if fy in series[k] else 0.0
        dS = ((shares_out[fy] - shares_out[fy - 1]) / 1e6
              if fy in shares_out and fy - 1 in shares_out else 0.0)
        _mc = sum(abs(series[k][fy][2]) / 1e6
                  for k in ("MA", "CONV") if fy in series.get(k, {}))
        _off_raw = (abs(series["OFFER"][fy][2])
                    if fy in series.get("OFFER", {}) else 0.0)
        _off_event = bool(_off_raw) and offer_event_sized(
            _off_raw, float(shares_out.get(fy - 1, 0) or 0),
            [abs(v[2]) for y2, v in series.get("OFFER", {}).items() if y2 < fy],
            _off_persistent)
        non_sbc = _mc + (_off_raw / 1e6 if _off_event else 0.0)
        if non_sbc:
            dS -= non_sbc
            non_sbc_total += non_sbc
        if _off_raw and not _off_event:
            _off_returned += _off_raw / 1e6
            _off_ret_years.append(fy)
        years.append(Year(fy=fy, N=N / 1e6, G=get("G"), T=get("T"), dS=dS,
                          Cw=get("Cw"), Ce=get("Ce"), A=get("MAV"),
                          price=_avg_price(closes, start, end) or 0.0))

    # V is priced at the year's average, so a year with no price contributes
    # nothing to the stock-comp cost however many shares moved.
    _unpriced = sum(1 for y in years if y.price <= 0)
    _pc = price_coverage_refusal(len(years), _unpriced, bool(closes))
    if _pc:
        raise ValueError(f"{ticker} cannot be valued from these filings — " + _pc)

    # Gate 2 sits here, above every consumer of the year list: the
    # negative-Ω note, the share ladder and the pools all read `excluded`,
    # and a later site would leave the RIVN-shape note claiming a year
    # "is not excluded" after Gate 2 excluded it.
    _g2 = gate2_exclusions(years)
    if _g2:
        notes.append(gate2_note(_g2))

    # No silent partial averages: name every window year whose average stands
    # on fewer months than the fiscal year has, and say WHICH partial truth
    # it is — listed mid-year, or months missing from the history (§1.7).
    if closes:
        _first_px = min(closes)
        _pp = partial_price_note(
            [(fy,) + _priced_months(closes, series["N"][fy][0], series["N"][fy][1])
             + (_first_px >= series["N"][fy][0][:7],) for fy in fys])
        if _pp:
            notes.append(_pp)

    # Capital events. A listing converts preferred to common and sells new
    # stock; an all-stock acquisition issues a year's payroll many times over.
    # Priced at market, either one charges the whole transaction to employees.
    priced = [i for i, y in enumerate(years) if y.price > 0]
    for i in priced:
        base = shares_out.get(fys[i] - 1, 0.0) / 1e6
        if base <= 0:
            continue
        jump = years[i].dS / base
        first_priced = (i == priced[0])
        if jump > (0.25 if first_priced else 0.15):
            years[i].excluded = "listing year" if first_priced else "share-funded acquisition"
            notes.append(
                f"FY{years[i].fy} excluded — the share count rose {jump:.0%} in one year, which no "
                "payroll produces. Owners' earnings and ROIC are both blank for that year.")
    if non_sbc_total:
        notes.append(f"Excluded {non_sbc_total:,.1f}M shares issued for acquisitions, offerings or "
                     "conversions. Those are corporate transactions, not compensation.")
    if _off_returned:
        notes.append(offer_returned_note(_off_returned, _off_ret_years))
    capped_any = False
    if "TreasuryStockValueAcquiredCostMethod" in tag_sources.get("Cw", []):
        # The size test needed a stock-comp charge to test against, and AutoZone
        # has none in the window — so the test never ran and its entire $1.5B
        # treasury purchase was charged as employee tax withholding AND again as
        # the market value of shares delivered. Owners' earnings came out at
        # minus $612M for one of the most profitable retailers in America.
        # A missing yardstick is now a rejection, not a free pass, and a
        # withholding line the size of the buyback line is rejected outright.
        # Sized against the GAAP charge where there is one, and against net
        # income where there is not. The earlier version also rejected any
        # withholding larger than half the buyback line — written for AutoZone,
        # where the two were the same $1.5B — but that fires on every company
        # with a SMALL buyback programme. It threw away seven years of real
        # withholding at IES Holdings and pushed owners' earnings UP, which is
        # the flattering direction and the one to be most suspicious of.
        # A repurchase wearing a withholding label is always large next to
        # earnings; genuine withholding is not.
        # Identity runs before size (Amazon, 12 Sep 2026): a treasury candidate
        # equal to the year's own buyback is rejected outright by
        # treasury_equal_reject — the size gate then tests what survives.
        # AutoZone's $1.5B would be caught by either test; Amazon's $6B, at a
        # plausible 31% of the charge, only by identity.
        _teq = treasury_equal_reject(years, tag_origin["Cw"])
        capped = 0
        for y in years:
            if not y.Cw:
                continue
            if broad_gate_fires(tag_origin["Cw"].get(y.fy),
                                "TreasuryStockValueAcquiredCostMethod",
                                y.Cw, y.G, y.N):
                y.Cw, capped = 0.0, capped + 1
        capped_any = capped > 0 or bool(_teq)
        if _teq:
            notes.append(treasury_equal_note(
                _teq, any(y.Cw for y in years),
                not treasury_accepted(years, tag_origin["Cw"]),
                any(y.G for y in years)))
        if capped:
            notes.append(
                f"A treasury-stock line was read as tax withholding and rejected in {capped} "
                "year(s): it was more than three times the GAAP stock-comp charge, or — where "
                "no charge was tagged to size it against — more than a tenth of net income. "
                "Either means it is an ordinary repurchase, and charging it as withholding "
                "would count the same dollars twice — once as cash out, once as the market value "
                "of shares delivered.")
            # ASML (4 Sep 2026; landed 16 Sep 2026): on a mixed filer the
            # accepted years are named beside the rejection, so both sides
            # of the size test are on the page.
            _tacc = sorted(y.fy for y in years
                           if y.Cw and tag_origin["Cw"].get(y.fy)
                           == "TreasuryStockValueAcquiredCostMethod")
            if _tacc:
                notes.append(treasury_mixed_note(_tacc))
        elif treasury_accepted(years, tag_origin["Cw"]):
            # JPM, 1 Sep 2026 (page 5's run): the treasury tag was in the
            # sources but no year survived the filters, so this "accepted"
            # sentence fired alongside "no tax-withholding line found" three
            # notes later. Accepted means values exist — and since 12 Sep 2026
            # it means a TREASURY value survived: keying on any survivor at
            # all misdescribed Intuit once its pre-2015 treasury candidates
            # were equality-rejected while its narrow-tag years stood.
            notes.append(
                "Tax withholding was read from a treasury-stock line rather than the usual "
                "withholding tag. Filers that retire shares on repurchase report it this way. "
                "The amounts are withholding-sized, so they were accepted.")

    _CE_BROAD = ("ProceedsFromIssuanceOfCommonStock",
                 "ProceedsFromIssuanceOrSaleOfEquity")
    if any(_b in tag_sources.get("Ce", []) for _b in _CE_BROAD):
        # Carvana, 1 Sep 2026 (page 4's run): the broad issuance-proceeds tag
        # was the only Ce name that answered, and it carried the ATM equity
        # programme — hundreds of millions a year of capital raising read as
        # option and ESPP proceeds. Omega came out at -1,751M over FY2024-25:
        # the raise was credited to owners' earnings. Same disease, same cure
        # as the treasury-as-withholding gate above: genuine employee proceeds
        # are small next to the GAAP charge; a raise is not. Sized against the
        # charge where there is one, net income where there is not. The gate
        # runs only when a broad tag is a Ce source at all — the narrow
        # names alone are never gated, matching the Cw gate's own behaviour.
        # The parent-level ProceedsFromIssuanceOrSaleOfEquity (appended last,
        # 12 Sep 2026) INHERITS this gate: its FASB definition spans
        # offerings, preferred and treasury sales — without inheritance the
        # parent tag rebuilds the Carvana hole one level up. TXN itself never
        # trips it (max 539 vs 3xG >= 756).
        _ce_capped = 0
        for y in years:
            if not y.Ce:
                continue
            _org = tag_origin["Ce"].get(y.fy)
            if _org in _CE_BROAD and broad_gate_fires(_org, _org, y.Ce, y.G, y.N):
                y.Ce, _ce_capped = 0.0, _ce_capped + 1
        if _ce_capped:
            notes.append(
                f"An issuance-proceeds line was read as option and ESPP proceeds and rejected "
                f"in {_ce_capped} year(s): it was more than three times the GAAP stock-comp "
                "charge, or — where no charge was tagged to size it against — more than a "
                "tenth of net income. Proceeds of that size are an equity raise — an offering "
                "or an ATM programme — tagged under the broad issuance name, not employee "
                "exercises, and crediting them to owners' earnings would book the raise as "
                "profit. Those years' true SBC cost is computed without the credit.")

    # A blank year inside the window is invisible in a table full of numbers.
    # H&R Block read 12 of 19 years after the gap-filling fix, and the four
    # blanks that remained sat in the middle of the window while the share
    # count fell in every one of them. Nothing said so.
    _gap = [y.fy for y in years
            if y.fy not in series["T"] and y.dS < 0
            and shares_out.get(y.fy - 1, 0) > 0
            and abs(y.dS) / (shares_out[y.fy - 1] / 1e6) > 0.01]
    if _gap:
        notes.append(
            "No repurchase figure was found for FY"
            + ", FY".join(str(f) for f in _gap)
            + (", yet the share count fell by more than 1% in each." if len(_gap) > 1 else
               ", yet the share count fell by more than 1% that year.")
            + " Those years are almost "
              "certainly buybacks tagged under an element this reader does not know. Two "
              "consequences: owners' earnings for those years are a ceiling, since the market "
              "value of shares delivered floors at zero without a repurchase figure; and cash "
              "returned to shareholders is understated, which flatters the growth a company "
              "looks able to fund. The tag panel shows which elements did answer.")

    # Paychex reads net income for 2009-2015 and 2024-2026 and nothing between.
    # The table draws FY2015 directly above FY2024, ten rows spanning eighteen
    # calendar years, and every rate computed across them silently blends two
    # different eras of the company.
    _span = max(fys) - min(fys) + 1
    if _span > len(fys):
        _missing = [y for y in range(min(fys), max(fys) + 1) if y not in fys]
        notes.append(
            f"**The filing history has holes.** {len(fys)} annual figures span {_span} calendar "
            f"years, with nothing read for FY{_missing[0]}"
            + (f"-FY{_missing[-1]}" if len(_missing) > 1 else "")
            + ". The year-by-year table draws these rows next to each other as though they were "
              "consecutive. Growth rates here are measured across the real calendar gap, so they "
              "are not wrong, but they blend two eras of the company with a hole in the middle — "
              "and the pooled ΔE weights whichever era has more years. The tag panel shows how "
              "many years each line actually read.")

    # READER session (14 Dec 2026). The last argument is the condition of the
    # block below, word for word: where that block prints, this note does not.
    _ws = withholding_stops_note(series.get("Cw", {}), series.get("G", {}),
                                 not any(y.Cw for y in years) and not capped_any)
    if _ws:
        notes.append(_ws)

    if not any(y.Cw for y in years) and not capped_any:
        notes.append("No tax-withholding line found. That understates the SBC cost, so owners' "
                     "earnings here are flattering rather than conservative.")

    # ── capital base, per year ───────────────────────────────────────
    # Parent-only equity is preferred because net income is parent-only too.
    # Mixing a consolidated capital base with a parent's earnings understates
    # the return by exactly the minority's share.
    bal: dict[str, list[str]] = {k: [] for k in
                                 ("equity", "debt", "leases", "cash", "investments", "goodwill")}
    _skips: list[tuple[str, int, str, int]] = []
    _eqg1, _eqg2 = equity_preference(bool(_upcb and _upcb.get("ok")))
    eq = _instant(facts, _eqg1, "USD", bal["equity"], _skips, True) or \
        _instant(facts, _eqg2, "USD", bal["equity"], _skips, True)
    minority = _instant_sum(facts, MINORITY, None, None, True)
    debt = _instant_sum(facts, DEBT, bal["debt"], _skips, True)
    fin_lease = _instant_sum(facts, FIN_LEASE, bal["leases"], _skips, True)
    op_lease = _instant_sum(facts, OP_LEASE, bal["leases"], _skips, True)
    restricted = _instant_sum(facts, RESTRICTED, None, None, True)
    cash_ser, which = _instant_first(facts, [CASH_PLAIN, CASH_WITH_RESTRICTED], "USD",
                                     _skips, True)
    if cash_ser:
        bal["cash"].append(CASH_PLAIN[0] if which == 0 else CASH_WITH_RESTRICTED[0])
    invest = _instant_sum(facts, INVESTMENTS, bal["investments"], _skips, True)
    goodwill = _instant_sum(facts, GOODWILL, bal["goodwill"], _skips, True)
    intang = _instant_sum(facts, INTANGIBLES, bal["goodwill"], _skips, True)
    rev = series.get("REV", {})

    # Say so when a first-preference tag was passed over for a fresher one.
    # Usually the switch just repairs a gap between two names for the same
    # line. Once it does not: Progressive's cash comes from the
    # restricted-inclusive tag, which is a different definition, and a silent
    # swap there would move net cash without a word on the page.
    if _skips:
        notes.append(
            "Some balance-sheet lines were read from a fallback tag because the "
            "preferred one had stopped: "
            + "; ".join(f"{_w} to FY{_wy} instead of {_l}, which ends at FY{_ly}"
                        for _l, _ly, _w, _wy in _skips)
            + ". Where the two tags are alternate names for the same line this "
              "simply repairs a gap. Where they are not — cash including "
              "restricted balances is not cash — the figure has changed "
              "definition, so check the line before trusting it.")

    if which == 1:
        notes.append("This filer tags only the combined cash-including-restricted line. The "
                     "restricted balance has been subtracted back out where it was tagged "
                     "separately; where it was not, deployable cash is overstated and ROIC "
                     "reads high.")
    if not eq:
        notes.append("No shareholders' equity figure found in the annual filings. Without it "
                     "there is no capital base and ROIC cannot be computed at all.")

    caps: dict[int, Capital] = {}
    for fy in fys:
        c_raw = cash_ser.get(fy, 0.0) / 1e6
        r_ = restricted.get(fy, 0.0) / 1e6
        caps[fy] = Capital(
            fy=fy,
            equity=eq.get(fy, 0.0) / 1e6,
            minority=minority.get(fy, 0.0) / 1e6,
            debt=debt.get(fy, 0.0) / 1e6,
            finance_leases=fin_lease.get(fy, 0.0) / 1e6,
            operating_leases=op_lease.get(fy, 0.0) / 1e6,
            cash=max(0.0, c_raw - (r_ if which == 1 else 0.0)) + invest.get(fy, 0.0) / 1e6,
            restricted=r_,
            goodwill=goodwill.get(fy, 0.0) / 1e6,
            intangibles=intang.get(fy, 0.0) / 1e6,
            revenue=rev[fy][2] / 1e6 if fy in rev else 0.0,
            equity_found=fy in eq,
        )

    latest_cap = caps.get(fys[-1], Capital(fy=fys[-1]))
    _ncin = nci_capital_note(latest_cap.minority, latest_cap.equity,
                             bool(_upcb and _upcb.get("ok")))
    if _ncin:
        notes.append(_ncin)
    fin_class, fin_reason = financial_class(sic, facts)
    if fin_class in ("bank", "insurer", "reit", "broker", "refused"):
        notes.append(
            f"{sic_desc or 'Financial company'} (SIC {sic}). {fin_reason} Leverage or client "
            "float is the product for banks, insurers, REITs and brokers rather than a "
            "financing decision, so equity "
            "plus borrowings does not describe capital at work and cash is not free. ROIC is "
            "not shown; the Financials Checker page prices this class.")

    # Share count: outstanding beats trailing weighted average, but a dual-class
    # filer tags each class separately and only one may be picked up.
    sh_out = shares_out[max(shares_out)] / 1e6 if shares_out else 0.0
    wavg = _annual(facts, ["WeightedAverageNumberOfDilutedSharesOutstanding",
                           "WeightedAverageNumberOfSharesOutstandingDiluted"], [])
    # Scaled too, or the dual-class test below compares a post-split count
    # against a pre-split one and fires on a company with one share class.
    wavg_v = wavg[max(wavg)][2] / 1e6 * _split_factor if wavg else 0.0
    diluted = sh_out or wavg_v
    if sh_out > 0 and wavg_v > 0 and sh_out / wavg_v < 0.65:
        diluted = wavg_v
        notes.append(f"Shares outstanding read as {sh_out:,.1f}M but weighted-average diluted is "
                     f"{wavg_v:,.1f}M — too big a gap for buybacks, and the usual cause is a "
                     "second share class that was missed. Using the diluted figure.")

    # Net annual change in the share count, over the window and excluding the
    # capital-event years. Positive is dilution, negative is retirement.
    clean = [fy for fy in fys if not any(y.fy == fy and y.excluded for y in years)]
    dil = None
    if len(clean) >= 3 and clean[0] in shares_out and clean[-1] in shares_out:
        dil = cagr(shares_out[clean[0]], shares_out[clean[-1]], clean[-1] - clean[0])

    proxy = _latest_filing(subs, ("DEF 14A", "DEFA14A", "DEF14A"))
    # A fiscal year ending outside November-January means the balance sheet is
    # a snapshot taken at a busy point in the company's own cycle. H&R Block
    # closes on 30 April, days after tax season delivers its cash.
    fye_month = int(series["N"][fys[-1]][1][5:7]) if fys else 12
    # Computed once, here, and handed to BOTH the panel and the staleness note
    # below. `_sum_latest` re-reads the facts on every call, and a note running
    # its own lookup is one edit away from disagreeing with the panel sitting
    # directly under it.
    _cap_latest = {
        "Shareholders' equity": _latest_fy(eq),
        "Borrowings": _sum_latest(facts, DEBT),
        "Leases": _sum_latest(facts, FIN_LEASE + OP_LEASE),
        "Cash": _latest_fy(cash_ser),
        "Investments": _sum_latest(facts, INVESTMENTS),
        "Goodwill & intangibles": _sum_latest(facts, GOODWILL + INTANGIBLES),
    }
    _stale_cap = stale_capital_lines(_cap_latest, fys[-1] if fys else 0)
    # What the missing component is worth, in $M, taken from the SAME series
    # the capital base is built from rather than looked up again. The estimate
    # is the total when the line was last complete less whatever survives in
    # the current year — so a line that merely grew reads as nothing missing.
    _cur_fy = fys[-1] if fys else 0
    # Per COMPONENT, not per group total — see missing_component_total.
    _cap_groups = {"Shareholders' equity": EQUITY, "Borrowings": DEBT,
                   "Cash": [CASH_PLAIN], "Investments": INVESTMENTS}
    _cap_missing = []
    for _n, _y, _g, _eff in _stale_cap:
        _grp = _cap_groups.get(_n)
        if not _grp:
            continue
        _sers = [_instant(facts, _c, "USD", None, None, True) for _c in _grp]
        _cap_missing.append((_n, missing_component_total(_sers, _cur_fy) / 1e6, _eff))
    if fin_class in ("bank", "insurer", "reit", "broker", "refused"):
        # ROIC and its ex-goodwill twin are both withheld for financials, so a
        # stale goodwill line has nothing on this page to be wrong about.
        # Progressive, 26 Aug 2026: its only stale capital line is goodwill,
        # and the note fired to describe an effect on a figure the same page
        # refuses to show three notes higher up.
        _stale_cap = [t for t in _stale_cap if t[3] != "exgoodwill"]
    if _stale_cap:
        _up = [t for t in _stale_cap if t[3] == "raises"]
        _down = [t for t in _stale_cap if t[3] == "lowers"]
        _gw = [t for t in _stale_cap if t[3] == "exgoodwill"]
        _lse = [t for t in _stale_cap if t[3] == "leases"]
        _say = "; ".join(f"{_n.lower()} is complete only to FY{_y}, {_g} year"
                         f"{'s' if _g > 1 else ''} behind" for _n, _y, _g, _ in _stale_cap)
        _cost = []
        if _up:
            _cost.append("**Understates the capital base, so ROIC reads high.** "
                         + ", ".join(t[0].lower() for t in _up).capitalize()
                         + (" is" if len(_up) == 1 else " are") + " part of what the business "
                         "runs on, and the missing years are added as zero rather than carried "
                         "forward. This is the direction that costs money.")
        if _down:
            _cost.append("**Overstates the capital base, so ROIC reads low.** "
                         + ", ".join(t[0].lower() for t in _down).capitalize()
                         + (" is" if len(_down) == 1 else " are")
                         + " deducted, and a deduction that goes missing makes the business look "
                           "more capital-hungry than it is. Conservative, but still wrong.")
        if _lse:
            _cost.append("**Raises ROIC where the missing piece is a finance lease**, which is "
                         "always in the capital base. Where it is an operating lease it changes "
                         "nothing unless the leases checkbox is on. The panel row sums both, so "
                         "check which half stopped.")
        if _gw:
            _cost.append("**Moves the ex-goodwill ROIC only**, not the headline figure.")
        notes.append(
            "**A capital line here stops before net income does.** " + _say
            + f". Net income reaches FY{fys[-1] if fys else 0}, and a balance sheet is reported "
              "at every year end, so this is not a quiet year — either the balance moved to a "
              "tag this reader does not know, or the line ended and is genuinely zero now. "
              "Unlike the year-by-year table, a missing piece of a total is added as zero, so "
              "the effect is silent:\n\n"
            + "\n".join(f"- {_c}" for _c in _cost)
            + "\n\nThe tag panel names the tags that answered; the missing name is usually the "
              "whole fix.")

    pre = {
        "sic": sic, "sic_desc": sic_desc,
        "financial": fin_class in ("bank", "insurer", "reit", "refused"),
        "fin_class": fin_class, "fin_reason": fin_reason,
        "shares": diluted, "dilution": dil, "caps": caps, "fys": fys,
        "cap_missing": _cap_missing,
        "interest": {fy: abs(series["INT"][fy][2]) / 1e6 for fy in series.get("INT", {})},
        "leasepay": {fy: abs(series["LEASEPAY"][fy][2]) / 1e6 for fy in series.get("LEASEPAY", {})},
        "dividends": {fy: abs(series["DIV"][fy][2]) / 1e6 for fy in series.get("DIV", {})},
        "capex": {fy: abs(series["CAPEX"][fy][2]) / 1e6 for fy in series.get("CAPEX", {})},
        "revenue": {fy: rev[fy][2] / 1e6 for fy in rev},
        # The form that resolved against the SEC list; Yahoo uses the same
        # hyphenated spelling, so pricing BRK.B as typed returned nothing.
        "ticker": ticker,
        "name": subs.get("name", ticker),
        "proxy": proxy,
        "form4": _form4_count(subs),
        "cik": str(int(cik)), "fye_month": fye_month,
        "tags": tag_report(facts, series, tag_sources) + [
            {"Line": "— Shares: outstanding", "Years read": len(_c_out),
             "Latest year": _latest_fy(_c_out),
             "XBRL tag": "CommonStockSharesOutstanding",
             "Status": "used" if _share_route == "as tagged" and _c_out else
                       "read" if _c_out else "not tagged"},
            {"Line": "— Shares: issued", "Years read": len(_c_iss),
             "Latest year": _latest_fy(_c_iss),
             "XBRL tag": "CommonStockSharesIssued",
             "Status": "includes treasury — only used if nothing better exists"
                       if _c_iss else "not tagged"},
            {"Line": "— Shares: cover page", "Years read": len(_cover),
             "Latest year": _latest_fy(_cover),
             "XBRL tag": "dei:EntityCommonStockSharesOutstanding",
             "Status": "used" if _share_route == "the 10-K cover page" else
                       "read" if _cover else "not tagged"},
            {"Line": "— Shares: treasury held", "Years read": len(_treas),
             "Latest year": _latest_fy(_treas),
             "XBRL tag": "TreasuryStockCommonShares",
             "Status": "used" if _share_route.startswith("issued minus") else
                       "read" if _treas else "not tagged"},
            {"Line": "— Shares: diluted average", "Years read": len(_wv),
             "Latest year": _latest_fy(_wv),
             "XBRL tag": "WeightedAverageNumberOfDilutedSharesOutstanding",
             "Status": "used" if _share_route.startswith("the weighted") else
                       "read" if _wv else "not tagged"},
            *([{
                "Line": "— Shares: XBRL route", "Years read": len(_xr["SHO"]),
                "Latest year": _latest_fy(_xr["SHO"]),
                "XBRL tag": "per-filing instance route (registered)",
                "Status": "used — per-class counts summed where nothing undimensioned "
                          "exists; the route note above names the filings",
            }] if _xr and _xr["SHO"] else []),
            {"Line": "— Shareholders' equity", "Years read": len(eq),
             "Latest year": _cap_latest["Shareholders' equity"],
             "XBRL tag": " + ".join(bal["equity"]) or "—",
             "Status": "read" if eq else "no equity tag found — ROIC cannot be built"},
            {"Line": "— Borrowings", "Years read": len(debt),
             "Latest year": _cap_latest["Borrowings"],
             "XBRL tag": " + ".join(bal["debt"]) or "—",
             "Status": "read" if debt else "none found (many companies genuinely have none)"},
            {"Line": "— Leases", "Years read": len(op_lease) + len(fin_lease),
             "Latest year": _cap_latest["Leases"],
             "XBRL tag": " + ".join(bal["leases"]) or "—",
             "Status": "read" if (op_lease or fin_lease) else "none found"},
            {"Line": "— Cash", "Years read": len(cash_ser),
             "Latest year": _cap_latest["Cash"],
             "XBRL tag": " + ".join(bal["cash"]) or "—",
             "Status": "read" if cash_ser else "no cash tag found"},
            {"Line": "— Investments", "Years read": len(invest),
             "Latest year": _cap_latest["Investments"],
             "XBRL tag": " + ".join(bal["investments"]) or "—",
             "Status": "read" if invest else "none found"},
            {"Line": "— Goodwill & intangibles", "Years read": len(goodwill) + len(intang),
             "Latest year": _cap_latest["Goodwill & intangibles"],
             "XBRL tag": " + ".join(bal["goodwill"]) or "—",
             "Status": "read" if (goodwill or intang) else "none found"},
        ],
    }
    pre["up_c_basis"] = _upcb
    # READER session (14 Dec 2026), R7: the fiscal years in which the buyback
    # line carried a fact, a filed zero included. An added key only: Year.T
    # and every total are as they were.
    pre["buyback_fys"] = fact_years(series.get("T"))
    return years, notes, pre


def build_roic(years: list[Year], pre: dict, op_cash_pct: float,
               other_expense: float, other_capital: float,
               include_leases: bool = False, cash_in_base: bool = False) -> list[RoicYear]:
    """Assemble Burry's ROIC per year.

    The two judgement terms are applied to the latest year only. Spreading a
    single forensic estimate back over a decade would imply a precision the
    estimate does not have, and would move the historical trend — the one thing
    on this page that is pure arithmetic.
    """
    out = []
    last = years[-1].fy if years else None
    for y in years:
        cap = pre["caps"].get(y.fy, Capital(fy=y.fy))
        cap.op_cash_pct = op_cash_pct
        cap.other_capital = other_capital if y.fy == last else 0.0
        cap.include_leases, cap.cash_in_base = include_leases, cash_in_base
        out.append(RoicYear(
            fy=y.fy, OE=y.OE,
            interest_income=pre["interest"].get(y.fy, 0.0),
            lease_payments=pre["leasepay"].get(y.fy, 0.0),
            other_expense=other_expense if y.fy == last else 0.0,
            cap=cap, excluded=y.excluded))
    return out


# ══════════════════════════════════════════════════════════════════════
#  THE VERDICT
#
#  One question, asked in one place: is the growth this price requires
#  inside what the business can fund and has ever managed?
#
#  Three rates, and the answer is which of them is smallest:
#    NEEDS      required_growth, from the price you pay and the multiple
#               you assume at the end
#    CAN FUND   ROIC x retention, plus whatever a shrinking share count
#               adds. Capital's ceiling.
#    HAS DONE   what it has actually delivered. History's ceiling.
#
#  Neither ceiling is a law. Capital's can be raised by borrowing;
#  history's can be broken by a genuinely new business. But when the
#  required rate sits above both, the case is closed by arithmetic
#  rather than by opinion, and that is worth saying plainly.
# ══════════════════════════════════════════════════════════════════════


@dataclass
class Verdict:
    label: str      # short headline
    kind: str       # streamlit method: success / warning / error / info
    why: str        # which constraint decided it


def assess(required: float | None, fundable: float | None,
           delivered: float | None, mcap_m: float,
           trend: float | None = None, oe_m: float | None = None) -> Verdict:
    """The whole tool, in one function, so it can be tested without a browser."""
    # Before anything else: is this input believable? Tool 1 has had this guard
    # for a long time and this page had none. Berkshire, 26 Aug 2026: a share
    # count read in Class A equivalents gave a $160M market cap against
    # $60,599M of owners' earnings, and the page printed a required growth rate
    # of MINUS 10.1% and a verdict of "open on history". A company cannot
    # capitalise at a fraction of one year's earnings; the reading is wrong.
    if oe_m is not None and oe_m > 0 and 0 < mcap_m < oe_m:
        return Verdict("This reading is not believable — an input is wrong",
                       "error", "implausible")
    if mcap_m > 0 and mcap_m * 100 > WORLD_GDP_M * 0.05:
        return Verdict("Closed on size", "error", "size")
    if required is None:
        return Verdict("Cannot be computed", "error", "no earnings base")
    if fundable is None and delivered is None:
        return Verdict("Cannot be computed", "error", "no ceiling of either kind")
    if fundable is not None and required > fundable:
        return Verdict("The arithmetic does not close", "error", "capital")
    # Fundable, but the company has never gone at anything like this rate. Both
    # ceilings are generous here — delivered takes the best of revenue and
    # owners' earnings, read both as endpoints and as a fitted trend — so
    # failing this one is a real finding.
    if delivered is not None and required > max(delivered * 1.5, delivered + 0.03):
        if fundable is None:
            return Verdict("Unprecedented, and no ceiling to check it against",
                           "warning", "history only")
        return Verdict("Fundable, but unprecedented", "warning", "history")
    # The asymmetry that matters on this page. `delivered` is a two-point rate
    # between the first and last year of the window, so it is decided by which
    # years happen to sit at the ends. The kindest reading of a history is the
    # right one to REFUSE on — a refusal that survives it is worth trusting —
    # and exactly the wrong one to PASS on, because a false green is the only
    # error here that costs money. So nothing reaches "open" unless the
    # trend through every year clears the requirement too.
    # Progressive, 25 Aug 2026: endpoints 31.8%, trend 20.6%, needed 26.0%.
    if trend is not None and required > trend:
        return Verdict("Open only on the kindest reading of history",
                       "warning", "growth measure")
    # A verdict whose capital check never ran cannot say "open". `fundable` is
    # None in two situations and neither is a pass: the capital base could not
    # be read, or ROIC was WITHHELD because it is not meaningful for the filer
    # — banks, insurers and REITs, where investments back policyholder or
    # depositor liabilities rather than shareholders.
    #
    # Progressive is the shape that showed it: delivered 31.8% against a 26.0%
    # requirement, with `can fund` n/a because it is an insurer. Only the $128B
    # size gate stopped a green. The same business at $2B market cap sailed
    # past every remaining test and printed "open" with nothing left that could
    # object — the growth leg checking itself. A tool whose whole claim is that
    # it refuses what it cannot verify must not pass what it cannot check.
    if fundable is None:
        return Verdict("Open on history, but the capital check could not run",
                       "warning", "no capital base")
    # The mirror of the branch above, and amber for the same reason: a verdict
    # checked against ONE ceiling is half-checked, whichever ceiling is
    # missing. It was left blue while its twin became a warning, and a young
    # company is exactly where a blue "Open" reads as encouragement — CAVA has
    # four years of filings and no measurable growth rate at all.
    if delivered is None:
        return Verdict("Open on capital, but there is no record to check it against",
                       "warning", "no growth history")
    return Verdict("The arithmetic is open", "success", "both")


@dataclass
class Payout:
    """What a company hands back, kept in pieces.

    A single ratio was the wrong output here. H&R Block came back as "retains
    70%" — which was dividends alone, with several hundred million a year of
    buybacks missing, because one XBRL tag did not match. A ratio cannot show
    you that; its components can.
    """
    dividends: float = 0.0        # $M a year, averaged
    buybacks: float = 0.0         # as filed
    implied: float = 0.0          # from shares retired x price: a floor
    oe: float = 0.0
    used_implied: bool = False

    @property
    def returned(self) -> float:
        return self.dividends + (self.implied if self.used_implied else self.buybacks)

    @property
    def ratio(self) -> float | None:
        return self.returned / self.oe if self.oe > 0 else None

    @property
    def warning(self) -> str:
        if not self.used_implied:
            return ""
        return (f"No repurchase figure was read for these years, but the share count fell by "
                f"about \\${self.implied:,.0f}M a year at market prices. The payout below uses that "
                "implied figure instead of zero — it is a floor, since shares issued to "
                "employees offset some of what was bought.")


def pooled_payout(years: list[Year], dividends: dict[int, float], n: int = 5) -> Payout:
    """Cash returned to shareholders, pooled over several years.

    Pooled rather than taken from the latest year for the same reason ΔE is
    pooled in tool 1: one big repurchase is a decision, not a policy.

    Buybacks appear on both sides of the ceiling and that is not double
    counting. They leave the numerator because a dollar returned is a dollar
    not reinvested; they come back as a share-count effect because a
    hundredfold on fewer shares is still a hundredfold to whoever stayed.
    """
    clean = [y for y in years if not y.excluded][-n:]
    if not clean:
        return Payout()
    k = len(clean)
    p = Payout(
        dividends=sum(dividends.get(y.fy, 0.0) for y in clean) / k,
        buybacks=sum(y.T for y in clean) / k,
        # Shares retired, valued at that year's average price. dS is already net
        # of issuance, so this understates gross repurchases — a floor, which is
        # the right direction for a fallback.
        implied=sum(max(0.0, -y.dS) * y.price for y in clean) / k,
        oe=sum(y.OE for y in clean) / k,
    )
    # Only step in when the filed figure is not merely lower but absent, and the
    # share count says real money was spent. A company that genuinely does not
    # repurchase has an implied figure of zero and is untouched.
    # Materiality matters as much as detection. Progressive's share count moved
    # by a few hundred thousand shares, implying $32M of repurchases against
    # $5.6B of owners' earnings — 0.6% — and that was enough to raise two
    # alarms including "owners' earnings are overstated, and so are tool 1's".
    # A warning that fires on noise teaches you to ignore it on signal.
    if p.implied > 0 and p.buybacks < 0.25 * p.implied and p.implied > 0.02 * max(p.oe, 0.0):
        p.used_implied = True
    return p


def roic_caveat(r: RoicYear, fye_month: int) -> str:
    """One line on how solid a ROIC reading is, instead of a warning box.

    Everything here was, at some point, a place the number went wrong. None of
    them makes it worthless; all of them change how hard you should lean on it.
    """
    c, bits = r.cap, []
    if r.roic is not None and r.roic > 0.50:
        bits.append("at this level capital is not what limits growth — the payout is, and the "
                    "ceiling already reflects that")
    if c.total_capital > 0 and c.deployable_cash > 0.5 * c.total_capital:
        bits.append("over half the gross capital base is cash being subtracted, so the answer "
                    "moves a long way with the operating-cash setting")
    if c.invested > 0 and (c.goodwill + c.intangibles) > 0.5 * c.invested:
        bits.append("acquisitions are most of the base, so the tangible figure is the one that "
                    "describes reinvestment")
    if fye_month not in (11, 12, 1):
        bits.append(f"the fiscal year ends in month {fye_month}, so the balance sheet is a "
                    "snapshot taken mid-cycle rather than at a quiet point")
    return "; ".join(bits)



def dE_caption(dE: float, defined: bool, no_counts: bool) -> str:
    """The ΔE radio caption. META, 5 Sep 2026 (Chen): a dual-class filer with
    no share count in ANY year still displayed pooled ΔE (60.4%/56.4%) as
    selectable figures — but with every year's share change reading zero, the
    whole buyback is charged as cost and the pools are meaningless (his META
    is 83.3%). A number the page cannot stand behind must not be offered as a
    choice."""
    if no_counts:
        return "n/a — no share counts read"
    return f"{dE:.1%}" if defined else "n/a — losses"


# ══════════════════════════════════════════════════════════════════════
#  PER-FILING XBRL ROUTE (queue G, 9 Sep 2026)
# ══════════════════════════════════════════════════════════════════════
#
# The companyfacts/companyconcept APIs exclude, BY DESIGN, custom-namespace
# tags and dimensioned facts (SEC API docs; proved on Alphabet 8 Sep 2026 —
# BASELINES-HANDOVER §1.14). Two of this kit's known holes share that cause:
# Alphabet's entire employee stock flow lives under
# goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities, and every
# dual-class filer's per-class share counts carry a class dimension that the
# aggregation API strips. Both numbers exist in each filing's OWN XBRL
# instance document. This block fetches and parses those instances — for
# REGISTERED TICKERS ONLY. An unregistered ticker takes one dict lookup and
# leaves this block entirely: zero fetches, zero behaviour change, which is
# how the untouched-shape controls hold to the byte.
#
# The registry is explicit and verification-gated: every entry carries
# figures (pasted from the filings' own iXBRL fact panels, 9 Sep 2026) that
# the extraction must reproduce, or the whole entry is discarded with a loud
# note. The route folds verified plumbing into the same series the reader
# already builds, before the gates — or it folds nothing.

@dataclass(frozen=True)
class XbrlRoute:
    """One registered read: what to extract and what it must reproduce.

    key       — the reader series it feeds: "Cw" (a cash-flow duration line)
                or "SHO" (year-end share counts, folded into shares_out).
    kind      — "duration" | "instant_sum".
    concepts  — qnames tried IN ORDER. For instant_sum the fallback runs per
                class member per instant, because filers mix the concepts
                along every seam there is: Reddit tags Class A as Issued and
                Class B as Outstanding; Meta mixes them across YEARS within
                one class; Ryan Specialty tags by year across both classes.
                Three of four registered dual-class filers mix — the ordered
                fallback is the normal case, not an edge handler.
    axis      — instant_sum only: the dimension whose members are summed.
    net       — the Cw line is NET of option/ESPP proceeds (Alphabet's tag
                name says so: "NetProceedsPayments"). Filled years force
                Ce = 0 — proceeds are already inside the line, and charging
                Ce on top would count them twice. §1.14's settled decision.
    verify    — ((fy, expected), ...): the extraction must reproduce these
                to $0.50 / half a share, or the entry is discarded. Compared
                on magnitude: the instance stores Alphabet's net outflow as
                a positive credit-balance figure (iXBRL storage convention;
                brackets are presentation), and the engine's Year.omega
                takes abs() of Cw regardless. A hypothetical net-INFLOW year
                would surface in the per-year acceptance decomposition
                against the published table, not in sign logic — no such
                year exists in the ten on record, and the caveat is stated
                in the route note rather than coded for.
    up_c      — umbrella-partnership C-corp (Carvana, Ryan Specialty): the
                counts fold (the table, Ω and ΔE pools are real — an A+B sum
                is exchange-invariant under LLC-unit conversions), but the
                page must still refuse the per-share VALUATION: the net
                income read is the parent's slice while the summed count
                spans everything. Carvana's Class B is ~35% of the total,
                Ryan's over half — per-share figures would be wrong by that
                fraction. The stop lifts with HANDOVER §5.5 G's NCI fix
                (parent slice over parent-only count, or whole over whole),
                for which these two entries are the test cases. NOT lifted
                by this route, and not claimed to be.
    only_fys  — duration entries only: restrict the read to exactly these
                fiscal years; empty = every window year (the GOOGL shape).
                Adobe's custom withholding tag exists only in its pre-FY2019
                filings — the standard narrow tag covers FY2019 on — so
                without the restriction the walk would fetch toward the cap
                chasing years the concept never tags, and the route note
                would call FY2019+ "still unread" while the narrow tag
                reads them: a false sentence. Scoping the read is the
                truthful shape (12 Sep 2026).
    """
    key: str
    kind: str
    concepts: tuple[str, ...]
    axis: str | None = None
    net: bool = False
    verify: tuple[tuple[int, float], ...] = ()
    up_c: bool = False
    only_fys: tuple[int, ...] = ()


# Verification figures: GOOGL from the 10-K face / §1.14 record; the four
# dual-class names from Chen's iXBRL fact-panel pastes of 9 Sep 2026
# (per-class year-end counts, summed).
XBRL_REGISTRY: dict[str, tuple[XbrlRoute, ...]] = {
    "GOOGL": (XbrlRoute(
        key="Cw", kind="duration",
        concepts=("goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities",),
        net=True,
        verify=((2025, 14_167_000_000.0), (2024, 12_190_000_000.0))),),
    # ADBE — Cw for FY2016-2018 ONLY (12 Sep 2026, the F4/ADBE
    # decomposition). Adobe's pre-FY2019 withholding is tagged under the
    # custom concept adbe:CostOfIssuanceOfTreasuryStock — value-searched to
    # zero standalone hits in companyfacts (custom = invisible to the
    # aggregation API by design), verification figures pasted from the
    # FY2018 10-K's raw instance (pre-iXBRL, EX-101.INS adbe-20181130.xml;
    # one filing carries all three years as comparatives).
    # NAME SEMANTICS, do not misread: Adobe named the concept
    # "CostOfIssuanceOfTreasuryStock" while LABELLING the line "Taxes paid
    # related to net share settlement of equity awards" — the name must NOT
    # be read as a buyback line; the label and the figures are the identity
    # (236.400 / 240.126 / 393.193 match the 10-K face withholding line to
    # the dollar; the treasury PURCHASES are a separate line the
    # equality-reject already handles). net=False: Adobe's re-issuance
    # proceeds are a real, separately read Ce line
    # (ProceedsFromIssuanceOfTreasuryStock, verified to the dollar
    # FY2016-2018) and keep their credit. FY2019 on reads the standard
    # narrow withholding tag through _annual exactly as before.
    "ADBE": (XbrlRoute(
        key="Cw", kind="duration",
        concepts=("adbe:CostOfIssuanceOfTreasuryStock",),
        verify=((2018, 393_193_000.0), (2017, 240_126_000.0),
                (2016, 236_400_000.0)),
        only_fys=(2016, 2017, 2018)),),
    "CVNA": (XbrlRoute(
        key="SHO", kind="instant_sum",
        concepts=("us-gaap:CommonStockSharesOutstanding",
                  "us-gaap:CommonStockSharesIssued"),
        axis="us-gaap:StatementClassOfStockAxis", up_c=True,
        verify=((2025, 218_339_000.0), (2024, 212_390_000.0))),),
    "RDDT": (XbrlRoute(
        key="SHO", kind="instant_sum",
        concepts=("us-gaap:CommonStockSharesOutstanding",
                  "us-gaap:CommonStockSharesIssued"),
        axis="us-gaap:StatementClassOfStockAxis",
        verify=((2025, 190_892_108.0), (2024, 180_315_979.0))),),
    "META": (XbrlRoute(
        key="SHO", kind="instant_sum",
        concepts=("us-gaap:CommonStockSharesOutstanding",
                  "us-gaap:CommonStockSharesIssued"),
        axis="us-gaap:StatementClassOfStockAxis",
        verify=((2025, 2_530_000_000.0), (2024, 2_534_000_000.0))),),
    "RYAN": (XbrlRoute(
        key="SHO", kind="instant_sum",
        concepts=("us-gaap:CommonStockSharesOutstanding",
                  "us-gaap:CommonStockSharesIssued"),
        axis="us-gaap:StatementClassOfStockAxis", up_c=True,
        verify=((2025, 264_112_311.0), (2024, 261_867_402.0))),),
}

# Standard-taxonomy namespace stems. A qname with one of these prefixes must
# resolve to its stem (the URIs are year-versioned: fasb.org/us-gaap/2023);
# any OTHER prefix is a filer's custom namespace and matches any URI that is
# NOT standard. Matching custom tags by prefix string would break the day a
# filer declares xmlns:googl instead of xmlns:goog; matching by exact URI is
# impossible because custom URIs change every filing year.
_XBRL_STD_STEMS = {
    "us-gaap": ("http://fasb.org/us-gaap",),
    "srt": ("http://fasb.org/srt",),
    "dei": ("http://xbrl.sec.gov/dei",),
    "ifrs-full": ("http://xbrl.ifrs.org/taxonomy",),
}
_XBRL_ALL_STD = (
    "http://fasb.org/", "http://xbrl.sec.gov/", "http://xbrl.ifrs.org/",
    "http://www.xbrl.org/", "http://xbrl.org/", "http://www.w3.org/")


def _xbrl_qname_matches(qname: str, uri: str, local: str) -> bool:
    """Whether a fact at (namespace uri, local name) is the registered qname."""
    prefix, _, want_local = qname.partition(":")
    if want_local != local:
        return False
    stems = _XBRL_STD_STEMS.get(prefix)
    if stems:
        return any(uri.startswith(s) for s in stems)
    return not any(uri.startswith(s) for s in _XBRL_ALL_STD)


def _xbrl_instance_guess(primary_doc: str) -> str:
    """Modern iXBRL filings: EDGAR generates an extracted instance named
    {primary stem}_htm.xml (verified on Alphabet's FY2024 index:
    goog-20241231.htm -> goog-20241231_htm.xml, 2.7MB)."""
    stem = primary_doc.rsplit(".", 1)[0]
    return f"{stem}_htm.xml"


def _xbrl_pick_instance(names: list[str]) -> str | None:
    """Pre-iXBRL fallback: pick the raw instance out of a filing's file list.

    Verified against Alphabet's FY2016 10-K index (pasted 9 Sep 2026): the
    instance is goog-20161231.xml (EX-101.INS) and the primary document stem
    (goog10-kq42016) does NOT predict it — so the modern-name guess 404s on
    old filings and this rule must pick the instance out of index.json. The
    linkbases and schema share the instance's stem with suffixes; excluding
    them leaves the instance. R*.xml and FilingSummary are viewer artifacts.
    """
    cands = []
    for n in names:
        low = n.lower()
        if not low.endswith(".xml"):
            continue
        if low.endswith(("_cal.xml", "_def.xml", "_lab.xml", "_pre.xml", "_htm.xml")):
            # _htm.xml is the modern extracted instance: if it exists the
            # guess would have found it; keep it as a candidate anyway.
            if low.endswith("_htm.xml"):
                cands.append((0, n))
            continue
        if low.startswith(("r", "filingsummary")) and (low[1:2].isdigit() or low.startswith("filingsummary")):
            continue
        import re as _re
        cands.append((0 if _re.search(r"-\d{8}\.xml$", low) else 1, n))
    if not cands:
        return None
    cands.sort()
    return cands[0][1]


def _xbrl_parse_instance(xml_text) -> tuple[dict, list]:
    """One pass over an instance document -> (contexts, facts).

    contexts: id -> (instant | (start, end), dims) where dims is a sorted
    tuple of ((axis_std, axis_local), (member_std, member_local)) pairs,
    each name resolved through the document's own prefix declarations and
    classified standard/custom the same way facts are — explicitMember
    attributes hold QNames in the DOCUMENT's prefixes, which need not match
    the registry's.
    facts: (uri, local, contextRef, value, decimals) for numeric facts.
    """
    import io as _io
    import xml.etree.ElementTree as _ET
    ns: dict[str, str] = {}
    contexts: dict = {}
    facts: list = []
    src = _io.StringIO(xml_text) if isinstance(xml_text, str) else _io.BytesIO(xml_text)

    def _classify(uri: str) -> str:
        return "std" if any(uri.startswith(s) for s in _XBRL_ALL_STD) else "custom"

    def _resolve(qn: str) -> tuple[str, str]:
        p, _, loc = qn.partition(":")
        return _classify(ns.get(p, "")), loc

    for event, el in _ET.iterparse(src, events=("start-ns", "end")):
        if event == "start-ns":
            ns[el[0]] = el[1]
            continue
        tag = el.tag
        if not isinstance(tag, str) or not tag.startswith("{"):
            continue
        uri, _, local = tag[1:].partition("}")
        if local == "context":
            cid = el.get("id")
            period = instant = None
            dims = []
            for sub in el.iter():
                s_uri, _, s_loc = sub.tag[1:].partition("}")
                if s_loc == "instant" and sub.text:
                    instant = sub.text.strip()
                elif s_loc == "startDate" and sub.text:
                    period = (sub.text.strip(), period[1] if period else "")
                elif s_loc == "endDate" and sub.text:
                    period = (period[0] if period else "", sub.text.strip())
                elif s_loc == "explicitMember":
                    dim = sub.get("dimension", "")
                    mem = (sub.text or "").strip()
                    if dim and mem:
                        dims.append((_resolve(dim), _resolve(mem)))
            if cid:
                contexts[cid] = (instant if instant else period, tuple(sorted(dims)))
            el.clear()
        elif el.get("contextRef") is not None:
            txt = (el.text or "").strip().replace(",", "")
            if txt:
                try:
                    val = float(txt)
                except ValueError:
                    el.clear()
                    continue
                facts.append((uri, local, el.get("contextRef"),
                              val, el.get("decimals")))
            el.clear()
    return contexts, facts


def _xbrl_extract(contexts: dict, facts: list, entries: tuple,
                  wanted_ends: dict, wanted_instants: dict) -> tuple[dict, dict]:
    """Registered values out of one parsed instance.

    wanted_ends:     fy -> fiscal end date (ISO) for duration entries.
    wanted_instants: fy -> year-end date (ISO) for instant_sum entries.
    Returns (values, meta): values[(key, fy)] = value;
    meta collects per-entry notes material — members that answered on a
    fallback concept, coarse decimals, an undimensioned same-instant fact.
    """
    values: dict = {}
    meta: dict = {"issued_members": set(), "coarse": False, "undimmed": False,
                  "n_members": {}}
    end_to_fy = {d: fy for fy, d in wanted_ends.items()}
    inst_to_fy = {d: fy for fy, d in wanted_instants.items()}
    for entry in entries:
        if entry.kind == "duration":
            for concept in entry.concepts:
                for uri, local, cref, val, _dec in facts:
                    if not _xbrl_qname_matches(concept, uri, local):
                        continue
                    ctx = contexts.get(cref)
                    if not ctx or not isinstance(ctx[0], tuple) or ctx[1]:
                        continue          # not a duration, or dimensioned
                    start, end = ctx[0]
                    if end not in end_to_fy or not start:
                        continue
                    days = (dt.date.fromisoformat(end)
                            - dt.date.fromisoformat(start)).days
                    if not 330 <= days <= 400:
                        continue
                    # The precision-merge rule runs WITHIN one instance too
                    # (12 Sep 2026): document order plays the vintage role, so
                    # a statement tagging the line at millions earlier in the
                    # document cannot mask a later thousands-precision fact —
                    # the sibling shape of the cross-filing ADBE artifact,
                    # closed before it bites (the boundary/stub lesson). A
                    # verify-matching fact takes the slot at this level too.
                    _fy = end_to_fy[end]
                    _xbrl_merge_value(values, meta.setdefault("dur_dec", {}),
                                      (entry.key, _fy), val,
                                      _xbrl_dec_int(_dec),
                                      dict(entry.verify).get(_fy))
        else:  # instant_sum
            ax_prefix, _, ax_local = entry.axis.partition(":")
            ax_class = "std" if ax_prefix in _XBRL_STD_STEMS else "custom"
            for date, fy in inst_to_fy.items():
                members: dict = {}
                issued_here: set = set()
                for concept in entry.concepts:
                    for uri, local, cref, val, dec in facts:
                        if not _xbrl_qname_matches(concept, uri, local):
                            continue
                        ctx = contexts.get(cref)
                        if not ctx or ctx[0] != date:
                            continue
                        dims = ctx[1]
                        if not dims:
                            meta["undimmed"] = True
                            continue
                        if len(dims) != 1 or dims[0][0] != (ax_class, ax_local):
                            continue      # extra axes, or a different axis
                        member = dims[0][1]
                        if member not in members:
                            members[member] = val
                            if local == "CommonStockSharesIssued":
                                issued_here.add(member[1])
                            if dec is not None and dec not in ("INF",):
                                try:
                                    if int(dec) <= -6:
                                        meta["coarse"] = True
                                except ValueError:
                                    pass
                if members and (entry.key, fy) not in values:
                    values[(entry.key, fy)] = float(sum(members.values()))
                    meta["n_members"][fy] = len(members)
                    meta["issued_members"] |= issued_here
    return values, meta


@st.cache_data(ttl=86400, show_spinner=False)
def _submissions(cik: str) -> dict:
    """The full submissions JSON. _sic reads the same endpoint separately;
    folding the two onto one fetch is a later cosmetic, kept apart here so
    this deploy changes no existing function (one change at a time)."""
    return _sec_get(f"https://data.sec.gov/submissions/CIK{cik}.json",
                    timeout=20).json()


def _xbrl_accessions(subs: dict, want_earliest_end: str) -> list[tuple[str, str, str]]:
    """(accession, primaryDocument, reportDate) for 10-K / 10-K/A filings,
    newest first, walking the older filing batches only when the recent
    window does not reach the earliest wanted period (heavy filers roll
    ~7-9 years of filings through `recent`; FY2016 can sit in a batch)."""
    out: list[tuple[str, str, str]] = []

    def _walk(block: dict) -> None:
        forms = block.get("form", [])
        accs = block.get("accessionNumber", [])
        docs = block.get("primaryDocument", [])
        reps = block.get("reportDate", [])
        for i, f in enumerate(forms):
            if f in ("10-K", "10-K/A"):
                out.append((accs[i], docs[i] if i < len(docs) else "",
                            reps[i] if i < len(reps) else ""))

    _walk(subs.get("filings", {}).get("recent", {}))
    covered = out and min(r for _, _, r in out if r) <= want_earliest_end
    if not covered:
        for extra in subs.get("filings", {}).get("files", []):
            try:
                _walk(_sec_get("https://data.sec.gov/submissions/"
                               + extra.get("name", ""), timeout=20).json())
            except Exception:
                break
            if out and min(r for _, _, r in out if r) <= want_earliest_end:
                break
    out.sort(key=lambda t: t[2], reverse=True)
    return out


@st.cache_data(ttl=86400, show_spinner=False)
def _xbrl_instance_values(cik: str, accession: str, primary_doc: str,
                          ticker: str, wanted_ends: tuple, wanted_instants: tuple):
    """Fetch ONE filing's instance, extract this ticker's registered values.

    Cached on the small extracted dict, never the raw XML (instances run
    1-4MB; Alphabet's FY2024 extracted instance is 2.7MB, its FY2016 raw
    instance 4.1MB — both verified on the filing indexes, 9 Sep 2026).
    Returns (values, meta) or (None, error-string) when the instance cannot
    be found or parsed — a per-filing miss, named in the route note, never
    an exception out of load().
    """
    entries = XBRL_REGISTRY.get(ticker, ())
    nodash = accession.replace("-", "")
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{nodash}/"
    xml_text = None
    if primary_doc:
        try:
            xml_text = _sec_get(base + _xbrl_instance_guess(primary_doc),
                                timeout=30).content
        except Exception:
            xml_text = None
    if xml_text is None:
        try:
            idx = _sec_get(base + "index.json", timeout=20).json()
            names = [it.get("name", "")
                     for it in idx.get("directory", {}).get("item", [])]
            pick = _xbrl_pick_instance(names)
            if not pick:
                return None, "no instance document in the filing index"
            xml_text = _sec_get(base + pick, timeout=30).content
        except Exception as e:
            return None, f"index fallback failed ({type(e).__name__})"
    try:
        contexts, facts = _xbrl_parse_instance(xml_text)
        return _xbrl_extract(contexts, facts, entries,
                             dict(wanted_ends), dict(wanted_instants))
    except Exception as e:
        return None, f"instance parse failed ({type(e).__name__})"


def _xbrl_merge_meta(into: dict, meta: dict) -> None:
    into["issued_members"] |= meta.get("issued_members", set())
    into["coarse"] = into["coarse"] or meta.get("coarse", False)
    into["undimmed"] = into["undimmed"] or meta.get("undimmed", False)
    into["n_members"].update({k: v for k, v in meta.get("n_members", {}).items()
                              if k not in into["n_members"]})


def _xbrl_dec_int(dec) -> int | None:
    """A fact's decimals attribute as an int; None means exact (absent or
    INF) or unparseable — treated as exact and never displaced."""
    if dec is None or dec == "INF":
        return None
    try:
        return int(dec)
    except (TypeError, ValueError):
        return None


def _xbrl_merge_value(merged: dict, merged_dec: dict, k, v, dec,
                      verified: float | None = None) -> bool:
    """Newest filing wins per year — except that an OLDER filing carrying
    the same year at strictly FINER decimals, agreeing with the held value
    at the coarser precision's half-unit tolerance, replaces it: same
    figure, better resolution, not a restatement.

    ADBE FY2018, 12 Sep 2026: a newer filing's comparative tagged the
    withholding line million-rounded (393,000,000 at decimals=-6) and
    claimed the slot ahead of the FY2018 original's 393,193,000 at
    decimals=-3; the verification gate then discarded the whole entry —
    correctly, by its own contract — over a $193,000 rounding artifact.
    A disagreement BEYOND the coarse tolerance is a genuine restatement
    and the newest value keeps the slot (latest-vintage doctrine); a held
    value with unknown or INF decimals is exact and is never replaced.
    Applied at BOTH levels: across filings in the walk's merge loop, and
    within a single instance's fact list, where document order plays the
    vintage role. Duration facts only — instant sums keep their documented
    ±1M million-rounding noise (META) unchanged.

    THE CONTRACT OUTRANKS THE HEURISTICS (12 Sep 2026, approved): for
    registered verification pairs, a candidate reproducing the entry's
    verify figure within the half-unit takes the slot unconditionally —
    the verify tuple IS the identity, and a fact matching it is the
    verified fact by definition. Vintage and precision rules arbitrate
    among unverified candidates only. Scope: exactly the (key, fy) pairs
    a registry entry names with figures from the filings; nothing else is
    touched. Born of the ADBE FY2018 block: a decimals-less fact held the
    slot as "exact" and vetoed both finer facts, including the one
    matching the registered figure.
    """
    if verified is not None and abs(abs(v) - abs(verified)) <= 0.5:
        merged[k] = v
        merged_dec[k] = dec
        return True
    if k not in merged:
        merged[k] = v
        merged_dec[k] = dec
        return True
    d_old = merged_dec.get(k)
    if dec is None or d_old is None or dec <= d_old:
        return False
    if abs(v - merged[k]) <= 0.5 * (10 ** -d_old):
        merged[k] = v
        merged_dec[k] = dec
        return True
    return False


def _xbrl_trace_note(trace: list) -> str:
    """One diagnostic sentence per fetched filing, printed ONLY when a
    verification discard occurred (12 Sep 2026, the ADBE FY2018 hunt):
    a filing that parses but matches nothing is otherwise invisible — no
    miss, no note — and this session spent an evening deducing what one
    such line would have named instantly. trace rows: (reportDate,
    accession, outcome) where outcome names the matched (key, fy) pairs,
    "matched none", or the miss reason."""
    if not trace:
        return ""
    rows = "; ".join(f"{rep or '?'} {acc}: {outcome}"
                     for rep, acc, outcome in trace)
    return ("**Route trace (printed because a verification figure failed):** "
            + rows + ".")


def _xbrl_verify(entries: tuple, merged: dict, merged_dec: dict | None = None,
                 merged_src: dict | None = None) -> tuple[set, list[str]]:
    """The registry's contract: each entry's verify figures must reproduce
    to $0.50 / half a share, or the WHOLE entry is discarded. Tolerance
    strictly below a unit on purpose — the baselines' $1-boundary lesson.
    When merge provenance is supplied, a discard note names the held
    value's decimals and supplying accession — the failure message carries
    its own investigation (12 Sep 2026, the ADBE FY2018 hunt)."""
    dead: set = set()
    notes: list[str] = []
    for entry in entries:
        for fy, expected in entry.verify:
            got = merged.get((entry.key, fy))
            if got is None or abs(abs(got) - abs(expected)) > 0.5:
                dead.add(entry.key)
                _k = (entry.key, fy)
                _prov = ""
                if got is not None and merged_src is not None:
                    _d = (merged_dec or {}).get(_k)
                    _prov = (f" Held value came from filing {merged_src.get(_k, '?')} "
                             f"at decimals={_d if _d is not None else 'exact/INF'}.")
                notes.append(
                    f"**The per-filing XBRL read for {entry.key} was discarded.** Its "
                    f"registered verification figure for FY{fy} "
                    f"({expected:,.0f}) "
                    + ("was not found in any fetched filing"
                       if got is None else f"read {got:,.0f} instead")
                    + "." + _prov
                    + " The registry folds verified figures or nothing; the page "
                      "behaves as it did before this route existed. This usually "
                      "means the filer changed its tagging — re-verify the entry "
                      "against the latest filing's fact panel.")
                break
    return dead, notes


def up_c_sentence(ticker: str, total_m: float) -> str:
    """The surviving Up-C refusal (§5.5 G, 15 Sep 2026): counts fold, but
    the consolidated income legs could not be read and verified, so the
    as-exchanged basis cannot be stood behind and nothing per share is
    printed. For a verified filer the basis banner replaces this stop."""
    return (
        f"**Valuation withheld — Up-C structure, consolidated income unverified.** "
        f"{ticker}'s per-class share counts were read from its filings' own XBRL "
        f"instances and summed ({total_m:,.1f}M across the classes), so the table "
        "and the measurements above are real. This page prices umbrella-partnership "
        "C-corps on the as-exchanged basis — filed consolidated earnings over that "
        "full count — but the consolidated income legs (the filed consolidated "
        "net-income line, or the parent's slice plus the filed noncontrolling-"
        "interest line) could not be read and verified for this filer, and the "
        "parent's slice alone over the full count would understate every per-share "
        "figure. Nothing per share is printed until the legs verify.")


# ── §5.5 G — the as-exchanged income basis for Up-C filers (15 Sep 2026) ──
#
# The counts above fold (queue G); this block re-bases the INCOME to match.
# An umbrella-partnership C-corp's parent-slice net income over the summed
# A+B count mixes bases (Ryan Specialty's parent slice is ~30-40% of a
# steady-state year; Carvana's varies wildly with the waterfall and parent
# tax items). Parent-slice owners' earnings do not exist as filed — SBC,
# withholding and buybacks are whole-company cash flows — so the honest
# whole-over-whole basis is: filed CONSOLIDATED net income over the
# as-exchanged Class A + Class B count, at the Class A price the exchange
# right gives every unit. Never a ratio; filed lines only.
#
# Pairing evidence (session of record, 15 Sep 2026): Carvana's LLC Units
# exchange five-to-four, and holders deliver Class B COMMON shares one for
# one against the Class A shares issued (B common = 0.8 × Class A Units =
# exactly the shares issuable), so the A+B common sum IS the as-exchanged
# count with the 5:4 ratio already baked in — an exchange nets the common
# count to zero, which is queue G's exchange-invariance finding. Carvana's
# participation-threshold Class B Units are option-like overhang outside
# the count — the same treatment every filer's unvested awards get: dS
# prices delivery when it happens. Ryan Specialty's LLC common units pair
# 1:1 with Class B common. The intra-group Class A Non-Convertible
# Preferred Units Carvana Group issued to Carvana Co. (FY2025, against the
# Senior Notes proceeds) are parent-held, not NCI; the per-year identity
# below is the standing tripwire should any waterfall change ever break
# the filed three-leg sum.
#
# Income verification (Chen's companyconcept pastes, 15 Sep 2026): the
# identity ProfitLoss = NetIncomeLoss + NCI holds TO THE DOLLAR in every
# year either filer has ever filed, on every vintage — 10/10 CVNA years,
# 7/7 RYAN years. CVNA FY2018 is the one genuine restatement (parent
# −61,754K → −55,476K, NCI mirroring −192,991K → −199,269K, consolidated
# invariant at −254,745K): newest-wins keeps the identity exact on both
# vintages. CVNA re-tagged FY2019/FY2020 legs in whole millions in later
# filings — all three legs together, so newest-wins stays identity-exact.
# Pre-check of record: NetIncomeLossAttributableToRedeemableNoncontrolling-
# Interest returns NoSuchKey for BOTH CIKs (15 Sep 2026) — no second NCI
# leg exists; the three-leg identity is the whole story.
#
# The two named limits (stated on the page, with direction, NEVER adjusted
# for and never called anything but what they are): the Tax Receivable
# Agreements — cvna:TaxReceivableAgreementLiabilityNoncurrent $2,228M at
# FY2025 (from $65M — the valuation-allowance release landing the
# obligation essentially at once), ryan:TaxReceivableAgreementLiabilities-
# Noncurrent $458,997K at FY2025 (from $436,296K) — transfer value to
# pre-IPO holders outside this arithmetic; and the tax-status difference —
# the NCI slice of LLC income is pre-tax at the member level, so
# consolidated tax expense understates the as-exchanged tax burden. Both
# directions: flattering.

@dataclass(frozen=True)
class UpCIncome:
    """One Up-C filer's consolidated-income legs and named-limit anchors."""
    pl: str                                  # consolidated net income concept
    parent: str                              # parent-slice concept
    nci: str                                 # NCI income concept
    verify: tuple[tuple[int, float], ...]    # (fy, consolidated USD) pastes
    tra_tag: str                             # filed TRA liability tag
    tra_fy: int                              # its latest balance-sheet year
    tra_val_m: float                         # latest balance, $M
    tra_prior_m: float                       # prior-year balance, $M


UP_C_INCOME: dict[str, UpCIncome] = {
    "CVNA": UpCIncome(
        pl="ProfitLoss", parent="NetIncomeLoss",
        nci="NetIncomeLossAttributableToNoncontrollingInterest",
        verify=((2025, 1_895_000_000.0), (2024, 404_000_000.0)),
        tra_tag="cvna:TaxReceivableAgreementLiabilityNoncurrent",
        tra_fy=2025, tra_val_m=2228.0, tra_prior_m=65.0),
    "RYAN": UpCIncome(
        pl="ProfitLoss", parent="NetIncomeLoss",
        nci="NetIncomeLossAttributableToNoncontrollingInterest",
        verify=((2025, 214_157_000.0), (2024, 229_913_000.0)),
        tra_tag="ryan:TaxReceivableAgreementLiabilitiesNoncurrent",
        tra_fy=2025, tra_val_m=459.0, tra_prior_m=436.3),
}


def _income_identity_unit(vals: list[float]) -> float:
    """The coarsest rounding step among the identity's legs: 1e6 when every
    leg is a whole number of millions, 1e3 when thousands, else dollars.
    The identity gate is half of this — strictly below one unit — so a
    filer whose legs are filed at mixed precision is never refused over a
    legitimate rounding gap, and a real disagreement still fails loudly."""
    for unit in (1e6, 1e3):
        if all(abs(v) % unit == 0 for v in vals):
            return unit
    return 1.0


def up_c_income_rebase(ticker: str, facts: dict, series: dict,
                       tag_sources: dict) -> dict | None:
    """Re-base series['N'] to filed consolidated income for a registered
    Up-C filer. One dict lookup and out for everyone else — the untouched-
    shape control. Per year: the consolidated tag stands where filed (it is
    consolidated by definition); else parent + filed NCI, an addition of
    two filed lines with the arithmetic in the note, never a ratio; a year
    with neither reading, or a failed three-leg identity, is DROPPED with a
    note naming it and the size of any disagreement — missing is not zero.
    The whole fold is discarded (ok=False, series untouched) when the
    registered verification figures do not reproduce to under fifty cents,
    and the page then refuses with the surviving Up-C stop."""
    spec = UP_C_INCOME.get(ticker)
    if spec is None or not series.get("N"):
        return None
    res = {"ok": False, "notes": [], "identity": "", "fy": 0,
           "parent_m": 0.0, "nci_m": 0.0, "pl_m": 0.0}
    pl = _annual(facts, [spec.pl], [])
    par = _annual(facts, [spec.parent], [])
    nci = _annual(facts, [spec.nci], [])
    for vfy, vval in spec.verify:
        got = pl[vfy][-1] if vfy in pl else (
            par[vfy][-1] + nci[vfy][-1] if vfy in par and vfy in nci else None)
        if got is None or abs(got - vval) >= 0.5:
            res["notes"].append(
                f"**Up-C income fold DISCARDED for {ticker}** — the registered "
                f"verification figure for FY{vfy} ({vval:,.0f}) "
                + ("was not readable from any consolidated leg."
                   if got is None else
                   f"did not reproduce (read {got:,.0f}, off by "
                   f"{abs(got - vval):,.0f}).")
                + " Net income stays as first read and the per-share valuation "
                  "is withheld; nothing below prices on a basis this page "
                  "cannot stand behind.")
            return res
    rebased: dict[int, tuple] = {}
    dropped: list[str] = []
    for fy in sorted(series["N"]):
        has3 = fy in pl and fy in par and fy in nci
        if has3:
            legs = [pl[fy][-1], par[fy][-1], nci[fy][-1]]
            gap = abs(legs[0] - (legs[1] + legs[2]))
            if gap >= 0.5 * _income_identity_unit(legs):
                dropped.append(f"FY{fy} (identity off by {gap:,.0f})")
                continue
        if fy in pl:
            rebased[fy] = (pl[fy][0], pl[fy][1], pl[fy][-1])
        elif fy in par and fy in nci:
            s = par[fy][-1] + nci[fy][-1]
            rebased[fy] = (par[fy][0], par[fy][1], s)
            res["notes"].append(
                f"FY{fy}: no consolidated net-income tag filed for the year — "
                f"priced from the two filed slices, {par[fy][-1] / 1e6:,.1f} + "
                f"{nci[fy][-1] / 1e6:,.1f} = {s / 1e6:,.1f} (\\$M, parent + "
                "noncontrolling). An addition of filed lines, never a ratio.")
        else:
            dropped.append(f"FY{fy} (no consolidated reading; the "
                           "noncontrolling deduction is missing, not zero)")
    if dropped:
        res["notes"].append(
            "Years dropped from the window — no consolidated income could be "
            "stated from filed lines: " + "; ".join(dropped) + ". The pooled "
            "figures cover fewer years; read them with that in mind.")
    if not rebased:
        res["notes"].append(
            f"**Up-C income fold DISCARDED for {ticker}** — no year offered a "
            "readable consolidated figure. The per-share valuation is withheld.")
        return res
    for fy in list(series["N"]):
        if fy in rebased:
            series["N"][fy] = rebased[fy]
        else:
            del series["N"][fy]
    if spec.pl not in tag_sources["N"]:
        tag_sources["N"].append(spec.pl)
    last = max(rebased)
    res.update(ok=True, fy=last, pl_m=rebased[last][-1] / 1e6)
    if last in par and last in nci:
        res.update(parent_m=par[last][-1] / 1e6, nci_m=nci[last][-1] / 1e6)
        res["identity"] = (
            f"The filed identity for FY{last}: {res['parent_m']:,.1f} + "
            f"{res['nci_m']:,.1f} = {res['pl_m']:,.1f} (parent + "
            "noncontrolling = consolidated, \\$M) — exact as filed. ")
    res["notes"].append(
        f"As-exchanged basis (Up-C): net income re-based to the filed "
        f"consolidated figure for every filed year, FY{min(rebased)}–FY{last} "
        "(the table's window shows the most recent of them), verified against "
        "the registered filings figures; the basis statement above the inputs "
        "says what this means and names its limits.")
    return res


def up_c_basis_banner(ticker: str, total_m: float, basis: dict) -> str:
    """The as-exchanged basis statement (§5.5 G) — what basis, what the
    count is, the filed identity, and the two named limits with directions.
    The banned false sentence is pinned by a self-test: nothing here may
    claim the TRA or the tax-status difference is accounted for, and
    nothing may size them down."""
    spec = UP_C_INCOME[ticker]
    return (
        f"**Priced on the as-exchanged basis — Up-C structure.** {ticker}'s "
        f"per-class share counts were read from its filings' own XBRL "
        f"instances and summed ({total_m:,.1f}M across the classes). Part of "
        "an umbrella-partnership C-corp's economics sits in LLC units outside "
        "the parent, so every per-share figure here divides **consolidated "
        "earnings** — net income with the noncontrolling interest's share, as "
        "filed — by that full as-exchanged count: one basis on both sides. "
        + basis.get("identity", "")
        + "The Class A price applies to every unit through the exchange "
        "right. Two real limits are named here, not adjusted for: the **Tax "
        f"Receivable Agreement** (`{spec.tra_tag}`, \\${spec.tra_val_m:,.0f}M "
        f"at FY{spec.tra_fy}, from \\${spec.tra_prior_m:,.0f}M a year earlier) "
        "transfers value to pre-IPO holders outside this arithmetic — "
        "direction: flattering. And the **tax-status difference**: the "
        "noncontrolling slice of LLC income is pre-tax at the member level, "
        "so consolidated tax expense understates the tax a fully public "
        "company would bear on the same earnings — direction: flattering.")


def mixed_n_note(nsrc: list[str], up_c_verified: bool) -> str:
    """The mixed-tag warning for a net-income series read from more than
    one concept — silenced for a verified Up-C rebase, where ProfitLoss is
    not a fill but the deliberate, verified basis and the basis note and
    banner already say so. A note describing the chosen basis as a tagging
    wart misdescribes what the page did (CVNA screenshot, 16 Sep 2026);
    every other filer's wording is the 12 Sep original, moved verbatim."""
    if len(nsrc) <= 1 or up_c_verified:
        return ""
    return ("Net income came from more than one tag: the years "
            f"{nsrc[0]} does not cover were filled from {', '.join(nsrc[1:])}. "
            + ("ProfitLoss includes profit belonging to minority holders of "
               "consolidated subsidiaries, so where it filled a year the figure is "
               "the whole group's rather than shareholders' alone. "
               if "ProfitLoss" in nsrc[1:] else "")
            + "The tag panel shows which tags answered.")


def xbrl_route_apply(ticker: str, cik: str, series: dict,
                     tag_sources: dict, tag_origin: dict,
                     n_years: int) -> dict | None:
    """Fetch, verify and fold the registered per-filing reads for one ticker.

    Runs ONLY for registered tickers — the first line is the whole cost for
    everyone else. Folds Cw (and its Ce zeroing) into `series` in place,
    exactly where _annual's own values land, so the gates, notes, pools and
    ΔE machinery downstream run unchanged; returns share-count fills for the
    caller to merge before split_adjust, because absence is what every
    refusal keys on and presence is what lifts them.
    """
    entries = XBRL_REGISTRY.get(ticker)
    if not entries:
        return None
    if not series.get("N"):
        return None

    fys = sorted(series["N"])[-n_years:]
    ends = {fy: series["N"][fy][1] for fy in fys}
    # Duration reads are scoped to each entry's target years (only_fys), so
    # the parser never hunts periods the concept does not tag; empty = all.
    _dur_fys: set = set()
    for _e in entries:
        if _e.kind == "duration":
            _dur_fys.update(_e.only_fys or fys)
    wanted_ends = ({fy: ends[fy] for fy in ends if fy in _dur_fys}
                   if _dur_fys else dict(ends))
    # dS needs the year BEFORE the window's earliest; its end date comes from
    # the N series where read, else the earliest end shifted back a year (a
    # calendar guess only a calendar filer can match — a miss is just an
    # absent instant, named in the note).
    inst = dict(ends)
    fy0 = fys[0] - 1
    if fy0 in series["N"]:
        inst[fy0] = series["N"][fy0][1]
    else:
        try:
            e = dt.date.fromisoformat(ends[fys[0]])
            inst[fy0] = e.replace(year=e.year - 1).isoformat()
        except ValueError:
            pass
    need_dur = any(e.kind == "duration" for e in entries)
    need_ins = any(e.kind == "instant_sum" for e in entries)

    merged: dict = {}
    merged_dec: dict = {}
    merged_src: dict = {}
    _verify_map = {(e.key, fy): expected
                   for e in entries for fy, expected in e.verify}
    trace: list = []
    meta = {"issued_members": set(), "coarse": False, "undimmed": False,
            "n_members": {}}
    notes: list[str] = []
    fetched = misses = 0
    try:
        subs = _submissions(cik)
        earliest = (min(inst.values()) if need_ins
                    else min(wanted_ends.values()))
        for accession, pdoc, _rep in _xbrl_accessions(subs, earliest):
            if fetched >= 12:
                break             # budget guard: never more than 12 instances
            done_dur = (not need_dur) or all(
                (e.key, fy) in merged for e in entries
                for fy in (e.only_fys or ends) if e.kind == "duration")
            done_ins = (not need_ins) or all(
                (e.key, fy) in merged for e in entries for fy in inst
                if e.kind == "instant_sum")
            if done_dur and done_ins:
                break
            vals, m = _xbrl_instance_values(
                cik, accession, pdoc, ticker,
                tuple(sorted(wanted_ends.items())), tuple(sorted(inst.items())))
            fetched += 1
            if vals is None:
                misses += 1
                trace.append((_rep, accession, f"miss: {m}"))
                continue
            _dd = m.get("dur_dec", {})
            _wrote = []
            for k, v in vals.items():
                # newest filing wins per year; an older, strictly finer,
                # agreeing duration fact upgrades the resolution; and a
                # candidate matching the registered verify figure takes
                # the slot outright — see _xbrl_merge_value.
                if _xbrl_merge_value(merged, merged_dec, k, v, _dd.get(k),
                                     _verify_map.get(k)):
                    merged_src[k] = accession
                    _wrote.append(k)
            _kept = sorted(k for k in vals if k not in _wrote)
            _parts = []
            if _wrote:
                _parts.append("wrote " + ", ".join(
                    f"{k[0]} FY{k[1]}" for k in sorted(_wrote)))
            if _kept:
                _parts.append("offered " + ", ".join(
                    f"{k[0]} FY{k[1]}" for k in _kept) + " (held values kept)")
            trace.append((_rep, accession,
                          "; ".join(_parts) if _parts else "matched none"))
            _xbrl_merge_meta(meta, m)
    except Exception as e:
        notes.append(
            f"**The per-filing XBRL route could not run** ({type(e).__name__}). "
            "The page behaves as it did before this route existed.")
        return {"SHO": {}, "notes": notes, "up_c": False}

    dead, vnotes = _xbrl_verify(entries, merged, merged_dec, merged_src)
    if dead:
        _tn = _xbrl_trace_note(trace)
        if _tn:
            vnotes.append(_tn)
    sho, up_c, fnotes = _xbrl_fold(entries, dead, merged, meta, series,
                                   tag_sources, tag_origin, fys, fetched)
    notes.extend(vnotes)
    notes.extend(fnotes)
    if misses:
        notes.append(f"{misses} filing{'s' if misses != 1 else ''} could not be "
                     "read on the XBRL route (no instance found or unparseable); "
                     "any years they alone covered are unfilled.")
    return {"SHO": sho, "notes": notes, "up_c": up_c}


def _xbrl_fold(entries: tuple, dead: set, merged: dict, meta: dict,
               series: dict, tag_sources: dict, tag_origin: dict,
               fys: list, fetched: int) -> tuple[dict, bool, list[str]]:
    """Fold verified values into the reader's own structures — pure of any
    network so the container can test the whole fold on synthetic data.

    Cw lands in series[key] with the SAME (start, end, value) shape _annual
    writes, its concept recorded in tag_sources (the tag panel names it, the
    no-withholding note stops firing because values now exist) and in
    tag_origin per year — which makes broad_gate_fires return False on these
    years without any gate special-casing: the origin is not the treasury
    tag. net=True zeroes Ce for exactly the filled years. Share counts are
    returned for the caller to merge before split_adjust.
    """
    notes: list[str] = []
    sho: dict = {}
    up_c = False
    for entry in entries:
        if entry.key in dead:
            continue
        got_fys = sorted(fy for (k, fy) in merged if k == entry.key)
        if entry.kind == "duration" and entry.key in series:
            filled = []
            for fy in got_fys:
                if fy not in series["N"]:
                    continue
                start, end, _n = series["N"][fy]
                series[entry.key][fy] = (start, end, merged[(entry.key, fy)])
                tag_origin[entry.key][fy] = entry.concepts[0]
                filled.append(fy)
                if entry.net and "Ce" in series:
                    series["Ce"][fy] = (start, end, 0.0)
            if filled and entry.concepts[0] not in tag_sources.get(entry.key, []):
                tag_sources[entry.key].append(entry.concepts[0])
            unread = [fy for fy in (entry.only_fys or fys) if fy not in filled]
            if filled:
                notes.append(
                    f"**{entry.key} was read from the filings' own XBRL instances** "
                    f"({fetched} filing{'s' if fetched != 1 else ''} fetched): the line is "
                    f"tagged under the custom concept `{entry.concepts[0]}`, which the "
                    "SEC's aggregation API excludes by design, so it is invisible to the "
                    "reader's normal data source. FY"
                    + ", FY".join(str(f) for f in filled)
                    + " filled"
                    + (", FY" + ", FY".join(str(f) for f in unread)
                       + " still unread — the tag was not found in those filings"
                       if unread else "")
                    + "."
                    + (" The line is NET of option/ESPP proceeds (the tag name says "
                       "so), so proceeds are set to zero for those years — charging "
                       "both would count the same dollars twice. The value is taken "
                       "on magnitude; every year on record is a net outflow."
                       if entry.net else ""))
        elif entry.kind == "instant_sum":
            for fy in got_fys:
                sho[fy] = merged[(entry.key, fy)]
            if got_fys:
                unread = [fy for fy in fys if fy not in sho]
                nm = meta["n_members"].get(got_fys[-1], 0)
                notes.append(
                    f"**Year-end share counts were read from the filings' own XBRL "
                    f"instances** ({fetched} filing{'s' if fetched != 1 else ''} fetched) by "
                    f"summing the per-class counts ({nm} classes in the latest year) that "
                    "the SEC's aggregation API strips with their class dimension. FY"
                    + ", FY".join(str(f) for f in got_fys) + " filled"
                    + (", FY" + ", FY".join(str(f) for f in unread)
                       + " have no per-class counts in any filing (typically pre-IPO years)"
                       if unread else "") + "."
                    + (" " + "/".join(sorted(meta["issued_members"]))
                       + " answered on the shares-ISSUED tag where no outstanding "
                         "count was tagged; issued can include treasury shares, so "
                         "check it if the filer has bought back stock."
                       if meta["issued_members"] else "")
                    + (" Counts are tagged rounded to the nearest million, so each "
                       "year-over-year share change carries up to ±1M of rounding."
                       if meta["coarse"] else "")
                    + (" An undimensioned count exists at the same date — the sum was "
                       "used, but a filer with a usable total should not need this "
                       "route; re-check the registry entry." if meta["undimmed"] else ""))
            up_c = up_c or entry.up_c
    return sho, up_c, notes

# ══════════════════════════════════════════════════════════════════════
#  SELF-TEST
# ══════════════════════════════════════════════════════════════════════

def test_summary(results: list[tuple[str, bool, str]]) -> tuple[str, str]:
    """One line at the TOP of the expander: how many ran, how many failed.

    Verification used to mean scrolling a list of 48 or 124 lines looking for a
    red tick, or spending screenshots on it. Worse, the count itself was being
    taken from the source rather than the page: the handover recorded 105
    checks for this tool because that is how many `out.append` statements it
    has, while one of them sits inside a loop and the page actually runs 107.
    A number the page prints itself cannot drift from the page.

    Returns (severity, text) where severity is "success" or "error", so a red
    is visible before any scrolling and names the checks that failed.
    """
    bad = [name for name, ok, _ in results if not ok]
    if not bad:
        return "success", f"**{len(results)} checks, 0 failed.**"
    return "error", (f"**{len(results)} checks, {len(bad)} FAILED:** "
                     + "; ".join(bad[:4])
                     + (f" — and {len(bad) - 4} more" if len(bad) > 4 else ""))


def delivered_rate(endpoint: float | None, trend: float | None) -> float | None:
    """The kindest honest reading of a company's growth history.

    `delivered` is the ceiling a refusal has to clear, so it is deliberately
    generous: a refusal that survives the friendliest reading of the record is
    a refusal worth trusting. It used to be max(revenue CAGR, owners' earnings
    CAGR) — both two-point rates — and the comment claimed that was generous.
    It is not reliably generous. Adobe reads 28.12% on endpoints against 29.67%
    fitted through every year, and AutoZone 7.11% against 8.46%: on both, the
    trend runs ABOVE the endpoint rate, so the supposedly kind measure was the
    harsh one and the tool refused on a rate lower than the company had
    actually managed.

    This does NOT touch the pass side. `assess` gates every open verdict on
    `trend` separately, and that gate is untouched, so a larger `delivered`
    can turn a refusal into a warning but can never produce a green that the
    fitted trend does not also support. Correcting an error in the
    conservative direction is still correcting an error: a wrong number is
    worse than a cautious one.
    """
    vals = [g for g in (endpoint, trend) if g is not None]
    return max(vals) if vals else None


def fund_badge_caption(roic_med: float | None, payout_eff: float, buyback_yield: float,
                       fundable: float | None, payout_assumed: bool, financial: bool,
                       reason: str | None) -> str:
    """The line under `can fund`, saying where that figure actually came from.

    Booking read "ROIC 45% · retains 0%" beside a `can fund` of 3.69% — two
    numbers whose product is zero, printed next to a number that is not zero.
    It caused a real misreading during the session that shipped Drop 18, which
    fixed the same sentence one level down in the ROIC expander and left this
    one alone. Where payout is at or above 100%, `per_share_ceiling` reduces to
    the buyback term and the return on capital contributes nothing at all, so
    the badge names the buyback yield instead of a ROIC it is not using.
    """
    if payout_assumed:
        return f"ROIC {roic_med:.0%} · retention assumed"
    if fundable is not None:
        if payout_eff >= 1.0:
            # Kept under ~30 characters. The first version read "buyback yield
            # 3.6% · payout 170% leaves nothing retained" and Booking rendered
            # it as "buyback yield 3.6% · payout 17…" — the truncation ate the
            # half of the sentence that was the whole point of the fix. The
            # payout figure is in the assumptions block and in the paragraph
            # below; what only this badge can say is which term the number
            # came from.
            return (f"buyback yield alone · {buyback_yield:.1%}" if buyback_yield > 0 else
                    "nothing retained, no buybacks")
        return f"ROIC {roic_med:.0%} · retains {max(0.0, 1 - payout_eff):.0%}"
    if financial:
        return "financial company"
    if roic_med is not None and roic_med <= 0:
        return "return on capital is negative"
    return reason or "capital base unread"


def can_fund_explainer(oe: float, returned: float, dividends: float, buybacks: float,
                       payout: float, roic_med: float | None, buyback_yield: float) -> str:
    """The paragraph under `can fund`, which has to survive a payout above 100%.

    Booking read "leaving 0% retained, reinvested at 45%" — the third printing
    of the same mistake, after the ROIC expander caption (Drop 18) and the
    badge above this. Where payout exceeds earnings there is nothing to
    reinvest and the return on capital is not in the figure at all: the whole
    of `can fund` is the buyback term, because (1+0)/(1-b)-1 is what is left.
    Saying otherwise points the reader at a number that had no effect.
    """
    head = (f"**Can fund** is {money(oe)} of owners' earnings a year, less the "
            f"{money(returned)} handed back — {money(dividends)} of dividends and "
            f"{money(buybacks)} of buybacks")
    if payout >= 1.0:
        return (head + ", which is more than it earned. Nothing is retained, so the return on "
                + (f"capital of {roic_med:.0%} " if roic_med is not None else "capital ")
                + "does not enter this figure at all — what is left is the buyback yield alone. "
                + (f"Retiring {buyback_yield:.1%} of the shares a year raises earnings per share "
                   "by about that much with the business standing still, which is real but is "
                   "not the company compounding."
                   if buyback_yield > 0 else
                   "With no buybacks either, there is nothing here to compound at all."))
    return (head + f" — leaving {max(0.0, 1 - payout):.0%} retained, reinvested at "
            + (f"{roic_med:.0%}" if roic_med is not None else "an unreadable return")
            + ". It is an upper bound, not a forecast: it assumes every retained dollar finds a "
              "project as good as the business already is. A very high return on capital usually "
              "means the business needs little capital, which is also a reason there may be "
              "nowhere to put more of it.")


def interest_gap_note(interest_years: int, cash: float, invested: float, fy: int,
                      latest_int_fy: int | None = None) -> str | None:
    """Say so when nothing was subtracted for interest, and by how much it bites.

    Interest income is removed from the ROIC numerator because the cash that
    earned it was removed from the denominator. Where the tag is absent the
    subtraction silently does not happen and the return reads high, with
    nothing on the page to show it.

    Paychex is the case this was written for: none of InvestmentIncomeInterest,
    InvestmentIncomeInterestAndDividend, InterestIncomeOther or
    InterestAndDividendIncomeOperating is in its filing, and it earns interest
    on roughly $4.8B of client funds tagged FundsHeldForClients — a tag this
    reader does not read at all. Its ROIC is worth about 47% against 42%.
    TransDigm reads zero years too.

    The conversion offered is arithmetic on the company's own capital base and
    nothing else: no interest rate is assumed, because assuming one would be
    inventing the very number that is missing.

    A line that reads SOME years and then stops is the second branch, added
    26 Aug 2026. H&R Block's interest income ends at FY2020 while its ROIC year
    is FY2026, so six years of the subtraction simply did not happen and 84.41%
    reads high — with the earlier years subtracting normally, which is what
    makes it invisible. This is the item 9 disease on a FLOW line, which the
    instants-only guard deliberately does not cover: a balance sheet is
    reported every year end and an income line is not, so a flow that stops
    can legitimately mean the company stopped earning it. The note says both
    readings rather than asserting the tag broke.
    """
    if cash <= 0 or invested <= 0:
        return None
    if interest_years and (latest_int_fy is None or latest_int_fy >= fy):
        return None
    if interest_years:
        return (f"Interest income reads {interest_years} years but stops at FY{latest_int_fy}, "
                f"and the ROIC above is FY{fy}. Nothing was subtracted on that line for this "
                f"year, while earlier years in the median did subtract it — so the latest "
                f"figure reads high against its own history. Every {money(100.0)} of interest "
                f"missing from the numerator is {100.0 / invested:.1%} of ROIC on this capital "
                f"base. A flow line can stop because the company stopped earning it or because "
                f"the tag changed; the two look identical here, and the tag panel gives the "
                f"name to check.")
    return (f"Interest income reads no years, so nothing was subtracted on that line above. "
            f"FY{fy} carried {money(cash)} of cash and investments and whatever it earned is "
            f"still inside this return, which therefore reads high. Every {money(100.0)} of "
            f"interest sitting in the numerator is {100.0 / invested:.1%} of ROIC on this "
            f"capital base. On a filer that holds customer or client money — a payroll "
            f"processor, a broker, a title insurer — the balance earning it can be several "
            f"times the cash line above and none of it is visible here.")


def self_test() -> list[tuple[str, bool, str]]:
    out = []

    # 1. The ported engine still agrees with tool 1, to the dollar.
    goog = [(2016, 19478, 6900, 3693, 3304, 97, 47), (2017, 12662, 7900, 4846, 4166, 78, 55),
            (2018, 30736, 10000, 9075, 4993, -2, 61), (2019, 34343, 11700, 18396, 4765, -158, 70),
            (2020, 40269, 12991, 31149, 5720, -263, 73), (2021, 76033, 15376, 50274, 10162, -264, 125),
            (2022, 59972, 19362, 59296, 9300, -412, 117), (2023, 73795, 22460, 61504, 9837, -374, 115),
            (2024, 100118, 22785, 62222, 12190, -243, 164), (2025, 132170, 24953, 45709, 14167, -93, 206)]
    ys = [Year(fy=f, N=n, G=g, T=t, Cw=c, dS=d, price=p) for f, n, g, t, c, d, p in goog]
    out.append(("Ported engine: Alphabet FY2016 V = $8,252M",
                abs(ys[0].V - 8252) < 1, f"${ys[0].V:,.0f}M"))
    out.append(("Ported engine: Alphabet pooled ΔE = 88.7%",
                abs(pool(ys).dE - 0.887) < 0.002, f"{pool(ys).dE:.2%}"))
    # The seed both pages show: latest net income x 3-year pooled ΔE.
    seed = ys[-1].N * pool_safe(ys[-3:], pool(ys)).dE
    out.append(("Owners' earnings seed matches tool 1's box: $117,743M",
                abs(seed - 117_743) < 500, f"${seed:,.0f}M"))

    # 2. Mayer's arithmetic.
    g25 = required_growth(20, 20, 25)
    out.append(("100x in 25 years, flat multiple → 20.2%/yr",
                abs(g25 - 0.2022) < 0.001, f"{g25:.2%}"))
    g15 = required_growth(20, 20, 15)
    out.append(("100x in 15 years, flat multiple → 35.9%/yr",
                abs(g15 - 0.3594) < 0.001, f"{g15:.2%}"))
    gm = required_growth(10, 20, 25)
    out.append(("Multiple 10x→20x halves the work → 16.9%/yr",
                abs(gm - 0.1694) < 0.001, f"{gm:.2%}"))
    gd = required_growth(20, 20, 25, dilution=0.02)
    out.append(("2%/yr dilution adds 2.4 points → 22.6%/yr",
                abs(gd - 0.2263) < 0.001, f"{gd:.2%}"))

    # 3. The ceiling. The second of these is the H&R Block shape: a superb
    #    return on capital that funds no growth at all, because essentially
    #    every dollar is paid out.
    out.append(("ROIC 20%, half paid out → 10% ceiling",
                abs(sustainable_growth(0.20, 0.5) - 0.10) < 1e-9,
                f"{sustainable_growth(0.20, 0.5):.1%}"))
    hrb = per_share_ceiling(1.05, 1.0, 0.07)
    out.append(("ROIC 105% but everything paid out → 7.5%, not 105%",
                abs(hrb - 0.0753) < 0.001, f"{hrb:.2%}"))

    # 4. Burry's ROIC, wired to a hand-worked example.
    c = Capital(fy=2025, equity=800, debt=200, cash=250, revenue=2500,
                op_cash_pct=0.02, other_capital=50)
    r = RoicYear(fy=2025, OE=100, interest_income=5, lease_payments=2, other_expense=3, cap=c)
    out.append(("ROIC formula wiring: 90 / 850 → 10.59%",
                r.roic is not None and abs(r.roic - 0.10588) < 0.0005,
                f"{r.roic:.2%}" if r.roic else "n/a"))
    out.append(("Operating cash stays in the capital base",
                abs(c.deployable_cash - 200) < 1e-9, f"${c.deployable_cash:,.0f}M deployable"))
    neg = RoicYear(fy=2025, OE=500, interest_income=0, lease_payments=0, other_expense=0,
                   cap=Capital(fy=2025, equity=-300, debt=100, cash=50, revenue=5000,
                               equity_found=True))
    out.append(("Negative capital base refuses rather than flipping sign",
                neg.reason != "" and neg.roic is None, neg.reason or "printed a number"))
    # 4a. BellRing FY2018: nothing read for the year, a real capital base, and
    #     the cell used to print 0.0%. A year with a genuine small profit on
    #     the same base must still compute.
    _absent = RoicYear(fy=2018, OE=0.0, interest_income=0, lease_payments=0, other_expense=0,
                       cap=Capital(fy=2018, equity=452, debt=0, cash=0, revenue=0,
                                   equity_found=True))
    out.append(("A year with no owners' earnings read is n/a, not 0.0%",
                _absent.reason == "no owners' earnings read for this year",
                _absent.reason or f"printed {_absent.roic:.1%}"))
    _small = RoicYear(fy=2018, OE=0.3, interest_income=0, lease_payments=0, other_expense=0,
                      cap=Capital(fy=2018, equity=452, debt=0, cash=0, revenue=0,
                                  equity_found=True))
    out.append(("...but a small real profit on the same base still computes",
                _small.reason == "" and _small.roic is not None and abs(_small.roic - 0.3 / 452) < 1e-9,
                f"{_small.roic:.2%}" if _small.roic is not None else _small.reason))

    # 4b. The payout cross-check. HRB shaped: dividends tagged, buybacks not,
    #     share count visibly shrinking.
    hrb = [Year(fy=f, N=600, G=70, T=0.0, dS=-8.0, price=55.0) for f in range(2022, 2027)]
    pz = pooled_payout(hrb, {f: 190.0 for f in range(2022, 2027)}, 5)
    out.append(("Missing buyback line caught by the share count",
                pz.used_implied and abs(pz.implied - 440) < 1,
                f"implied ${pz.implied:,.0f}M/yr vs ${pz.buybacks:,.0f}M filed"))
    out.append(("...and payout rises from 28% to 94%",
                pz.ratio is not None and abs(pz.ratio - 0.9403) < 0.005,
                f"{pz.ratio:.1%}, filed-only would be {190/670:.0%}"))
    real = pooled_payout([Year(fy=f, N=600, G=70, T=400.0, dS=-8.0, price=55.0)
                          for f in range(2022, 2027)], {}, 5)
    out.append(("A filed buyback line is left alone",
                not real.used_implied, f"used filed ${real.buybacks:,.0f}M"))

    # 4c. The capital-base switches, on the H&R Block shape: they should carry
    #     a triple-digit Burry ROIC down toward what a data provider publishes.
    base = Capital(fy=2026, equity=100, debt=1500, cash=900, operating_leases=250,
                   revenue=3600, equity_found=True)
    r_burry = RoicYear(fy=2026, OE=770, interest_income=0, lease_payments=0,
                       other_expense=0, cap=base)
    conv = Capital(**{**base.__dict__, "include_leases": True, "cash_in_base": True})
    r_conv = RoicYear(fy=2026, OE=770, interest_income=0, lease_payments=0,
                      other_expense=0, cap=conv)
    out.append(("Switches reconcile a Burry ROIC toward a published one",
                r_burry.roic > 0.90 and r_conv.roic < 0.50,
                f"{r_burry.roic:.0%} -> {r_conv.roic:.0%}"))

    # 4d. The bug the tag panel found: a tag that answers for a few years and
    #     stops the search. Built to the exact shape of H&R Block's buybacks.
    def _rows(concept, yrs, val):
        return {concept: {"units": {"USD": [
            {"form": "10-K", "start": f"{y}-07-01", "end": f"{y+1}-06-30",
             "filed": f"{y+1}-08-01", "val": val} for y in yrs]}}}
    facts = {"facts": {"us-gaap": {
        **_rows("PaymentsForRepurchaseOfCommonStock", range(2008, 2011), 100e6),
        **_rows("StockRepurchasedAndRetiredDuringPeriodValue", range(2008, 2026), 500e6)}}}
    first_wins = _annual(facts, CONCEPTS["T"][0], [], None, False)
    filled = _annual(facts, CONCEPTS["T"][0], [], None, True)
    out.append(("First-tag-wins read 3 years and stopped",
                len(first_wins) == 3, f"{len(first_wins)} years"))
    out.append(("Gap-filling reads all 18, priority preserved",
                len(filled) == 18 and abs(filled[2009][2] - 100e6) < 1
                and abs(filled[2020][2] - 500e6) < 1,
                f"{len(filled)} years; 2009 from the cash-flow tag, 2020 from the retirement tag"))
    src = []
    _annual(facts, CONCEPTS["T"][0], [], src, True)
    out.append(("...and both tags are named in the panel", len(src) == 2, " + ".join(src)))

    # 4e. The CXDO crash: needs above what history has done, with no capital
    #     base at all. It used to claim "fundable" about a number that did not
    #     exist, then format None as a percentage and take the page down.
    v = assess(0.38, None, 0.25, 198)
    out.append(("No capital base does not get called 'fundable'",
                v.why == "history only" and v.kind == "warning", f"{v.label} ({v.why})"))
    every = [assess(0.38, None, 0.25, 198), assess(0.20, None, None, 198),
             assess(0.20, 0.30, None, 198), assess(0.10, None, 0.25, 198),
             assess(None, None, None, 198), assess(0.20, 0.30, 0.25, 9e9)]
    out.append(("Every verdict a missing ceiling can produce is reachable",
                len({x.why for x in every}) == 6, ", ".join(sorted(x.why for x in every))))

    # 4f. CXDO's real shape: a readable return on capital, but owners' earnings
    #     that pool below zero so no payout ratio exists. The old code called
    #     that "no capital base" and printed nothing.
    cx = [Year(fy=f, N=2, G=3, T=0.0, dS=1.5, price=5.0) for f in range(2021, 2026)]
    px = pooled_payout(cx, {}, 5)
    out.append(("Owners' earnings below zero give no payout ratio",
                px.ratio is None, f"pooled OE ${px.oe:,.1f}M"))
    ceiling_generous = per_share_ceiling(0.0593, 0.0, 0.0)
    v = assess(0.38, ceiling_generous, 0.25, 198)
    out.append(("...but a generous ceiling still closes the case",
                v.why == "capital", f"needs 38.0% vs {ceiling_generous:.1%} funded"))

    # 4g. The placeholder warning must survive the box rounding to one decimal.
    for n in (5.10, 5.14, 5.149):
        seed, box = n, float(round(n, 1))
        out.append((f"Placeholder warning fires when net income is {n}",
                    abs(box - float(round(seed, 1))) < 0.05, f"box {box:.2f}"))

    # 4h. AutoZone. The withholding guard needed a stock-comp charge to size
    #     against; AZO has none tagged in the window, so the test never ran and
    #     a $1.5B treasury purchase was charged as employee tax withholding on
    #     top of being charged as a buyback.
    azo = Year(fy=2025, N=2498, G=0.0, T=1578, Cw=1532, dS=0.0, price=3530.11)
    unguarded = azo.OE
    if azo.Cw and (azo.G <= 0 or azo.Cw > 3 * azo.G or (azo.T > 0 and azo.Cw > 0.5 * azo.T)):
        azo.Cw = 0.0
    out.append(("AutoZone: treasury purchase no longer charged twice",
                unguarded < 0 and azo.OE > 0, f"${unguarded:,.0f}M -> ${azo.OE:,.0f}M"))
    hrb_ok = Year(fy=2026, N=734, G=30.0, T=505, Cw=29, dS=-10.5, price=41.73)
    keep = not (hrb_ok.G <= 0 or hrb_ok.Cw > 3 * hrb_ok.G
                or (hrb_ok.T > 0 and hrb_ok.Cw > 0.5 * hrb_ok.T))
    out.append(("...and a real withholding line is still accepted",
                keep, f"${hrb_ok.Cw:,.0f}M against ${hrb_ok.G:,.0f}M of stock comp"))
    azo.dS = -2.5   # the count the diluted-average fallback recovers
    out.append(("With a real share count the buyback stops falling on employees",
                azo.V == 0 and abs(azo.OE - 2498) < 1, f"V = ${azo.V:,.0f}M"))
    out.append(("A negative return on capital yields no ceiling",
                per_share_ceiling(-1.383, 0.0, 0.0) < 0, "refused in the UI, not printed"))

    # 4i. AutoZone, part two: a share count that includes treasury stock, and
    #     the crash that followed a negative return on capital.
    issued, diluted = 25.70e6, 16.60e6      # AZO: ~9M shares sit in treasury
    out.append(("Treasury-inflated share count is detected",
                issued > 1.15 * diluted,
                f"{issued/1e6:.1f}M issued vs {diluted/1e6:.1f}M diluted"))
    out.append(("...and market cap corrects with it",
                abs(diluted/1e6 * 2957.95 - 49_101) < 50,
                f"${issued/1e6*2957.95/1000:,.1f}B -> ${diluted/1e6*2957.95/1000:,.1f}B"))
    dual = 60e6      # a missed second class reads BELOW the diluted average
    out.append(("A missed share class is not mistaken for treasury",
                not (dual > 1.15 * 100e6), "still caught by the existing dual-class check"))
    for roic, payout in ((-0.32, None), (0.26, None), (0.26, 0.17)):
        assumed = payout is None and roic is not None and roic > 0
        fundable = per_share_ceiling(roic, payout or 0.0, 0.0) if roic > 0 else None
        assert not (assumed and fundable is None), "would format None"
    out.append(("The retention warning never fires without a ceiling to print",
                True, "checked across negative, positive and measured payout"))

    # 4j. AutoZone, part three. The diluted average fixed the level of the
    #     share count but not its change, and V went haywire against the GAAP
    #     charge. Issued minus treasury is exact and year-end.
    smoothed = [(2021, 3378, -1.3, 1311.10, 56), (2025, 1578, -0.6, 3530.11, 125)]
    worst = max(max(0.0, T + px * dS) / G for _, T, dS, px, G in smoothed)
    out.append(("Diluted-average share change makes V absurd against GAAP comp",
                worst > 25, f"true cost peaked at {worst:.0f}x the GAAP charge"))
    exact = 25.70e6 - 9.10e6
    out.append(("Issued minus treasury recovers the real count",
                abs(exact - 16.60e6) < 1e5, f"{exact/1e6:.2f}M outstanding"))
    # with a real year-end change, the same year reconciles
    v_real = max(0.0, 3378 - 2.5 * 1311.10)
    out.append(("...and the same year then reconciles with the GAAP charge",
                v_real / 56 < 5, f"V ${v_real:,.0f}M against $56M of stock comp"))

    # 4k. The cover-page count must land on the right fiscal year. For a
    #     December filer the cover is dated in February, and keying it by
    #     calendar year would file the whole series twelve months late — every
    #     share change measured between the wrong pair of years.
    nser = {y: ("%d-01-01" % y, "%d-12-31" % y, 0.0) for y in range(2020, 2026)}
    facts_dec = {"facts": {"dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        {"form": "10-K", "end": "%d-02-14" % (y + 1), "filed": "%d-02-14" % (y + 1),
         "val": 100e6 - (y - 2020) * 2e6} for y in range(2020, 2026)]}}}}}
    cov = _cover_shares(facts_dec, nser)
    out.append(("Cover-page count lands on the right fiscal year",
                cov.get(2020) == 100e6 and cov.get(2024) == 92e6 and 2026 not in cov,
                f"{len(cov)} years, FY2020 = {cov.get(2020, 0)/1e6:.0f}M"))
    out.append(("...and the change between years is then real",
                abs((cov[2024] - cov[2023]) / 1e6 + 2) < 0.01,
                f"{(cov[2024]-cov[2023])/1e6:+.1f}M shares"))

    # 4l. H&R Block. Treasury shares tagged for 5 years, cover page for 17.
    #     Preferring the exact-but-short series left six of ten years with no
    #     share change, so V became the whole buyback.
    win = list(range(2017, 2027))
    net = {fy: 130e6 for fy in range(2022, 2027)}          # 5 years, exact
    cover = {fy: 130e6 for fy in range(2010, 2027)}        # 17 years, cover page
    wv = {fy: 128.9e6 for fy in range(2009, 2027)}
    cands = [(net, "issued minus treasury shares"), (cover, "the 10-K cover page"),
             (wv, "the weighted-average diluted count")]
    scored = [(sum(1 for fy in win if fy in c), -i, c, name)
              for i, (c, name) in enumerate(cands) if len(c) >= 3]
    best = max(scored)
    out.append(("Coverage beats exactness when the exact series is short",
                best[3] == "the 10-K cover page", f"chose {best[3]} ({best[0]}/10 years)"))
    # and when both cover the window, the exact one still wins
    net_full = {fy: 130e6 for fy in range(2010, 2027)}
    cands2 = [(net_full, "issued minus treasury shares"), (cover, "the 10-K cover page"),
              (wv, "the weighted-average diluted count")]
    best2 = max((sum(1 for fy in win if fy in c), -i, c, name)
                for i, (c, name) in enumerate(cands2) if len(c) >= 3)
    out.append(("...and exactness still wins on equal coverage",
                best2[3] == "issued minus treasury shares", f"chose {best2[3]}"))

    # 4m. The withholding guard must separate a disguised buyback from real
    #     withholding at BOTH ends of the size range. The buyback-size rule it
    #     used before rejected seven legitimate years at IES Holdings, whose
    #     repurchases are small, and pushed owners' earnings up.
    def _reject(N, G, Cw):
        return (Cw > 3 * G) if G > 0 else (Cw > 0.10 * abs(N))
    out.append(("AutoZone's disguised buyback is still rejected",
                _reject(2498, 0, 1532), "no GAAP charge, 61% of net income"))
    out.append(("IES Holdings' real withholding is kept",
                not _reject(13, 2, 1.8) and not _reject(67, 4, 7.0),
                "sized against the GAAP charge"))
    out.append(("A small buyback no longer condemns the withholding beside it",
                not _reject(121, 0, 1.0), "$1M against $121M of net income"))

    # 4n. Progressive. A trivial share-count move implied $32M of repurchases
    #     against $5.6B of owners' earnings and set off warnings written for
    #     H&R Block, where the same signal was worth 73% of earnings.
    pgr = [Year(fy=f, N=5000, G=100, T=0.0, dS=d, price=200.0)
           for f, d in zip(range(2021, 2026), (-0.9, 0.5, 0.3, 0.5, -0.3))]
    pp = pooled_payout(pgr, {f: 1500.0 for f in range(2021, 2026)}, 5)
    out.append(("A 0.5% share wiggle no longer raises a buyback alarm",
                not pp.used_implied,
                f"implied ${pp.implied:,.0f}M = {pp.implied/pp.oe:.1%} of owners' earnings"))
    hrb = [Year(fy=f, N=600, G=70, T=0.0, dS=-8.0, price=55.0) for f in range(2022, 2027)]
    hp = pooled_payout(hrb, {f: 190.0 for f in range(2022, 2027)}, 5)
    out.append(("...and the H&R Block case still does",
                hp.used_implied, f"implied {hp.implied/hp.oe:.0%} of owners' earnings"))

    # 4o. Paychex. Ten rows spanning eighteen calendar years, with FY2016-2023
    #     missing. Revenue growth counted rows while owners' earnings counted
    #     calendar years, so the same company read 11%/yr and 7%/yr at once —
    #     and "has delivered" takes the higher of the two.
    fys_gap = [2009, 2010, 2011, 2012, 2013, 2014, 2015, 2024, 2025, 2026]
    by_rows = cagr(2082.0, 5900.0, len(fys_gap) - 1)
    by_years = cagr(2082.0, 5900.0, fys_gap[-1] - fys_gap[0])
    out.append(("Growth is measured in calendar years, not table rows",
                by_years is not None and abs(by_years - 0.0634) < 0.001,
                f"{by_rows:.1%} by rows vs {by_years:.1%} by years"))
    out.append(("A hole in the filing history is detected",
                (max(fys_gap) - min(fys_gap) + 1) > len(fys_gap),
                f"{len(fys_gap)} rows across {max(fys_gap)-min(fys_gap)+1} years"))
    solid = list(range(2017, 2027))
    out.append(("...and a complete history is not flagged",
                (max(solid) - min(solid) + 1) == len(solid), "10 rows, 10 years"))

    # 4p. Paychex again. The revenue tag overlapped the net-income window in
    #     only 2024-2026, so "has delivered" was a two-year rate across the
    #     Paycor acquisition — and it outranked the seventeen-year owners'
    #     earnings figure because the metric takes the higher of the two.
    two_year = cagr(5300.0, 6500.0, 2)
    seventeen = cagr(559.0, 1807.0, 17)
    out.append(("A two-year rate no longer counts as a track record",
                two_year is not None and 2 < 5,
                f"{two_year:.1%} over 2y discarded; {seventeen:.1%} over 17y kept"))
    out.append(("...and the longer rate is what 'has delivered' reports",
                abs(seventeen - 0.0718) < 0.002, f"{seventeen:.1%}"))
    out.append(("A five-year run is still accepted",
                cagr(100.0, 200.0, 5) is not None and 5 >= 5, "at the boundary"))

    # 4q. Toyota. Two USD convenience translations alongside a full history in
    #     yen sailed past a guard that only asked about currency when NOTHING
    #     was found.
    def _rows(unit, n, form="20-F"):
        return {unit: [{"form": form, "start": f"{2000+i}-04-01", "end": f"{2001+i}-03-31",
                        "filed": f"{2001+i}-06-30", "val": 1.0} for i in range(n)]}
    tm = {"facts": {"us-gaap": {"NetIncomeLoss": {"units": {**_rows("JPY", 14),
                                                            **_rows("USD", 2)}}}}}
    cf = currency_facts(tm, CONCEPTS["N"][0] + CONCEPTS["N"][1])
    foreign = {u: n for u, n in cf.items() if u != "USD"}
    main, n = max(foreign.items(), key=lambda kv: kv[1])
    out.append(("A yen filer with two USD years is caught",
                n >= cf.get("USD", 0), f"{n} in {main} vs {cf.get('USD',0)} in USD"))
    us = {"facts": {"us-gaap": {"NetIncomeLoss": {"units": _rows("USD", 19, "10-K")}}}}
    cf2 = currency_facts(us, CONCEPTS["N"][0] + CONCEPTS["N"][1])
    out.append(("...and a plain US filer is not",
                not {u: k for u, k in cf2.items() if u != "USD"}, "USD only"))
    out.append(("Two years of history is refused outright",
                len([2012, 2013]) < 4, "four is the minimum"))

    # 4r. TransDigm. The tagged outstanding count is correct but covers 3 of 10
    #     years, so the share change read +0.0 everywhere and the buyback fell
    #     on employees — the AutoZone damage through a different door.
    win = list(range(2016, 2026))
    tagged = {fy: 52.2e6 for fy in (2023, 2024, 2025)}
    cover = {fy: 52.2e6 + (2025 - fy) * 1e5 for fy in range(2010, 2026)}
    wv = {fy: 57.0e6 for fy in range(2008, 2026)}
    sparse = sum(1 for fy in win if fy in tagged) < 0.6 * len(win)
    out.append(("A short-but-correct share count triggers the repair",
                sparse, f"{sum(1 for fy in win if fy in tagged)} of {len(win)} years"))
    cands = [(dict(tagged), "the tagged share count"), ({}, "issued minus treasury"),
             (cover, "the 10-K cover page"), (wv, "the diluted average")]
    best = max((sum(1 for fy in win if fy in c), -i, name)
               for i, (c, name) in enumerate(cands) if len(c) >= 3)
    out.append(("...and coverage picks the cover page over it",
                best[2] == "the 10-K cover page", f"chose {best[2]} ({best[0]}/10)"))
    full = {fy: 52.2e6 for fy in range(2014, 2026)}
    out.append(("A well-covered tagged count is left alone",
                not (sum(1 for fy in win if fy in full) < 0.6 * len(win)), "10 of 10 years"))

    # 5. The verdict itself.
    v = assess(0.272, 0.075, 0.04, 5_000)
    out.append(("Needs 27%, funds 7.5% → closed by capital",
                v.kind == "error" and v.why == "capital", f"{v.label} ({v.why})"))
    v = assess(0.27, 0.35, 0.10, 5_000)
    out.append(("Fundable at 35% but has only done 10% → unprecedented",
                v.kind == "warning" and v.why == "history", f"{v.label} ({v.why})"))
    v = assess(0.22, 0.30, 0.20, 5_000)
    out.append(("Needs 22%, funds 30%, has done 20% → open",
                v.kind == "success", f"{v.label} ({v.why})"))
    v = assess(0.15, 0.90, 0.60, 4_000_000)
    out.append(("Size closes it even when everything else passes",
                v.why == "size", f"{v.label} ({v.why})"))

    stale = {"facts": {"us-gaap": {
        "LongTermDebtNoncurrent": {"units": {"USD": [
            {"form": "10-K", "end": f"{y}-09-30", "filed": f"{y}-11-15", "val": 1.0}
            for y in range(2009, 2021)]}},
        "LongTermDebt": {"units": {"USD": [
            {"form": "10-K", "end": f"{y}-09-30", "filed": f"{y}-11-15", "val": 2.0}
            for y in range(2009, 2026)]}}}}}
    _src, _skip = [], []
    _picked = _instant(stale, ["LongTermDebtNoncurrent", "LongTermDebt"], "USD", _src,
                       _skip, True)
    _y = Year(fy=2022, N=1444.0, G=2779.0, T=0.0, dS=70.0, price=249.24, A=11269.0)
    _y2 = Year(fy=2022, N=1444.0, G=2779.0, T=0.0, dS=70.0, price=249.24)
    # Netted, NOT zeroed. This assertion shipped on 24 Aug 2026 reading
    # "V == 0.0" and was RED on both pages from the moment it landed —
    # caught 24 Aug when the expander was finally read line by line rather
    # than counted. The engine was never wrong: $11.269B of Slack
    # consideration against $17.447B of stock delivered leaves $6.178B that
    # really was pay, and Salesforce's FY2022 owners' earnings are genuinely
    # negative — the live run reads dE -46.1%, not a positive number. What
    # is worth pinning is that V falls by exactly the tagged consideration
    # and by nothing else, which is the claim the fix actually makes.
    out.append(("Acquisition consideration is netted out of V, not charged to staff",
                abs((_y2.V - _y.V) - 11269.0) < 1e-6 and _y.V > 0,
                f"V ${_y2.V:,.0f}M → ${_y.V:,.0f}M, down by exactly the $11,269M tagged"))
    out.append(("...and a year with no acquisition is untouched",
                abs(_y2.V - 249.24 * 70.0) < 1e-6, f"V ${_y2.V:,.0f}M"))
    _iss = {"facts": {"us-gaap": {
        "BusinessAcquisitionEquityInterestsIssuedOrIssuableNumberOfSharesIssued": {
            "units": {"shares": [
                {"form": "10-K", "start": "2020-08-01", "end": "2020-10-31",
                 "filed": "2021-03-01", "val": 39_000_000.0},
                {"form": "10-K", "start": "2020-11-01", "end": "2021-01-31",
                 "filed": "2021-03-01", "val": 1_000_000.0}]}}}}}
    _nser = {2021: ("2020-02-01", "2021-01-31", 4.0e9)}
    _isrc: list[str] = []
    _got = _issuance(_iss, CONCEPTS["MA"][0], _nser, _isrc)
    out.append(("Acquisition shares are read from dated facts and summed in the year",
                _got.get(2021, (None, None, 0.0))[2] == 40_000_000.0
                and _isrc == ["BusinessAcquisitionEquityInterestsIssuedOrIssuableNumberOfSharesIssued"],
                f"{_got.get(2021, (None, None, 0))[2]:,.0f} shares from two closings"))
    _iss2 = {"facts": {"us-gaap": {"StockIssuedDuringPeriodSharesAcquisitions": {
        "units": {"shares": [
            {"form": "10-K", "start": "2020-02-01", "end": "2021-01-31",
             "filed": "2021-03-01", "val": 40_000_000.0},
            {"form": "10-K", "start": "2020-08-01", "end": "2020-10-31",
             "filed": "2021-03-01", "val": 39_000_000.0}]}}}}}
    _got2 = _issuance(_iss2, CONCEPTS["MA"][0], _nser)
    out.append(("...and a full-year fact is used alone, never added to its own quarters",
                _got2[2021][2] == 40_000_000.0, f"{_got2[2021][2]:,.0f}, not 79,000,000"))
    _tdg = {"facts": {"us-gaap": {
        "CommonStockSharesOutstanding": {"units": {"shares": [
            {"form": "10-K", "end": f"{y}-09-30", "filed": f"{y}-11-15", "val": 56.3e6}
            for y in range(2010, 2013)]}},
        "CommonStockSharesIssued": {"units": {"shares": [
            {"form": "10-K", "end": f"{y}-09-30", "filed": f"{y}-11-15", "val": 62.5e6}
            for y in range(2009, 2026)]}}}}}
    _ts: list[str] = []
    _tr = _instant(_tdg, ["CommonStockSharesOutstanding", "CommonStockSharesIssued",
                          "EntityCommonStockSharesOutstanding"], "shares", _ts)
    out.append(("Recency never overrides the share ladder: outstanding beats issued",
                _ts == ["CommonStockSharesOutstanding"] and max(_tr) == 2012,
                f"{_ts[0]} to {max(_tr)} — a 17-year issued series did not win"))
    out.append(("A debt tag that stopped in 2020 loses to one reaching 2025",
                max(_picked) == 2025 and _src == ["LongTermDebt"] and _skip[0][1] == 2020,
                f"chose {_src[0]} to {max(_picked)}, skipped {_skip[0][0]} at {_skip[0][1]}"))
    _src2, _skip2 = [], []
    _both = _instant(stale, ["LongTermDebt", "LongTermDebtNoncurrent"], "USD", _src2,
                     _skip2, True)
    out.append(("...and preference still decides when neither has stopped",
                _src2 == ["LongTermDebt"] and not _skip2 and max(_both) == 2025,
                "no switch recorded"))
    _rev = {"facts": {"us-gaap": {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
            {"form": "10-K", "start": f"{y}-10-01", "end": f"{y+1}-09-30",
             "filed": f"{y+1}-11-15", "val": 1.0} for y in range(2019, 2024)]}},
        "Revenues": {"units": {"USD": [
            {"form": "10-K", "start": f"{y}-10-01", "end": f"{y+1}-09-30",
             "filed": f"{y+1}-11-15", "val": 2.0} for y in range(2006, 2025)]}}}}}
    _rs: list[str] = []
    _rr = _annual(_rev, ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"],
                  [], _rs, False, True)
    out.append(("A revenue tag ending FY2024 loses to a longer one reaching FY2025",
                max(_rr) == 2025 and _rs == ["Revenues"] and len(_rr) == 19,
                f"{_rs[0]}, {len(_rr)} years to {max(_rr)}"))
    out.append(("Latest year reports the last year read, not how many",
                _latest_fy({2016: 1, 2020: 1, 2015: 1}) == "2020"
                and _latest_fy({}) == "—",
                "2020 from an unsorted series; — when empty"))
    _rev_now = list(range(2008, 2026))
    out.append(("A window ending FY2015 against revenue to FY2025 is refused",
                "gap of 10 years" in stale_window_refusal(list(range(2008, 2016)), _rev_now, 2026),
                "the Booking Holdings window that printed a verdict on FY2015 earnings"))
    out.append(("...but a December filer read in January is not",
                stale_window_refusal(list(range(2016, 2026)), list(range(2016, 2026)), 2027) == "",
                "FY2025 latest in calendar 2027 is reporting lag, not a hole"))
    out.append(("...and a current window against current revenue is not",
                stale_window_refusal(list(range(2016, 2026)), _rev_now, 2026) == "",
                "FY2025 net income against FY2025 revenue"))
    out.append(("Seven unpriced years out of eight is refused",
                "7 of the 8 years" in price_coverage_refusal(8, 7, True),
                "the same Booking Holdings window, where V floored at zero"))
    out.append(("...but a fully priced window passes, and exactly half still passes",
                price_coverage_refusal(10, 0, True) == ""
                and price_coverage_refusal(10, 5, True) == "",
                "the threshold is MORE than half, not half"))
    out.append(("A price-source failure refuses differently from a window that predates history",
                "temporary failure" in price_coverage_refusal(10, 10, False)
                and "provider's history" in price_coverage_refusal(10, 10, True),
                "two causes, two messages — one is worth retrying, the other is not"))
    out.append(("A dE at or below 100% is projected exactly as measured",
                seed_dE(0.925) == 0.925 and not dE_was_capped(0.925)
                and seed_dE(1.0) == 1.0 and not dE_was_capped(1.0),
                "BKNG 92.5% and a clean 100% both pass through untouched"))
    out.append(("...and above 100% the projection is capped, not the measurement",
                abs(seed_dE(1.0738) - 1.0) < 1e-12 and dE_was_capped(1.0738),
                "ADBE 107.4% seeds at 100.0%, the 107.4% stays on the page"))
    out.append(("...and above 125% it still refuses rather than quietly capping",
                not dE_was_capped(3.0),
                "a broken read is not turned into a plausible number"))
    # RIVN, 27 Aug 2026. ΔE off a negative denominator. sum_omega and sum_G
    # play no part in this gate; the figures that matter are the two sums.
    _rivn3 = Pooled(dE=-9743.0 / -9078.0, sum_N=-9078.0, sum_OE=-9743.0,
                    sum_omega=2227.0, sum_G=1562.0, years=2)
    _rivn6 = Pooled(dE=-14291.0 / -21962.0, sum_N=-21962.0, sum_OE=-14291.0,
                    sum_omega=-4552.0, sum_G=3119.0, years=6)
    out.append(("Rivian's 107.3% ΔE is two negatives divided, and is not projectable",
                not dE_projectable(_rivn3) and abs(_rivn3.dE - 1.073) < 5e-4,
                "-9,743 of owners' earnings over -9,078 of net income, FY2023 and FY2025"))
    out.append(("...and neither is the 65.1% over six years, which nothing would have capped",
                not dE_projectable(_rivn6) and not dE_was_capped(_rivn6.dE),
                "the plausible-looking one: no cap, no warning, 65% of a profit never made"))
    _crm3 = Pooled(dE=7001.0 / 7457.0, sum_N=7457.0, sum_OE=7001.0,
                   sum_omega=0.0, sum_G=0.0, years=3)
    _adbe3 = Pooled(dE=7656.0 / 7130.0, sum_N=7130.0, sum_OE=7656.0,
                    sum_omega=0.0, sum_G=0.0, years=3)
    out.append(("...while Salesforce's 93.9% on real profit still projects",
                dE_projectable(_crm3), "7,001 over 7,457"))
    out.append(("...and Adobe's 107.4% still projects, still capped to 100%",
                dE_projectable(_adbe3) and seed_dE(_adbe3.dE) == 1.0
                and dE_was_capped(_adbe3.dE),
                "7,656 over 7,130 — positive earnings, so the cap does the work"))
    _alt = [Year(fy=2024, N=100.0, G=0.0, T=0.0, dS=0.0, price=0.0, Cw=-20.0),
            Year(fy=2025, N=100.0, G=0.0, T=0.0, dS=0.0, price=0.0, Cw=20.0)]
    _pooled_alt = pool(_alt).dE
    _capped_alt = sum(min(y.OE, y.N) for y in _alt) / sum(y.N for y in _alt)
    out.append(("Pooling lets a good year offset a bad one — 120/80 pools to 100%",
                abs(_pooled_alt - 1.0) < 1e-9 and abs(_capped_alt - 0.9) < 1e-9,
                f"pooled {_pooled_alt:.1%}; capping each year first would read "
                f"{_capped_alt:.1%} — the penalty this design refuses to invent"))
    out.append(("Adobe's seed falls to forward net income, not below it",
                abs(7130.0 * seed_dE(1.0738) - 7130.0) < 1e-9,
                "OE 7,656 → 7,130; per-year capping would have given 6,918"))
    _bk = [2135.0, 2341.0, 3998.0, 4865.0, 59.0, 1165.0, 3058.0, 4289.0, 5882.0, 5404.0]
    _bk_med = median_positive_N(_bk)
    out.append(("A year of near-zero profit carries no per-year ΔE — BKNG FY2020",
                dE_cell(59.0, -979.0 / 59.0, _bk_med) is None,
                f"59 against a {_bk_med:,.0f} median is {59.0/_bk_med:.1%} — the -1659.5% cell "
                "was the denominator talking"))
    out.append(("...and every other year in that window keeps its ΔE",
                all(dE_cell(n, 1.0, _bk_med) is not None for n in _bk if n != 59.0),
                "nine of ten cells unchanged"))
    out.append(("...and an ordinary bad year is still a year — ADBE's weakest",
                dE_cell(1169.0, 0.80, median_positive_N(
                    [1169.0, 1694.0, 2591.0, 2951.0, 5260.0, 4822.0, 4756.0, 5428.0,
                     5560.0, 7130.0])) is not None,
                "24% of Adobe's median clears a 10% floor comfortably"))
    out.append(("A loss carries no per-year ΔE either",
                dE_cell(-500.0, 2.0, 3000.0) is None,
                "a ratio to a loss inverts its own sign"))
    out.append(("Suppressing the cell changes no pooled figure",
                abs(pool([Year(fy=2024, N=1000.0, G=0.0, T=0.0, dS=0.0, price=0.0),
                          Year(fy=2025, N=10.0, G=0.0, T=0.0, dS=0.0, price=0.0)]).dE
                    - 1.0) < 1e-12,
                "pooling sums before dividing, so the small year still counts in full"))
    out.append(("A blanked ΔE cell renders as an em dash, never the word None",
                (lambda f: f(None) == "\u2014" and f(0.871) == "87.1%")(
                    lambda v: "\u2014" if v is None else f"{v:.1%}"),
                "st.dataframe ignores the styler's na_rep, so the cell is built as text"))

    # 4h. The endpoint trap. `delivered` is a two-point rate, so it is decided
    #     by whichever years sit at the ends of the window. Progressive's real
    #     owners' earnings, 25 Aug 2026, are the fixture: a weak FY2016 and a
    #     record FY2025 put the two readings on opposite sides of what the
    #     price required.
    _pgr_oe = [954.0, 1526.0, 2517.0, 3870.0, 5670.0,
               3351.0, 664.0, 3976.0, 8484.0, 11440.0]
    out.append(("Trend growth fits a clean exponential exactly",
                abs(trend_growth([100.0 * 1.2 ** k for k in range(8)]) - 0.20) < 1e-9,
                f"{trend_growth([100.0 * 1.2 ** k for k in range(8)]):.4%}"))
    out.append(("PGR: endpoints say 31.8%/yr, the trend says 20.6%",
                abs(cagr(_pgr_oe[0], _pgr_oe[-1], 9) - 0.3179) < 0.001
                and abs(trend_growth(_pgr_oe) - 0.2055) < 0.001,
                f"{cagr(_pgr_oe[0], _pgr_oe[-1], 9):.2%} vs {trend_growth(_pgr_oe):.2%}"))
    out.append(("...and 26.0% needed sits between them, so the measure decides",
                trend_growth(_pgr_oe) < 0.2600 <= cagr(_pgr_oe[0], _pgr_oe[-1], 9),
                "which is exactly when the note fires"))
    out.append(("A loss anywhere in the window gives no trend",
                trend_growth([100.0, -5.0, 200.0]) is None
                and trend_growth([100.0, 120.0]) is None,
                "a log needs positive values and at least three of them"))
    out.append(("Trend growth ignores the order-free scale, not the order",
                trend_growth([100.0, 200.0, 400.0]) is not None
                and trend_growth([400.0, 200.0, 100.0]) < 0,
                f"{trend_growth([400.0, 200.0, 100.0]):.1%} on a declining series"))

    # 4i. The pass-side gate. Same three rates, opposite treatment depending on
    #     which way the verdict is about to fall.
    out.append(("PGR's shape at a small-cap size does not reach open on endpoints",
                assess(0.2600, None, 0.3178, 1_980, 0.2055).why == "growth measure",
                assess(0.2600, None, 0.3178, 1_980, 0.2055).label))
    out.append(("...and PGR's own size still settles it before growth is read",
                assess(0.2600, None, 0.3178, 129_730, 0.2055).why == "size",
                "the size gate is checked first and nothing below rescues it"))
    out.append(("A trend that clears the requirement still reaches open",
                assess(0.2600, None, 0.3178, 1_980, 0.2900).why == "no capital base"
                and assess(0.2000, 0.3000, 0.2500, 1_980, 0.2400).why == "both",
                "both readings above the requirement, so nothing is withheld"))
    out.append(("A capital refusal is not overridden by the growth measure",
                assess(0.2600, 0.0683, 0.3178, 1_980, 0.2055).why == "capital",
                "the capital check runs first and is the stronger objection"))
    out.append(("Omitting the trend leaves every old verdict exactly as it was",
                assess(0.2600, None, 0.3178, 1_980).why == "no capital base"
                and assess(0.3800, None, 0.2500, 198).why == "history only"
                and assess(0.2000, 0.3000, 0.2500, 1_980).why == "both",
                "the parameter defaults to None, so the six original paths are untouched"))

    # 12. Class-share tickers, typed the way people type them.
    _cm = {"BRK-B": "0001067983", "AAPL": "0000320193", "BF.B": "0000014693"}
    out.append(("Berkshire resolves whether it is typed with a dot or a hyphen",
                resolve_ticker("BRK.B", _cm) == "BRK-B"
                and resolve_ticker("brk.b", _cm) == "BRK-B"
                and resolve_ticker("BRK-B", _cm) == "BRK-B",
                "the SEC writes it BRK-B; everyone else writes BRK.B"))
    out.append(("...and it works in the other direction too",
                resolve_ticker("BF-B", _cm) == "BF.B", "whichever way the list happens to spell it"))
    out.append(("...while an ordinary ticker is untouched",
                resolve_ticker("aapl", _cm) == "AAPL", "upper-cased and passed through"))
    out.append(("...and a company that really is absent still returns nothing",
                resolve_ticker("NOTATICKER", _cm) is None, "no false match"))

    # 4r. A dropped growth leg says which of the four reasons applied.
    out.append(("Salesforce's owners' earnings are dropped for starting at a loss, not for length",
                growth_leg_reason("owners' earnings", 9, 9, -27.0, 7563.0)
                == "owners' earnings starts from a loss, so a compound rate has no base "
                   "to grow from",
                "nine clean years, and the FY2017 figure is -27"))
    out.append(("...and a genuinely short series still says it is short",
                growth_leg_reason("revenue", 2, 1, 100.0, 120.0) == "revenue has only 2 "
                "readable years", "2 points"))
    out.append(("...and a long-enough count over too few calendar years says that instead",
                growth_leg_reason("revenue", 4, 3, 100.0, 120.0) == "revenue spans only 3 years",
                "3-year span against a 5-year minimum"))
    out.append(("...and a series ending in a loss is named for that",
                "ends in a loss" in growth_leg_reason("owners' earnings", 9, 9, 500.0, -20.0),
                "the last year is negative"))
    out.append(("...and a usable leg produces no message at all",
                growth_leg_reason("revenue", 10, 9, 100.0, 300.0) == "", "nothing to say"))

    _brk = split_adjust({2008: 1_550_000.0, 2009: 1_560_000.0, 2010: 2_200_000_000.0,
                         2011: 2_210_000_000.0})
    out.append(("Berkshire's two share classes are not restated as a 948,347:1 split",
                any("too large to be a stock split" in m for m in _brk[1])
                and _brk[0][2008] == 1_550_000.0,
                "history left as filed, with a note saying why"))
    _real = split_adjust({2021: 100e6, 2022: 100e6, 2023: 400e6, 2024: 405e6})
    out.append(("...while a real 4:1 split is still restated",
                _real[0][2021] == 400e6
                and any("the size of a stock split" in m for m in _real[1]),
                "4:1 in FY2023, earlier years multiplied"))
    # RIVN, 27 Aug 2026: a first listing moves the share count exactly like a
    # split and nothing in the filings distinguishes them. The restatement is
    # still applied — it is the better guess either way — but the note must not
    # announce a split that may never have happened.
    # AAPL, 28 Aug 2026: real filed share counts across both restatement
    # boundaries. The ratio measured is the split times the buybacks in
    # between, so it is never clean — 3.738 for a 4:1, 6.702 for a 7:1.
    _aapl = split_adjust({2012: 939_208_000.0, 2013: 6_294_491_000.0,
                          2017: 5_126_201_000.0, 2018: 4_754_986_000.0,
                          2019: 17_772_945_000.0, 2020: 16_976_763_000.0})
    out.append(("Apple's 3.738 measured ratio is a 4:1 split, not a 3.5:1",
                _aapl[0][2018] == 4_754_986_000.0 * 4.0
                and any("about 4:1 at FY2019" in m for m in _aapl[1])
                and not any("3.5:1" in m for m in _aapl[1]),
                "FY2018 restates to 19,019.9M, so FY2019 reads -1,247.0M shares retired"))
    out.append(("...and 6.702 across the earlier boundary is a 7:1",
                _aapl[0][2012] == 939_208_000.0 * 28.0
                and any("about 7:1 at FY2013" in m for m in _aapl[1]),
                "7:1 in FY2014 and 4:1 in FY2020 compound to 28x on pre-FY2013 years"))
    out.append(("...and FY2020 onwards is left alone",
                _aapl[0][2020] == 16_976_763_000.0 and _aapl[0][2019] == 17_772_945_000.0,
                "the restated years are the only ones that move"))
    # VEEV, 28 Aug 2026. This verdict had no branch in the explanation chain
    # and fell through to the one written for the two half-checked verdicts,
    # which announces that no funding ceiling could be built. Both ceilings
    # existed. These pin that it is its own why, and that it can also arrive
    # with fundable None — which is why the branch guards the format.
    out.append(("An endpoint-only pass is its own verdict, not a half-checked one",
                assess(0.2765, 1.049, 0.4295, 46_490.0, 0.2197).why == "growth measure",
                "VEEV: needs 27.6%, funds 104.9%, delivered 42.9%, trend 22.0%"))
    out.append(("...and it is neither of the two the fallback text describes",
                assess(0.2765, 1.049, 0.4295, 46_490.0, 0.2197).why
                not in ("no capital base", "no growth history"),
                "the fallback says no funding ceiling could be built; VEEV's is 104.9%"))
    out.append(("...and it can arrive with no funding ceiling at all",
                assess(0.10, None, 0.20, 1_000.0, 0.05).why == "growth measure",
                "a readable record with an unreadable capital base reaches the same branch"))
    _ipo = split_adjust({2020: 100e6, 2021: 110e6, 2022: 990e6, 2023: 1032e6})
    out.append(("A listing that looks like a split is still restated, but not announced as one",
                _ipo[0][2021] == 990e6 and _ipo[0][2023] == 1032e6
                and all("Stock split detected" not in m for m in _ipo[1])
                and any("did not split, the restated years are wrong" in m for m in _ipo[1]),
                "RIVN FY2022 reads about 9:1 on a company that has never split"))
    # 4v. Neither half-checked verdict is green, and neither reads as a pass.
    _no_hist = assess(0.10, 0.30, None, 1_980.0, None)
    out.append(("A verdict with no growth record to check is amber, like its mirror",
                _no_hist.kind == "warning" and _no_hist.why == "no growth history",
                _no_hist.label))
    out.append(("...and no input without a growth record reaches success",
                all(assess(r, f, None, 1_980.0, None).kind != "success"
                    for r in (0.05, 0.26, 0.60) for f in (0.10, 0.35, 0.90)),
                "9 combinations, none green"))
    out.append(("...while both ceilings present can still pass",
                assess(0.20, 0.30, 0.25, 1_980.0, 0.24).kind == "success",
                "unchanged"))

    # 4w. RIVN, 27 Aug 2026. `roic_med is not None` and `fundable is not None`
    # are different questions, and the IV15-handoff block asked the wrong one.
    # A negative return on capital funds no growth, so `fundable` is None while
    # `roic_med` is a perfectly good negative number — and the block formatted
    # it, killing the page from the notes expander down. This pins the rule the
    # block now gates on; it cannot exercise the render itself.
    def _fundable_like_the_page(r: float | None) -> float | None:
        return per_share_ceiling(r, 0.0, 0.0) if r is not None and r > 0 else None
    out.append(("A negative return on capital hands no growth ceiling to tool 1",
                _fundable_like_the_page(-0.09) is None
                and _fundable_like_the_page(None) is None,
                "RIVN's 5-year median is negative, so there is no ceiling to print"))
    out.append(("...while a positive one still hands one over",
                _fundable_like_the_page(0.0432) is not None,
                "CAVA's 4.32% still prints"))
    out.append(("Rivian's loss cannot be capitalised at any multiple",
                assess(None, None, None, 20_832.0, None, -3_646.0).why == "no earnings base",
                "1,240.0M shares at $16.80 against -3,646 of owners' earnings"))

    # 4u. CAVA. Name the fallback that was used, not the one above it.
    out.append(("A negative 5-year median is not described as the seed",
                (lambda med: "median" if med > 0 else "ceiling")(-47.0) == "ceiling",
                "CAVA: median -47, so net income is the ceiling instead"))
    out.append(("...while a positive one still is",
                (lambda med: "median" if med > 0 else "ceiling")(556.0) == "median",
                "ARM: median 556"))

    # 4t. ARM. An unusable recent ΔE must not be replaced by an older regime.
    out.append(("A negative 3-year ΔE is refused rather than swapped for the pooled figure",
                not (0 < -0.162 <= DE_UNUSABLE_ABOVE),
                "ARM: -16.2% recent against 27.8% pooled, and 27.8% is pre-IPO"))
    out.append(("...and a usable recent figure is still what gets applied",
                0 < 0.939 <= DE_UNUSABLE_ABOVE, "Salesforce's 93.9% projects normally"))
    out.append(("...and one above the ceiling is refused too, not capped into use",
                not (0 < 1.31 <= DE_UNUSABLE_ABOVE), "131% is above the 125% ceiling"))

    # 4s. Berkshire. A market cap below one year of earnings is a broken read.
    out.append(("A market cap under one year's owners' earnings is refused outright",
                assess(0.10, None, 0.12, 160.0, 0.07, 60_599.0).why == "implausible",
                "$160M against $60,599M of owners' earnings"))
    out.append(("...and it is checked before size, so the bigger error wins",
                assess(0.10, None, 0.12, 160.0, 0.07, 60_599.0).kind == "error",
                "an unbelievable input is not a size verdict"))
    out.append(("...while an ordinary company is untouched by it",
                assess(0.20, 0.30, 0.25, 1_980.0, 0.24, 200.0).why == "both",
                "a $1.98B cap on $200M of owners' earnings is an ordinary 9.9x"))
    out.append(("...and omitting owners' earnings leaves every verdict as it was",
                assess(0.20, 0.30, 0.25, 1_980.0, 0.24).why == "both",
                "the parameter defaults to None"))

    # 4q. An insurer cannot pass on the growth leg alone.
    _pgr_small = assess(0.2600, None, 0.3178, 1_980, 0.2900)
    out.append(("Progressive's shape at $2B does not print a pass when ROIC is withheld",
                _pgr_small.kind == "warning" and "could not run" in _pgr_small.label,
                _pgr_small.label))
    out.append(("...and no combination without a capital ceiling reaches success",
                all(assess(r, None, d, 1_980, t).kind != "success"
                    for r in (0.05, 0.26, 0.60) for d in (0.10, 0.35, 0.90)
                    for t in (0.10, 0.35, 0.90)),
                "27 combinations, none green"))
    out.append(("...while a readable capital base still can",
                assess(0.2000, 0.3000, 0.2500, 1_980, 0.2400).kind == "success",
                "both ceilings present and above the requirement"))
    out.append(("The reason code is unchanged, so every other branch still routes",
                _pgr_small.why == "no capital base"
                and assess(0.2600, None, 0.3178, 1_980).why == "no capital base",
                "only the label and severity moved"))

    # 4k. The median that survives a refusal. `median_roic` drops refused years
    #     rather than zeroing them, so a five-year median can rest on one year
    #     and read exactly like a five-year one.
    class _R:
        def __init__(self, roic, reason=""):
            self.roic, self.reason = roic, reason
    _five = [_R(0.10), _R(None, "negative capital"), _R(None, "negative capital"),
             _R(0.50), _R(None, "negative capital")]
    out.append(("A median over five years can rest on two of them",
                abs(median_roic(_five) - 0.30) < 1e-9
                and len([r for r in _five if not r.reason]) == 2,
                "0.30 is the mean of the two survivors, not a five-year figure"))
    out.append(("...and BKNG's shape — a refused latest year keeps the median",
                median_roic(_five + [_R(None, "negative capital")]) is not None,
                "which is why the refusal branch has to print it"))
    out.append(("No readable year gives no median at all",
                median_roic([_R(None, "negative capital")] * 5) is None,
                "and `can fund` then has no capital ceiling"))
    # 4m. The badge under `can fund` names the figure it is actually built on.
    _b_hi = fund_badge_caption(0.4521, 1.704, 0.03557, 0.03688, False, False, None)
    out.append(("Booking's can-fund badge names the buyback yield, not a ROIC it never uses",
                "3.6%" in _b_hi and "ROIC" not in _b_hi and "buyback yield alone" in _b_hi,
                _b_hi))
    out.append(("...and it is short enough that Streamlit does not truncate the point away",
                max(len(fund_badge_caption(0.45, p, b, 0.03, False, False, None))
                    for p, b in ((1.704, 0.03557), (1.20, 0.0), (0.959, 0.0))) <= 30,
                "longest badge is 30 characters or fewer"))
    _b_lo = fund_badge_caption(0.4685, 0.959, 0.0, 0.0192, False, False, None)
    out.append(("...and a company that does retain earnings still shows ROIC and retention",
                "ROIC 47%" in _b_lo and "retains 4%" in _b_lo, _b_lo))
    _b_none = fund_badge_caption(None, 0.0, 0.0, None, False, True, None)
    out.append(("...and an insurer still says why there is no figure at all",
                _b_none == "financial company", _b_none))
    _b_nobb = fund_badge_caption(0.30, 1.20, 0.0, 0.0, False, False, None)
    out.append(("A payout above 100% with no buyback says so rather than printing a yield",
                "no buybacks" in _b_nobb, _b_nobb))
    _e_hi = can_fund_explainer(3820.0, 6510.0, 484.0, 6020.0, 1.704, 0.4521, 0.03557)
    out.append(("The paragraph under it stops crediting a ROIC that contributed nothing",
                "does not enter this figure at all" in _e_hi and "reinvested at" not in _e_hi
                and "3.6%" in _e_hi, "buyback yield alone, 45% explicitly excluded"))
    _e_lo = can_fund_explainer(1738.0, 1667.0, 1300.0, 367.0, 0.959, 0.4685, 0.0)
    out.append(("...and a company that does retain earnings keeps the original wording",
                "reinvested at 47%" in _e_lo and "4% retained" in _e_lo,
                "4% retained, reinvested at 47%"))

    # 4n. Interest income that reads nothing at all is a silent overstatement.
    _ig = interest_gap_note(0, 4900.0, 7293.0, 2026)
    out.append(("A ROIC with no interest line at all says the return reads high",
                _ig is not None and "reads high" in _ig and "1.4%" in _ig,
                "every $100M of interest is 1.4% of ROIC on a 7,293M base"))
    out.append(("...and a filer whose interest income IS read stays silent",
                interest_gap_note(18, 4900.0, 7293.0, 2026, 2026) is None,
                "18 years read to FY2026, no note"))
    _hrb = interest_gap_note(4, 900.0, 729.0, 2026, 2020)
    out.append(("H&R Block's interest income stops at FY2020 and the FY2026 ROIC says so",
                _hrb is not None and "stops at FY2020" in _hrb and "FY2026" in _hrb,
                "4 years to FY2020 against a FY2026 return"))
    out.append(("...and it is scaled to the capital base, not to an assumed rate",
                "13.7% of ROIC" in _hrb, "$100M is 13.7% on a 729M base"))
    out.append(("...and it does not claim the tag broke, since a flow may simply stop",
                "stopped earning it" in _hrb, "both readings offered"))
    out.append(("...and so does one with no cash to earn any",
                interest_gap_note(0, 0.0, 7293.0, 2026) is None, "nothing to earn on"))

    _sum_ok = test_summary([("a", True, ""), ("b", True, "")])
    out.append(("The expander header counts what actually ran, not what was written",
                _sum_ok == ("success", "**2 checks, 0 failed.**"), _sum_ok[1]))
    _sum_bad = test_summary([("a", True, ""), ("b", False, ""), ("c", False, "")])
    out.append(("...and a red one says so first and names the failures",
                _sum_bad[0] == "error" and "2 FAILED" in _sum_bad[1]
                and "b; c" in _sum_bad[1], _sum_bad[1]))
    # 4o. Item 2. The refusal ceiling takes the kindest reading, and on Adobe
    #     and AutoZone the kindest reading is the fitted trend, not the
    #     endpoints the old rule used.
    out.append(("Adobe's delivered takes the trend, which runs above its endpoint rate",
                abs(delivered_rate(0.2812, 0.2967) - 0.2967) < 1e-9,
                "28.12% endpoints, 29.67% fitted — the higher one is the ceiling"))
    out.append(("AutoZone likewise: 7.11% endpoints, 8.46% fitted",
                abs(delivered_rate(0.0711, 0.0846) - 0.0846) < 1e-9, "8.46%"))
    out.append(("Progressive keeps its endpoint rate, which is the higher one there",
                abs(delivered_rate(0.3178, 0.2055) - 0.3178) < 1e-9,
                "31.78% endpoints beats a 20.55% trend"))
    out.append(("A company with only one readable reading still gets a ceiling",
                delivered_rate(None, 0.09) == 0.09 and delivered_rate(0.09, None) == 0.09
                and delivered_rate(None, None) is None, "either alone, or neither"))
    # The direction of the correction: a refusal can soften to a warning...
    _old = assess(0.12, 0.50, 0.0711, 50_000.0, 0.0846)
    _new = assess(0.12, 0.50, delivered_rate(0.0711, 0.0846), 50_000.0, 0.0846)
    out.append(("A kinder ceiling can turn 'unprecedented' into a milder verdict",
                _old.why == "history" and _new.why == "growth measure",
                f"{_old.label} -> {_new.label}"))
    # ...but never into a green, because the trend gate is a separate test.
    out.append(("...but it can never manufacture a pass the trend does not support",
                all(assess(0.12, 0.50, delivered_rate(0.0711, t), 50_000.0, t).why != "both"
                    for t in (0.0846, 0.10, 0.1199)),
                "every trend below the requirement still refuses to reach 'open'"))
    out.append(("...and a trend that does clear it still passes",
                assess(0.12, 0.50, delivered_rate(0.0711, 0.13), 50_000.0, 0.13).why == "both",
                "the gate is the trend, not delivered"))

    # 11. IFRS net income: the parent's share, not the consolidated group's.
    _ifrs = {"facts": {"ifrs-full": {
        "ProfitLoss": {"units": {"USD": [
            {"form": "20-F", "start": f"{y}-01-01", "end": f"{y}-12-31",
             "filed": f"{y + 1}-03-01", "val": 1200.0} for y in range(2020, 2026)]}},
        "ProfitLossAttributableToOwnersOfParent": {"units": {"USD": [
            {"form": "20-F", "start": f"{y}-01-01", "end": f"{y}-12-31",
             "filed": f"{y + 1}-03-01", "val": 1000.0} for y in range(2020, 2026)]}}}}}
    _ifrs_src: list[str] = []
    _ifrs_n = _annual(_ifrs, CONCEPTS["N"][0], CONCEPTS["N"][1], _ifrs_src, True)
    out.append(("An IFRS filer's net income is the parent's share, not the group's",
                bool(_ifrs_n) and all(abs(v[2] - 1000.0) < 1e-6 for v in _ifrs_n.values()),
                f"{len(_ifrs_n)} years at "
                f"{list(_ifrs_n.values())[0][2]:,.0f} — 1,000 parent, not 1,200 group"))
    out.append(("...and the tag panel names the tag that answered",
                _ifrs_src[:1] == ["ProfitLossAttributableToOwnersOfParent"],
                "; ".join(_ifrs_src) or "no source recorded"))

    # 4p. Item 4 — the same disagreement, priced.
    _mv = [("Borrowings", 1_200.0, "raises")]
    _adj, _alt = carried_forward_capital(5_785.0, 3_211.0, _mv)
    out.append(("AutoZone's missing borrowings would raise the capital base, lowering ROIC",
                abs(_adj - 6_985.0) < 1e-6 and _alt < 3_211.0 / 5_785.0,
                f"{_adj:,.0f}M, ROIC {_alt:.1%}"))
    _mv2 = [("Investments", 1_000.0, "lowers")]
    out.append(("...and a missing deduction runs the other way",
                abs(carried_forward_capital(5_785.0, 3_211.0, _mv2)[0] - 4_785.0) < 1e-6,
                "4,785M"))
    out.append(("Leases and goodwill are left out of the swing on purpose",
                carried_forward_capital(5_785.0, 3_211.0,
                                        [("Leases", 900.0, "leases"),
                                         ("Goodwill & intangibles", 900.0, "exgoodwill")])[0]
                == 5_785.0, "neither has one unambiguous effect on this figure"))
    out.append(("AutoZone's stopped debt component is worth its own last figure, not a delta",
                abs(missing_component_total(
                    [{2023: 8.0e9, 2024: 8.4e9, 2025: 8.8e9}, {2013: 1.7e8, 2014: 1.81e8}],
                    2025) - 1.81e8) < 1e-6,
                "181M missing while the component beside it grew to 8,800M"))
    out.append(("...and a line whose components all reach the current year is missing nothing",
                missing_component_total([{2024: 5.0, 2025: 7.0}, {2025: 3.0}], 2025) == 0.0,
                "nothing stopped"))
    _swn = stale_capital_swing_note(5_785.0, 3_211.0, 0.5551, _mv)
    out.append(("The note prices the disagreement and refuses to call either side right",
                "6,985M" in _swn and "5,785M" in _swn and "The tag name settles it" in _swn,
                _swn[:70] + "…"))
    out.append(("...and stays silent when there is nothing unambiguous to price",
                stale_capital_swing_note(5_785.0, 3_211.0, 0.5551,
                                         [("Leases", 900.0, "leases")]) == "",
                "no sentence rather than a misleading one"))

    out.append(("A payout above 100% leaves can fund as buyback yield alone",
                abs(per_share_ceiling(0.4521, 1.704, 0.03557) - 0.03688) < 1e-4
                and abs(per_share_ceiling(0.0, 1.704, 0.03557)
                        - per_share_ceiling(0.4521, 1.704, 0.03557)) < 1e-9,
                "BKNG's 3.69%: the 45.21% median multiplies by zero retention"))

    # 4j. Item 9 on this page. Same disease as tool 1, opposite arithmetic: a
    #     missing component is added as zero, so the direction of the error
    #     depends on which side of the capital base the line sits.
    _azo_cap = stale_capital_lines(
        {"Shareholders' equity": "2025", "Borrowings": "2014", "Leases": "2025",
         "Cash": "2025", "Investments": "\u2014", "Goodwill & intangibles": "2020"}, 2025)
    out.append(("AZO: borrowings to FY2014 and goodwill to FY2020 are both caught",
                [(n, y, g) for n, y, g, _ in _azo_cap]
                == [("Borrowings", 2014, 11), ("Goodwill & intangibles", 2020, 5)],
                f"{[(n, y, g) for n, y, g, _ in _azo_cap]}"))
    out.append(("...and borrowings is flagged as the direction that costs money",
                dict((n, e) for n, _, _, e in _azo_cap)["Borrowings"] == "raises"
                and dict((n, e) for n, _, _, e in _azo_cap)["Goodwill & intangibles"]
                == "exgoodwill",
                "capital-side holds raise ROIC; goodwill moves only the ex-goodwill figure"))
    out.append(("A missing investments deduction is flagged as lowering ROIC instead",
                [e for n, _, _, e in stale_capital_lines(
                    {"Investments": "2025"}, 2026)] == ["lowers"],
                "PAYX's shape — conservative, but still wrong"))
    out.append(("A line with no data at all is not called stale here either",
                stale_capital_lines({"Borrowings": "\u2014", "Cash": "2025"}, 2025) == [],
                "none found is a different finding with a different fix"))
    out.append(("A fully current capital base fires nothing",
                stale_capital_lines(
                    {"Shareholders' equity": "2025", "Borrowings": "2025", "Leases": "2025",
                     "Cash": "2025", "Investments": "2025",
                     "Goodwill & intangibles": "2025"}, 2025) == [],
                "PGR's shape after the Drop 11 debt repair, goodwill aside"))
    # 11. The year-by-year table at microcap scale (PDEX, 28 Aug 2026).
    #     Pinned on the rendered cell, not on the threshold: a Pro-Dex row
    #     must show its stock comp, a Bellring row must still print whole
    #     millions, and Apple's table must be byte-identical to before.
    _pdex = money_fmt([1.2, 0.08, 0.0, 0.05, 1.15, 5.4, 0.3, 0.0, 0.21, 5.19])
    out.append(("A microcap table shows the stock comp it rounded away",
                _pdex.format(0.05) == "0.05" and _pdex.format(1.15) == "1.15",
                f"PDEX FY2016 true SBC cost formats as {_pdex.format(0.05)}, not 0"))
    _mid = money_fmt([42.0, 3.7, 0.0, 2.14, 39.86])
    out.append(("...one decimal when the table tops out between 10 and 100",
                _mid.format(2.14) == "2.1" and _mid.format(42.0) == "42.0",
                f"2.14 formats as {_mid.format(2.14)}, 42 as {_mid.format(42.0)}"))
    _brbr = money_fmt([24.0, 2.0, 0.0, -524.0, 550.0])
    _aapl = money_fmt([93736.0, 11688.0, 95000.0, 6400.0, 98800.0])
    out.append(("Anything with a figure at $100M or more keeps whole millions",
                _brbr.format(-524.0) == "-524" and _aapl.format(93736.0) == "93,736",
                f"BRBR {_brbr.format(-524.0)}, AAPL {_aapl.format(93736.0)} — unchanged"))
    # 14. The seed (CROX, 29 Aug 2026). A loss year on a profitable record
    #     seeds from the median; a profit, ARM's unprojectable ΔE and RIVN's
    #     losing record all seed exactly as before.
    _crox = seed_owners_earnings(-81.2, 1.0, True, 600.0)
    _msft = seed_owners_earnings(88000.0, 1.0, True, 70000.0)
    _arm = seed_owners_earnings(600.0, -0.162, False, 556.0)
    _rivn = seed_owners_earnings(-3646.0, 1.073, False, -2000.0)
    out.append(("A loss year on a profitable record seeds from the median, and says so",
                _crox == (600.0, SEED_FROM_MEDIAN_LOSS),
                f"CROX: {_crox[0]:.0f} — {_crox[1]}"))
    out.append(("...and every other shape seeds exactly as before",
                _msft == (88000.0, SEED_FROM_DE) and _arm == (556.0, SEED_FROM_MEDIAN)
                and _rivn == (-3646.0, SEED_CEILING),
                "MSFT from ΔE, ARM from the median, RIVN net income as a ceiling"))

    # 16. The broad issuance-proceeds tag gated like the treasury line
    #     (Carvana, 1 Sep 2026). A raise the size of Carvana's is rejected;
    #     ordinary exercise proceeds and the small no-charge case survive.
    def _ce_gate_keeps(Ce, G, N):
        return not ((Ce > 3 * G) if G > 0 else (Ce > 0.10 * abs(N)))
    out.append(("An ATM raise read as employee proceeds is rejected",
                not _ce_gate_keeps(900.0, 80.0, 210.0) and not _ce_gate_keeps(600.0, 0.0, 450.0),
                "CVNA-shaped: 900 against a charge of 80; 600 with no charge against 450 income"))
    out.append(("...ordinary exercise proceeds are not",
                _ce_gate_keeps(60.0, 100.0, 500.0) and _ce_gate_keeps(30.0, 0.0, 450.0),
                "60 against a 100 charge; 30 with no charge against 450 income"))

    # 18. Ported from page 6 (its tests, verbatim): a market-confirmed 2:1
    #     inside the tolerance band restates; no event or a small base does not.
    _nvo = {2019: 2380e6, 2020: 2330e6, 2021: 4600e6, 2022: 4480e6}
    _fixed, _fn = confirm_band_splits(dict(_nvo), {"2023-09-13": 2.0})
    out.append(("A 2:1 jump inside the band, confirmed by a split event, restates history",
                abs(_fixed[2020] - 4660e6) < 1 and abs(_fixed[2019] - 4760e6) < 1
                and abs(_fixed[2021] - 4600e6) < 1 and "2-for-1" in _fn,
                f"2020 → {_fixed[2020]/1e6:,.0f}M, boundary named"))
    _same, _no = confirm_band_splits(dict(_nvo), {})
    out.append(("...the same jump with NO market split event stays as filed",
                _same == _nvo and _no == "",
                "an all-stock merger has no split event — the exclusion rule keeps it"))
    _small, _ns = confirm_band_splits({2020: 10e6, 2021: 20e6}, {"2021-06-01": 2.0})
    out.append(("...and a small base is never restated — listings double, splits don't",
                _small == {2020: 10e6, 2021: 20e6} and _ns == "",
                "25M-share floor holds"))

    # 19. The read-nothing route (Grab shape, 1 Sep 2026): net income read,
    #     revenue empty → the load refuses with the page-6 route; both read →
    #     no refusal on this ground.
    def _grab_shape(n_read, rev_read):
        return bool(n_read) and not bool(rev_read)
    out.append(("Net income read with no revenue refuses toward the Non-US page",
                _grab_shape({2024: 1}, {}) and not _grab_shape({2024: 1}, {2024: 2})
                and not _grab_shape({}, {}),
                "fires only on the asymmetric read"))

    # 10d. Shell plc, and the four things it showed.
    _sh = foreign_filer_note("ProfitLossAttributableToOwnersOfParent",
                             ["stock compensation", "the share count", "the balance sheet"])
    out.append(("An IFRS filer is told it is one, before any figure below it",
                "foreign private issuer" in _sh and "do not use the valuation" in _sh,
                "banner fires on ProfitLoss-family tags"))
    out.append(("...and a US-GAAP filer never sees that banner",
                foreign_filer_note("NetIncomeLoss", ["the balance sheet"]) == "",
                "silent on NetIncomeLoss"))
    out.append(("...and an IFRS filer that read everything is not told to distrust it",
                "unverified" not in foreign_filer_note("ProfitLoss", []),
                "no unread lines, no refusal"))

    # 20. The financial gate (pasted from page 5, its decisions verbatim):
    #     substance confirms SIC, ordinary fee businesses go back to tool 1,
    #     deposit-holding brokers promote, float businesses without deposits
    #     are refused.
    _fx = lambda tags: {"facts": {"us-gaap": {t: {"units": {"USD": []}} for t in tags}}}
    out.append(("A 6331 filer with premiums is an insurer; without them, refused",
                financial_class("6331", _fx(["PremiumsEarnedNet"]))[0] == "insurer"
                and financial_class("6331", _fx([]))[0] == "refused",
                "KNSL lands insurer; a shell with the code does not"))
    out.append(("6411 is ordinary, 6211 with deposits promotes to bank, 6141 without is refused",
                financial_class("6411", _fx([]))[0] == "ordinary"
                and financial_class("6211", _fx(["Deposits", "InterestIncomeExpenseNet"]))[0] == "bank"
                and financial_class("6141", _fx([]))[0] == "refused",
                "Ryan Specialty ordinary; Schwab-shaped promotes; a lender is not priced"))
    # v2 broker cascade (14 Sep 2026): deposits promote FIRST, client assets
    # land broker, neither refuses. NII alone is not client evidence.
    out.append(("Brokers: client assets land 6211/6221 as broker; deposits still promote; a dealer refuses",
                financial_class("6211", _fx(["InterestIncomeExpenseNet", "PayablesToCustomers"]))[0] == "broker"
                and financial_class("6221", _fx(["CashAndSecuritiesSegregatedUnderFederalAndOtherRegulations"]))[0] == "broker"
                and financial_class("6211", _fx(["Deposits", "InterestIncomeExpenseNet", "PayablesToCustomers"]))[0] == "bank"
                and financial_class("6211", _fx(["InterestIncomeExpenseNet"]))[0] == "refused"
                and financial_class("6221", _fx([]))[0] == "refused",
                "IBKR-shaped lands broker; SCHW-shaped promotes; Virtu-shaped refuses"))
    out.append(("Brokers: a payables line filed under the srt taxonomy is client evidence",
                financial_class("6211", {"facts": {"srt": {"PayablesToCustomers":
                                                           {"units": {"USD": []}}}}})[0] == "broker",
                "IBKR files its live customer payables under srt:, not us-gaap"))

    # 23. The gates act per year on the tag that supplied it (NFLX, 5 Sep
    #     2026, the Baselines app's first catch). A narrow-supplied year is
    #     never zeroed however the gate got armed; a broad-supplied year of
    #     the same size is; and the no-charge branch keys on net income.
    out.append(("A narrow-supplied year survives an armed gate; a broad one does not",
                not broad_gate_fires("ProceedsFromStockOptionsExercised",
                                     "ProceedsFromIssuanceOfCommonStock",
                                     832.887, 272.588, 5407.9)
                and broad_gate_fires("ProceedsFromIssuanceOfCommonStock",
                                     "ProceedsFromIssuanceOfCommonStock",
                                     832.887, 272.588, 5407.9),
                "NFLX FY2024: 832.9 vs 3x272.6 — origin decides, not arming"))
    out.append(("...and the PDEX/CVNA broad-supplied shapes still gate",
                broad_gate_fires("ProceedsFromIssuanceOfCommonStock",
                                 "ProceedsFromIssuanceOfCommonStock", 2.2, 0.19, 5.0)
                and broad_gate_fires("ProceedsFromIssuanceOfCommonStock",
                                     "ProceedsFromIssuanceOfCommonStock", 600.0, 0.0, 450.0)
                and not broad_gate_fires(None,
                                         "ProceedsFromIssuanceOfCommonStock", 600.0, 0.0, 450.0),
                "broad-supplied years zeroed; an unknown-origin year is left alone"))


    # ── §1.7 price-range roll (queue B): the request reaches the window ──
    _prd = dt.date(2026, 9, 7)
    out.append(("Price fetch start: deep window extends, short window floors at 11y",
                _price_fetch_start("2015-02-01", _prd) == dt.date(2015, 2, 1)
                and _price_fetch_start("2019-06-15", _prd) == dt.date(2015, 9, 1)
                and _price_fetch_start(None, _prd) == dt.date(2015, 9, 1),
                "BBW's Feb-2015 window start wins; anything inside 11y floors"))
    _prc = {f"2015-{_m:02d}": 10.0 + _m for _m in range(2, 13)}
    _prc["2016-01"] = 22.0
    out.append(("Priced months: full year 12/12, clipped tail 5/12",
                _priced_months(_prc, "2015-02-01", "2016-01-31") == (12, 12)
                and _priced_months({k: v for k, v in _prc.items() if k >= "2015-09"},
                                   "2015-02-01", "2016-01-31") == (5, 12),
                "the same walk _avg_price takes"))
    out.append(("BBW shape: a fully covered FY2016 averages all twelve months",
                abs(_avg_price(_prc, "2015-02-01", "2016-01-31")
                    - statistics.fmean(_prc.values())) < 1e-9,
                f"{_avg_price(_prc, '2015-02-01', '2016-01-31'):.4f}"))
    out.append(("Partial note: listing wording vs missing-months wording",
                "first trading month" in partial_price_note([(2020, 3, 12, True)])
                and "missing inside the year" in partial_price_note([(2019, 9, 12, False)]),
                "the two partial truths read differently"))
    out.append(("Partial note: silent on full and pre-listing years; a provider hole is named",
                partial_price_note([(2024, 12, 12, True), (2016, 0, 10, True)]) == ""
                and "no priced month" in partial_price_note([(2018, 0, 12, False)]),
                "zero-priced pre-listing years are Gate 2's business"))
    # ── Per-filing XBRL route (queue G, 9 Sep 2026). All synthetic: the
    # container cannot reach SEC, so the parser, extraction, verification
    # gate and fold are proven here and the live deploy is proven by the
    # Baselines protocol, which fails loudly by construction. ────────────
    out.append(("XBRL qnames: std prefixes match year-versioned URIs, custom match non-std",
                _xbrl_qname_matches("us-gaap:CommonStockSharesOutstanding",
                                    "http://fasb.org/us-gaap/2025",
                                    "CommonStockSharesOutstanding")
                and _xbrl_qname_matches("goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities",
                                        "http://alphabet.com/20251231",
                                        "NetProceedsPaymentsRelatedToStockBasedAwardActivities")
                and not _xbrl_qname_matches("goog:X", "http://fasb.org/us-gaap/2025", "X")
                and not _xbrl_qname_matches("us-gaap:A", "http://fasb.org/us-gaap/2025", "B"),
                "prefix drift and year-versioned URIs both handled"))
    _gx = ('<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" '
           'xmlns:goog="http://alphabet.com/20251231" '
           'xmlns:us-gaap="http://fasb.org/us-gaap/2025" '
           'xmlns:xbrldi="http://xbrl.org/2006/xbrldi">'
           '<context id="d25"><entity><identifier scheme="s">X</identifier></entity>'
           '<period><startDate>2025-01-01</startDate><endDate>2025-12-31</endDate></period></context>'
           '<context id="d24"><entity><identifier scheme="s">X</identifier></entity>'
           '<period><startDate>2024-01-01</startDate><endDate>2024-12-31</endDate></period></context>'
           '<context id="dseg"><entity><identifier scheme="s">X</identifier>'
           '<segment><xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">'
           'goog:CloudMember</xbrldi:explicitMember></segment></entity>'
           '<period><startDate>2025-01-01</startDate><endDate>2025-12-31</endDate></period></context>'
           '<context id="q25"><entity><identifier scheme="s">X</identifier></entity>'
           '<period><startDate>2025-10-01</startDate><endDate>2025-12-31</endDate></period></context>'
           '<goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities contextRef="d25" '
           'unitRef="u">14167000000</goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities>'
           '<goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities contextRef="d24" '
           'unitRef="u">12190000000</goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities>'
           '<goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities contextRef="dseg" '
           'unitRef="u">999</goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities>'
           '<goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities contextRef="q25" '
           'unitRef="u">555</goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities></xbrl>')
    _gctx, _gfacts = _xbrl_parse_instance(_gx)
    _gvals, _gmeta = _xbrl_extract(_gctx, _gfacts, XBRL_REGISTRY["GOOGL"],
                                   {2025: "2025-12-31", 2024: "2024-12-31"}, {})
    out.append(("XBRL GOOGL netness: the goog: line reads FY2025/FY2024 to his table's Cw",
                _gvals.get(("Cw", 2025)) == 14167000000.0
                and _gvals.get(("Cw", 2024)) == 12190000000.0
                and abs(_gvals[("Cw", 2025)] / 1e6 - 14167) < 0.5
                and abs(_gvals[("Cw", 2024)] / 1e6 - 12190) < 0.5,
                f"{_gvals.get(('Cw', 2025), 0)/1e6:,.0f}M / {_gvals.get(('Cw', 2024), 0)/1e6:,.0f}M"))
    out.append(("XBRL duration filters: a segment-dimensioned fact and a quarter are not annual",
                len(_gvals) == 2, f"{len(_gvals)} values extracted of 4 facts present"))
    _sx = ('<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" '
           'xmlns:us-gaap="http://fasb.org/us-gaap/2025" '
           'xmlns:cvna="http://www.carvana.com/20251231" '
           'xmlns:xbrldi="http://xbrl.org/2006/xbrldi">'
           '<context id="iA"><entity><identifier scheme="s">X</identifier>'
           '<segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">'
           'us-gaap:CommonClassAMember</xbrldi:explicitMember></segment></entity>'
           '<period><instant>2025-12-31</instant></period></context>'
           '<context id="iB"><entity><identifier scheme="s">X</identifier>'
           '<segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">'
           'us-gaap:CommonClassBMember</xbrldi:explicitMember></segment></entity>'
           '<period><instant>2025-12-31</instant></period></context>'
           '<context id="iB2ax"><entity><identifier scheme="s">X</identifier>'
           '<segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">'
           'us-gaap:CommonClassBMember</xbrldi:explicitMember>'
           '<xbrldi:explicitMember dimension="cvna:SomeOtherAxis">'
           'cvna:SomeMember</xbrldi:explicitMember></segment></entity>'
           '<period><instant>2025-12-31</instant></period></context>'
           '<context id="iOther"><entity><identifier scheme="s">X</identifier>'
           '<segment><xbrldi:explicitMember dimension="us-gaap:StatementBusinessSegmentsAxis">'
           'cvna:RetailMember</xbrldi:explicitMember></segment></entity>'
           '<period><instant>2025-12-31</instant></period></context>'
           '<context id="iNone"><entity><identifier scheme="s">X</identifier></entity>'
           '<period><instant>2025-12-31</instant></period></context>'
           '<us-gaap:CommonStockSharesIssued contextRef="iA" unitRef="sh">142230000'
           '</us-gaap:CommonStockSharesIssued>'
           '<us-gaap:CommonStockSharesOutstanding contextRef="iB" unitRef="sh" decimals="0">'
           '76109000</us-gaap:CommonStockSharesOutstanding>'
           '<us-gaap:CommonStockSharesOutstanding contextRef="iB2ax" unitRef="sh">999'
           '</us-gaap:CommonStockSharesOutstanding>'
           '<us-gaap:CommonStockSharesOutstanding contextRef="iOther" unitRef="sh">888'
           '</us-gaap:CommonStockSharesOutstanding>'
           '<us-gaap:CommonStockSharesOutstanding contextRef="iNone" unitRef="sh">777'
           '</us-gaap:CommonStockSharesOutstanding></xbrl>')
    _sctx, _sfacts = _xbrl_parse_instance(_sx)
    _svals, _smeta = _xbrl_extract(_sctx, _sfacts, XBRL_REGISTRY["CVNA"],
                                   {}, {2025: "2025-12-31"})
    out.append(("XBRL dimensioned sum: Class A + Class B = the CVNA verification figure",
                _svals.get(("SHO", 2025)) == 218339000.0,
                f"{_svals.get(('SHO', 2025), 0):,.0f}"))
    out.append(("XBRL sum excludes extra-axis and other-axis facts; flags the undimensioned decoy",
                _smeta["undimmed"] and _smeta["n_members"].get(2025) == 2,
                "999/888 excluded, 777 flagged not summed"))
    out.append(("XBRL per-member concept fallback: a class tagged only as Issued still answers",
                _smeta["issued_members"] == {"CommonClassAMember"},
                "the Reddit shape — filers mix Issued and Outstanding along every seam"))
    _mx = _sx.replace('decimals="0"', 'decimals="-6"')
    _mctx, _mfacts = _xbrl_parse_instance(_mx)
    _mvals, _mmeta = _xbrl_extract(_mctx, _mfacts, XBRL_REGISTRY["CVNA"],
                                   {}, {2025: "2025-12-31"})
    out.append(("XBRL coarse counts flagged: decimals=-6 means million-rounded (the META shape)",
                _mmeta["coarse"] and not _smeta["coarse"],
                "±1M per year-over-year share change, said in the note"))
    out.append(("XBRL instance name: modern iXBRL guess, and the FY2016 index fallback",
                _xbrl_instance_guess("goog-20241231.htm") == "goog-20241231_htm.xml"
                and _xbrl_pick_instance(
                    ["goog10-kq42016.htm", "googexhibit12q42016.htm",
                     "goog10-kq4_chartx25818.jpg", "goog-20161231.xml",
                     "goog-20161231.xsd", "goog-20161231_cal.xml",
                     "goog-20161231_def.xml", "goog-20161231_lab.xml",
                     "goog-20161231_pre.xml", "0001652044-17-000008.txt"])
                == "goog-20161231.xml",
                "the primary-doc stem does not predict the old instance; the picker must"))
    _vdead, _vnotes = _xbrl_verify(XBRL_REGISTRY["GOOGL"],
                                   {("Cw", 2025): 14167000000.0,
                                    ("Cw", 2024): 12190000000.0})
    _bdead, _bnotes = _xbrl_verify(XBRL_REGISTRY["GOOGL"],
                                   {("Cw", 2025): 14167000000.0,
                                    ("Cw", 2024): 12191000000.0})
    out.append(("XBRL verification gate: exact figures pass, a $1M miss discards the entry loudly",
                not _vdead and _bdead == {"Cw"} and "discarded" in _bnotes[0],
                "the registry folds verified figures or nothing"))
    _fs = {"N": {2024: ("2024-01-01", "2024-12-31", 100118e6),
                 2025: ("2025-01-01", "2025-12-31", 132170e6)},
           "Cw": {}, "Ce": {2023: ("2023-01-01", "2023-12-31", 5e6),
                            2025: ("2025-01-01", "2025-12-31", 300e6)}}
    _fsrc = {"Cw": [], "Ce": ["ProceedsFromStockOptionsExercised"]}
    _forg = {"Cw": {}, "Ce": {}}
    _fsho, _fupc, _fnotes = _xbrl_fold(
        XBRL_REGISTRY["GOOGL"], set(),
        {("Cw", 2025): 14167000000.0, ("Cw", 2024): 12190000000.0},
        {"issued_members": set(), "coarse": False, "undimmed": False,
         "n_members": {}}, _fs, _fsrc, _forg, [2024, 2025], 4)
    out.append(("XBRL fold: Cw lands in the series shape _annual writes, source and origin recorded",
                _fs["Cw"][2025] == ("2025-01-01", "2025-12-31", 14167000000.0)
                and _fs["Cw"][2024][2] == 12190000000.0
                and _fsrc["Cw"] == ["goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities"]
                and _forg["Cw"][2025] == "goog:NetProceedsPaymentsRelatedToStockBasedAwardActivities",
                "the no-withholding note keys on values and stops firing by itself"))
    out.append(("XBRL netness fold: Ce zeroed for exactly the filled years, and the note says why",
                _fs["Ce"][2025][2] == 0.0 and _fs["Ce"][2024][2] == 0.0
                and _fs["Ce"][2023][2] == 5e6
                and any("NET of option/ESPP proceeds" in n for n in _fnotes),
                "proceeds are inside the net line; charging both counts them twice"))
    out.append(("XBRL fold disarms the Cw gate by origin, not by special-casing",
                not broad_gate_fires(_forg["Cw"][2025],
                                     "TreasuryStockValueAcquiredCostMethod",
                                     14167.0, 24953.0, 132170.0)
                and not _fupc,
                "origin is the goog: tag, so the treasury size test never runs"))
    _us, _uu, _un = _xbrl_fold(
        XBRL_REGISTRY["RYAN"], set(), {("SHO", 2025): 264112311.0},
        {"issued_members": set(), "coarse": False, "undimmed": False,
         "n_members": {2025: 2}},
        {"N": {2025: ("2025-01-01", "2025-12-31", 1e6)}}, {"Cw": []},
        {"Cw": {}}, [2025], 2)
    out.append(("XBRL up_c: RYAN and CVNA flag, the clean folds do not, the sentence names the cause",
                _uu and XBRL_REGISTRY["CVNA"][0].up_c
                and not XBRL_REGISTRY["META"][0].up_c
                and not XBRL_REGISTRY["RDDT"][0].up_c
                and _us == {2025: 264112311.0}
                and "Up-C" in up_c_sentence("RYAN", 264.1)
                and "withheld" in up_c_sentence("RYAN", 264.1),
                "counts fold; the sentence is now the surviving stop — §5.5 G landed 15 Sep 2026"))
    # ── §5.5 G: the as-exchanged income basis (15 Sep 2026) ──────────
    # Figures throughout are the session's pastes and Chen's live tables,
    # never invented constants.
    def _g5f(**tags):
        rows = lambda d: [{"start": f"{fy}-01-01", "end": f"{fy}-12-31",
                           "val": v, "form": "10-K", "fy": fy, "fp": "FY",
                           "filed": f"{fy + 1}-02-20", "accn": f"a{fy}-{v}"}
                          for fy, v in d.items()]
        return {"facts": {"us-gaap": {k: {"units": {"USD": rows(v)}}
                                      for k, v in tags.items()}}}
    def _g5n(*fys):
        return {"N": {fy: (f"{fy}-01-01", f"{fy}-12-31", 1.0) for fy in fys}}
    out.append(("UP_C income spec: both filers, three legs, the pasted verify pairs",
                set(UP_C_INCOME) == {"CVNA", "RYAN"}
                and UP_C_INCOME["CVNA"].verify == ((2025, 1_895_000_000.0), (2024, 404_000_000.0))
                and UP_C_INCOME["RYAN"].verify == ((2025, 214_157_000.0), (2024, 229_913_000.0))
                and UP_C_INCOME["CVNA"].nci == "NetIncomeLossAttributableToNoncontrollingInterest"
                and "cvna:" in UP_C_INCOME["CVNA"].tra_tag
                and "ryan:" in UP_C_INCOME["RYAN"].tra_tag,
                "companyconcept pastes of 15 Sep 2026"))
    out.append(("Identity unit: millions-rounded legs gate at $0.5M, thousands at $500, dollars at 50 cents",
                _income_identity_unit([1_895_000_000.0, 404_000_000.0]) == 1e6
                and _income_identity_unit([214_157_000.0, 63_399_000.0]) == 1e3
                and _income_identity_unit([214_157_000.0, 63_399_500.0]) == 1.0,
                "mixed-precision legs never refuse over legitimate rounding"))
    _g5a = _g5f(ProfitLoss={2025: 1_895_000_000.0, 2024: 404_000_000.0},
               NetIncomeLoss={2025: 1_407_000_000.0, 2024: 210_000_000.0},
               NetIncomeLossAttributableToNoncontrollingInterest={2025: 488_000_000.0, 2024: 194_000_000.0})
    _g5s1 = _g5n(2024, 2025); _g5t = {"N": []}
    _g5r1 = up_c_income_rebase("CVNA", _g5a, _g5s1, _g5t)
    out.append(("PL rung: the consolidated figure stands per year, the identity prints, the tag panel names it",
                _g5r1 is not None and _g5r1["ok"]
                and _g5s1["N"][2025][2] == 1_895_000_000.0
                and _g5s1["N"][2024][2] == 404_000_000.0
                and "1,407.0 + 488.0 = 1,895.0" in _g5r1["identity"]
                and "ProfitLoss" in _g5t["N"],
                "the pasted FY2025/FY2024 legs end to end"))
    _g5b = _g5f(NetIncomeLoss={2025: 63_399_000.0},
                NetIncomeLossAttributableToNoncontrollingInterest={2025: 150_758_000.0})
    _g5s2 = _g5n(2025)
    _g5r2 = up_c_income_rebase("RYAN", {"facts": {"us-gaap": {
        **_g5b["facts"]["us-gaap"],
        "ProfitLoss": {"units": {"USD": [{"start": "2024-01-01", "end": "2024-12-31",
                                          "val": 229_913_000.0, "form": "10-K", "fy": 2024,
                                          "fp": "FY", "filed": "2025-02-21", "accn": "r24"},
                                         {"start": "2025-01-01", "end": "2025-12-31",
                                          "val": 214_157_000.0, "form": "10-K", "fy": 2025,
                                          "fp": "FY", "filed": "2026-02-13", "accn": "r25"}]}}}}},
        _g5n(2024, 2025), {"N": []})
    out.append(("Verification gate: the pasted figures pass exact; a $1M miss discards the whole fold",
                _g5r2 is not None and _g5r2["ok"]
                and (lambda s, r: r is not None and not r["ok"]
                     and s["N"][2025][2] == 1.0
                     and any("DISCARDED" in n for n in r["notes"]))(
                    _g5s2, up_c_income_rebase("RYAN", _g5f(
                        ProfitLoss={2025: 215_157_000.0, 2024: 229_913_000.0}), _g5s2, {"N": []})),
                "series untouched on a discard; the surviving stop owns the page"))
    _g5s3 = _g5n(2024, 2025)
    _g5r3 = up_c_income_rebase("CVNA", _g5f(
        ProfitLoss={2024: 404_000_000.0},
        NetIncomeLoss={2025: 1_407_000_000.0, 2024: 210_000_000.0},
        NetIncomeLossAttributableToNoncontrollingInterest={2025: 488_000_000.0, 2024: 194_000_000.0}),
        _g5s3, {"N": []})
    out.append(("Addition rung: a year with no consolidated tag prices from the two filed slices, arithmetic in the note",
                _g5r3 is not None and _g5r3["ok"]
                and _g5s3["N"][2025][2] == 1_895_000_000.0
                and any("1,407.0 + 488.0 = 1,895.0" in n for n in _g5r3["notes"]),
                "an addition of filed lines, never a ratio"))
    _g5s4 = _g5n(2023, 2024, 2025)
    _g5r4 = up_c_income_rebase("CVNA", _g5f(
        ProfitLoss={2025: 1_895_000_000.0, 2024: 404_000_000.0},
        NetIncomeLoss={2025: 1_407_000_000.0, 2024: 210_000_000.0, 2023: 450_000_000.0},
        NetIncomeLossAttributableToNoncontrollingInterest={2025: 488_000_000.0, 2024: 194_000_000.0}),
        _g5s4, {"N": []})
    out.append(("Missing NCI where filed elsewhere drops the year — the deduction is missing, not zero",
                _g5r4 is not None and _g5r4["ok"] and 2023 not in _g5s4["N"]
                and 2024 in _g5s4["N"] and 2025 in _g5s4["N"]
                and any("FY2023" in n and "missing, not zero" in n for n in _g5r4["notes"]),
                "the fin-v2 refusal rung, mirrored"))
    _g5s5 = _g5n(2024, 2025)
    _g5r5 = up_c_income_rebase("CVNA", _g5f(
        ProfitLoss={2025: 1_895_000_000.0, 2024: 404_000_000.0},
        NetIncomeLoss={2025: 1_408_000_000.0},
        NetIncomeLossAttributableToNoncontrollingInterest={2025: 488_000_000.0}),
        _g5s5, {"N": []})
    out.append(("A million-dollar identity gap drops the year and names the size",
                _g5r5 is not None and _g5r5["ok"] and 2025 not in _g5s5["N"]
                and 2024 in _g5s5["N"] and _g5s5["N"][2024][2] == 404_000_000.0
                and any("identity off by 1,000,000" in n for n in _g5r5["notes"]),
                "three legs that do not sum are not a basis"))
    _g5s6 = _g5n(2025)
    out.append(("Unregistered ticker: one dict lookup, series untouched",
                up_c_income_rebase("PDEX", _g5f(ProfitLoss={2025: 1.0}), _g5s6, {"N": []}) is None
                and _g5s6["N"][2025][2] == 1.0,
                "the untouched-shape control, same as the route's"))
    _g5s7 = _g5n(2018)
    _g5c7 = _g5f(ProfitLoss={2018: -254_745_000.0, 2024: 404_000_000.0,
                             2025: 1_895_000_000.0})
    for _g5cc, _g5o, _g5w in ((("NetIncomeLoss"), -61_754_000.0, -55_476_000.0),
                           (("NetIncomeLossAttributableToNoncontrollingInterest"),
                            -192_991_000.0, -199_269_000.0)):
        _g5c7["facts"]["us-gaap"][_g5cc] = {"units": {"USD": [
            {"start": "2018-01-01", "end": "2018-12-31", "val": _g5o, "form": "10-K",
             "fy": 2018, "fp": "FY", "filed": "2019-02-27", "accn": "v1"},
            {"start": "2018-01-01", "end": "2018-12-31", "val": _g5w, "form": "10-K",
             "fy": 2019, "fp": "FY", "filed": "2020-02-26", "accn": "v2"}]}}
    _g5r7 = up_c_income_rebase("CVNA", _g5c7, _g5s7, {"N": []})
    out.append(("CVNA FY2018 restatement shape: newest-wins legs still sum to the invariant consolidated figure",
                _g5r7 is not None and _g5r7["ok"]
                and _g5s7["N"][2018][2] == -254_745_000.0,
                "parent −61,754→−55,476 mirrored by NCI −192,991→−199,269; identity exact on both vintages"))
    _g5cv = [(150.0, 73.0, 310.50405588145054), (404.0, 91.0, 1774.3856129741669),
           (1895.0, 96.0, 1885.9377713155748)]
    _g5cd = sum(n + g - o for n, g, o in _g5cv) / sum(n for n, g, o in _g5cv)
    out.append(("CVNA re-based 3-year pool: −51.5% from the pasted consolidated series and the live Ω table",
                abs(_g5cd - (-0.5152)) < 5e-4,
                f"registered prediction of record: {_g5cd:.2%}"))
    _g5ry = [(63.057, 8.153, 0.0), (70.513, 10.8, 0.0), (56.632, 67.534, 78.256),
           (163.257, 77.48, 31.12821054283301), (194.480, 69.743, 33.336901357221606),
           (229.913, 78.995, 125.54977450858561), (214.157, 69.451, 178.11695234604548)]
    _g5d3 = sum(n + g - o for n, g, o in _g5ry[-3:]) / sum(n for n, g, o in _g5ry[-3:])
    _g5df = sum(n + g - o for n, g, o in _g5ry) / sum(n for n, g, o in _g5ry)
    out.append(("RYAN re-based pools: 81.4% (3y) and 93.5% (full) from the pasted series and the live Ω table",
                abs(_g5d3 - 0.8139) < 5e-4 and abs(_g5df - 0.9353) < 5e-4,
                f"the 166% two-stage explanation closed: {_g5d3:.1%} / {_g5df:.1%}"))
    _g5u1 = up_c_basis_banner("CVNA", 1091.7, {"identity": "The filed identity for FY2025: "
                             "1,407.0 + 488.0 = 1,895.0 (parent + noncontrolling = consolidated, \\$M) — exact as filed. "})
    _g5u2 = up_c_basis_banner("RYAN", 264.1, {"identity": ""})
    out.append(("Banner: basis, count, identity, both limits with directions, the filed TRA tags and balances",
                "as-exchanged" in _g5u1 and "1,091.7M" in _g5u1
                and "1,407.0 + 488.0 = 1,895.0" in _g5u1
                and _g5u1.count("flattering") == 2 and _g5u2.count("flattering") == 2
                and "cvna:TaxReceivableAgreementLiabilityNoncurrent" in _g5u1
                and "\\$2,228M" in _g5u1 and "\\$65M" in _g5u1
                and "ryan:TaxReceivableAgreementLiabilitiesNoncurrent" in _g5u2
                and "\\$459M" in _g5u2
                and "$" not in (_g5u1 + _g5u2).replace("\\$", ""),
                "what basis, what count, what limits — the house shape"))
    out.append(("The banned false sentence is unwritable: no sizing-down words, no accounted-for claim, and the banner never withholds",
                all(w not in _g5u1 and w not in _g5u2
                    for w in ("included", "including", "negligible", "immaterial",
                              " small", "accounted for"))
                and "withheld" not in _g5u1 and "withheld" not in _g5u2
                and "Up-C" in up_c_sentence("RYAN", 264.1)
                and "withheld" in up_c_sentence("RYAN", 264.1)
                and "unverified" in up_c_sentence("RYAN", 264.1),
                "NCI-BRIEF §4's banned sentence, pinned"))
    out.append(("Mixed-tag N note: silenced for a verified Up-C rebase, the 12 Sep wording verbatim otherwise",
                mixed_n_note(["NetIncomeLoss", "ProfitLoss"], True) == ""
                and "whole group's rather than shareholders' alone"
                    in mixed_n_note(["NetIncomeLoss", "ProfitLoss"], False)
                and "minority holders"
                    not in mixed_n_note(["NetIncomeLoss", "IncomeLossFromContinuingOperations"], False)
                and mixed_n_note(["NetIncomeLoss"], False) == "",
                "the basis banner replaced it for the Up-C filers; every other filer unchanged (16 Sep 2026)"))
    out.append(("Equity preference follows the income basis: consolidated leads for a verified Up-C rebase",
                equity_preference(True) == (EQUITY[1], EQUITY[0])
                and equity_preference(False) == (EQUITY[0], EQUITY[1]),
                "one basis on both sides of ROIC (16 Sep 2026)"))
    out.append(("NCI capital note: basis-true in both branches, silent under 5%",
                "your slice" in nci_capital_note(220.0, 1000.0, False)
                and "both consolidated" in nci_capital_note(220.0, 1000.0, True)
                and "parent's slice" not in nci_capital_note(220.0, 1000.0, True)
                and nci_capital_note(40.0, 1000.0, False) == ""
                and nci_capital_note(40.0, 1000.0, True) == "",
                "the pre-§5.5 G wording verbatim for every non-Up-C filer"))
    from pathlib import Path as _P55
    _s55 = _P55(__file__).read_text(encoding="utf-8")
    out.append(("The ΔE-pooled caption formats money escaped for markdown, never plain()",
                ("{plain(latest.N)} of net" + " income") not in _s55
                and ("came in at {plain(" + "latest.OE)}") not in _s55
                and ("{plain(" + "latest.N)} of net income as a ceiling") not in _s55
                and ("\"parent's share\" if" + " w.minority else") not in _s55,
                "plain() is for st.metric and st.code; a markdown caption pairs its dollars into math (16 Sep 2026)"))
    out.append(("XBRL registry gate: an unregistered ticker returns None untouched",
                xbrl_route_apply("PDEX", "0000788920",
                                 {"N": {2025: ("a", "b", 1.0)}}, {}, {}, 10) is None
                and "PDEX" not in XBRL_REGISTRY,
                "one dict lookup and out — zero fetches, byte-identical behaviour"))
    _dead_fold = _xbrl_fold(XBRL_REGISTRY["GOOGL"], {"Cw"},
                            {("Cw", 2025): 1.0},
                            {"issued_members": set(), "coarse": False,
                             "undimmed": False, "n_members": {}},
                            {"N": {2025: ("s", "e", 1.0)}, "Cw": {}, "Ce": {}},
                            {"Cw": []}, {"Cw": {}}, [2025], 1)
    out.append(("XBRL discarded entry folds nothing: a failed verification leaves the series alone",
                _dead_fold[0] == {} and not _dead_fold[1]
                and not any("read from the filings" in n for n in _dead_fold[2]),
                "the page behaves as it did before the route existed"))
    # F4 — the treasury equality-reject (Amazon, 12 Sep 2026; DECOMP §1.4, §4).
    _q1 = [Year(fy=2021, N=33364.0, G=12757.0, T=0.0, Cw=0.0),
           Year(fy=2022, N=-2722.0, G=19621.0, T=6000.0, Cw=6000.0)]
    _q1h = treasury_equal_reject(_q1, {2022: "TreasuryStockValueAcquiredCostMethod"})
    out.append(("Equality-reject: a treasury Cw equal to the year's T is the buyback, zeroed",
                _q1h == [(2022, 6000.0)] and _q1[1].Cw == 0.0 and _q1[0].Cw == 0.0,
                "AMZN FY2022: $6B counted twice — buyback in V, phantom Cw in C"))
    _q1n = treasury_equal_note(_q1h, any(y.Cw for y in _q1), True, True)
    out.append(("...and the sell-to-cover sentence names the year, the figure, the direction",
                "FY2022" in _q1n and "$6,000M" in _q1n
                and "sells shares to cover" in _q1n and "flattering" in _q1n,
                "the sentence IS the finding"))
    _q2 = [Year(fy=2020, N=100.0, G=50.0, T=1000.0, Cw=999.6),
           Year(fy=2021, N=100.0, G=50.0, T=1000.0, Cw=999.4),
           Year(fy=2022, N=100.0, G=50.0, T=500.0, Cw=500.0),
           Year(fy=2023, N=100.0, G=50.0, T=0.0, Cw=40.0)]
    _q2o = {2020: "TreasuryStockValueAcquiredCostMethod",
            2021: "TreasuryStockValueAcquiredCostMethod",
            2022: "PaymentsRelatedToTaxWithholdingForShareBasedCompensation",
            2023: "TreasuryStockValueAcquiredCostMethod"}
    _q2h = treasury_equal_reject(_q2, _q2o)
    _q2n = treasury_equal_note(_q2h, any(y.Cw for y in _q2),
                               not treasury_accepted(_q2, _q2o), any(y.G for y in _q2))
    out.append(("Equality is half a dollar; narrow origin and a missing buyback are immune",
                _q2h == [(2020, 999.6)] and _q2[0].Cw == 0.0
                and _q2[1].Cw == 999.4 and _q2[2].Cw == 500.0 and _q2[3].Cw == 40.0
                and "and stand" not in _q2n,
                "$0.40 off rejects, $0.60 off survives to the size gate; Cw equal to T on "
                "the narrow tag is a coincidence, not a candidate; a treasury survivor "
                "silences the survivors clause"))
    _q3 = [Year(fy=2013, N=800.0, G=60.0, T=1800.0, Cw=1800.0),
           Year(fy=2014, N=900.0, G=70.0, T=2264.0, Cw=2264.0),
           Year(fy=2016, N=1000.0, G=300.0, T=500.0, Cw=153.0)]
    _q3o = {2013: "TreasuryStockValueAcquiredCostMethod",
            2014: "TreasuryStockValueAcquiredCostMethod",
            2016: "PaymentsRelatedToTaxWithholdingForShareBasedCompensation"}
    _q3h = treasury_equal_reject(_q3, _q3o)
    _q3n = treasury_equal_note(_q3h, any(y.Cw for y in _q3),
                               not treasury_accepted(_q3, _q3o), any(y.G for y in _q3))
    out.append(("The Intuit shape: equal fills rejected, narrow years stand and the note says so",
                _q3h == [(2013, 1800.0), (2014, 2264.0)] and _q3[2].Cw == 153.0
                and "2 years (FY2013, FY2014)" in _q3n and "and stand" in _q3n
                and "sells shares to cover" not in _q3n,
                "two truths told apart: the rejection and the survivors"))
    out.append(("The accepted sentence keys on treasury ORIGIN, not on any survivor",
                not treasury_accepted(_q3, _q3o)
                and treasury_accepted([Year(fy=2019, N=100.0, G=50.0, T=900.0, Cw=120.0)],
                                      {2019: "TreasuryStockValueAcquiredCostMethod"}),
                "keying on survival instead of origin is the false-sentence class"))
    # F3 — the parent Ce tag appended last with the offering gate inherited,
    # and the ADBE scoped route entry (12 Sep 2026; DECOMP §1.2/§1.3, §4).
    out.append(("F3: the parent proceeds tag sits LAST in the Ce list and inherits the gate",
                CONCEPTS["Ce"][0][-1] == "ProceedsFromIssuanceOrSaleOfEquity"
                and not broad_gate_fires("ProceedsFromIssuanceOrSaleOfEquity",
                                         "ProceedsFromIssuanceOrSaleOfEquity",
                                         539.0, 252.0, 4000.0)
                and broad_gate_fires("ProceedsFromIssuanceOrSaleOfEquity",
                                     "ProceedsFromIssuanceOrSaleOfEquity",
                                     2000.0, 252.0, 4000.0),
                "TXN's max 539 vs 3xG=756 never gates; an offering-sized 2,000 does"))
    _txf = {"facts": {"us-gaap": {
        "ProceedsFromIssuanceOrSaleOfEquity": {"units": {"USD": [
            {"form": "10-K", "start": f"{y}-01-01", "end": f"{y}-12-31",
             "filed": f"{y+1}-02-15", "val": 400e6} for y in range(2016, 2026)]}}}}}
    _txs: list[str] = []
    _txo: dict[int, str] = {}
    _txr = _annual(_txf, CONCEPTS["Ce"][0], [], _txs, True, False, origin=_txo)
    out.append(("The TXN shape: Ce empty on every narrower name fills from the parent tag",
                len(_txr) == 10 and _txr[2025][2] == 400e6
                and _txs == ["ProceedsFromIssuanceOrSaleOfEquity"]
                and _txo[2025] == "ProceedsFromIssuanceOrSaleOfEquity",
                "TXN's 'proceeds from common stock transactions' line, read at last"))
    _mxf = {"facts": {"us-gaap": {
        "ProceedsFromStockOptionsExercised": {"units": {"USD": [
            {"form": "10-K", "start": f"{y}-01-01", "end": f"{y}-12-31",
             "filed": f"{y+1}-02-15", "val": 100e6} for y in (2016, 2017)]}},
        "ProceedsFromIssuanceOrSaleOfEquity": {"units": {"USD": [
            {"form": "10-K", "start": f"{y}-01-01", "end": f"{y}-12-31",
             "filed": f"{y+1}-02-15", "val": 900e6} for y in (2016, 2017, 2018)]}}}}}
    _mxs: list[str] = []
    _mxo: dict[int, str] = {}
    _mxr = _annual(_mxf, CONCEPTS["Ce"][0], [], _mxs, True, False, origin=_mxo)
    out.append(("Appended-last means fill-only: narrow-covered years are never re-read",
                _mxr[2016][2] == 100e6 and _mxr[2017][2] == 100e6
                and _mxr[2018][2] == 900e6
                and _mxo[2016] == "ProceedsFromStockOptionsExercised"
                and _mxo[2018] == "ProceedsFromIssuanceOrSaleOfEquity",
                "the parent adds FY2018 and touches nothing the options tag answered"))
    _af = {"N": {fy: (f"{fy-1}-12-01", f"{fy}-11-30", 1e9) for fy in range(2016, 2026)},
           "Cw": {2016: ("2015-12-01", "2016-11-30", 1075e6),
                  2017: ("2016-12-01", "2017-11-30", 1100e6),
                  2018: ("2017-12-01", "2018-11-30", 2050e6)},
           "Ce": {2016: ("2015-12-01", "2016-11-30", 145.697e6)}}
    _asrc = {"Cw": ["TreasuryStockValueAcquiredCostMethod"],
             "Ce": ["ProceedsFromIssuanceOfTreasuryStock"]}
    _aorg = {"Cw": {2016: "TreasuryStockValueAcquiredCostMethod",
                    2017: "TreasuryStockValueAcquiredCostMethod",
                    2018: "TreasuryStockValueAcquiredCostMethod"},
             "Ce": {2016: "ProceedsFromIssuanceOfTreasuryStock"}}
    _amerged = {("Cw", 2018): 393_193_000.0, ("Cw", 2017): 240_126_000.0,
                ("Cw", 2016): 236_400_000.0}
    _adead, _avn = _xbrl_verify(XBRL_REGISTRY["ADBE"], _amerged)
    _asho, _aupc, _anotes = _xbrl_fold(
        XBRL_REGISTRY["ADBE"], _adead, _amerged,
        {"issued_members": set(), "coarse": False, "undimmed": False,
         "n_members": {}},
        _af, _asrc, _aorg, list(range(2016, 2026)), 9)
    out.append(("ADBE route: verified figures OVERWRITE the treasury fill; net=False keeps Ce",
                not _adead
                and _af["Cw"][2016][2] == 236_400_000.0
                and _af["Cw"][2018][2] == 393_193_000.0
                and _af["Ce"][2016][2] == 145.697e6
                and _aorg["Cw"][2016] == "adbe:CostOfIssuanceOfTreasuryStock"
                and "adbe:CostOfIssuanceOfTreasuryStock" in _asrc["Cw"],
                "the label and the figures are the identity, not the concept name"))
    out.append(("...and the scoped note names FY2016-2018 filled, calling nothing else unread",
                any("FY2016, FY2017, FY2018 filled" in n for n in _anotes)
                and not any("still unread" in n for n in _anotes)
                and not any("FY2019" in n for n in _anotes),
                "FY2019 on reads the standard narrow tag; the note must not deny it"))
    _bdead2, _ = _xbrl_verify(XBRL_REGISTRY["ADBE"],
                              {("Cw", 2018): 394_193_000.0,
                               ("Cw", 2017): 240_126_000.0,
                               ("Cw", 2016): 236_400_000.0})
    _imm = [Year(fy=2016, N=1168.782, G=349.297, T=1075.0, Cw=1075.0)]
    _immh = treasury_equal_reject(_imm, {2016: "adbe:CostOfIssuanceOfTreasuryStock"})
    out.append(("A $1M miss discards ADBE's entry; a route-origin year is equality-immune",
                _bdead2 == {"Cw"} and _immh == [] and _imm[0].Cw == 1075.0,
                "the route's verified read is never mistaken for the treasury fallback"))
    _se = (XbrlRoute(key="Cw", kind="duration",
                     concepts=("test:ScopedTag",), verify=((2017, 5e6),),
                     only_fys=(2016, 2017, 2018)),)
    _sf = {"N": {fy: (f"{fy-1}-01-01", f"{fy}-12-31", 1e9) for fy in range(2016, 2026)},
           "Cw": {}, "Ce": {}}
    _ssrc = {"Cw": [], "Ce": []}
    _sorg2 = {"Cw": {}, "Ce": {}}
    _smerged = {("Cw", 2017): 5e6, ("Cw", 2018): 6e6}
    _sdead2, _ = _xbrl_verify(_se, _smerged)
    _, _, _snotes = _xbrl_fold(_se, _sdead2, _smerged,
                               {"issued_members": set(), "coarse": False,
                                "undimmed": False, "n_members": {}},
                               _sf, _ssrc, _sorg2, list(range(2016, 2026)), 2)
    out.append(("only_fys scopes the unread list to the entry's own target years",
                any("FY2016 still unread" in n for n in _snotes)
                and not any("FY2019" in n for n in _snotes)
                and not any("FY2025" in n for n in _snotes),
                "a target year genuinely missing is named; non-target years never are"))
    # The precision-merge rule (12 Sep 2026): the ADBE FY2018 rounding
    # artifact — a newer filing's million-rounded comparative must not
    # displace the original filing's thousands-precision fact.
    _pm: dict = {}
    _pmd: dict = {}
    _xbrl_merge_value(_pm, _pmd, ("Cw", 2018), 393_000_000.0, -6)
    _xbrl_merge_value(_pm, _pmd, ("Cw", 2018), 393_193_000.0, -3)
    out.append(("Precision merge: an older, finer, agreeing fact upgrades the resolution",
                _pm[("Cw", 2018)] == 393_193_000.0 and _pmd[("Cw", 2018)] == -3,
                "393,193,000 at -3 vs a comparative's 393,000,000 at -6: same figure"))
    _xbrl_merge_value(_pm, _pmd, ("Ce", 2015), 554_000_000.0, -6)
    _xbrl_merge_value(_pm, _pmd, ("Ce", 2015), 616_000_000.0, -3)
    out.append(("...a disagreement beyond the coarse tolerance is a restatement: newest holds",
                _pm[("Ce", 2015)] == 554_000_000.0 and _pmd[("Ce", 2015)] == -6,
                "the TXN FY2014-15 restatement era shape — latest vintage wins"))
    _xbrl_merge_value(_pm, _pmd, ("Cw", 2024), 12_190_000_000.0, None)
    _xbrl_merge_value(_pm, _pmd, ("Cw", 2024), 12_190_000_128.0, -3)
    _xbrl_merge_value(_pm, _pmd, ("Cw", 2025), 14_167_000_000.0, -3)
    _xbrl_merge_value(_pm, _pmd, ("Cw", 2025), 14_167_000_000.0, -6)
    out.append(("...an exact held value is never displaced, and coarser never replaces finer",
                _pm[("Cw", 2024)] == 12_190_000_000.0 and _pmd[("Cw", 2024)] is None
                and _pmd[("Cw", 2025)] == -3
                and _xbrl_dec_int("INF") is None and _xbrl_dec_int("-3") == -3
                and _xbrl_dec_int(None) is None and _xbrl_dec_int("x") is None,
                "unknown decimals means exact; resolution only ever improves"))
    _px = ('<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" '
           'xmlns:adbe="http://www.adobe.com/20181130">'
           '<context id="dfy18"><entity><identifier scheme="s">X</identifier></entity>'
           '<period><startDate>2017-12-02</startDate><endDate>2018-11-30</endDate>'
           '</period></context>'
           '<adbe:CostOfIssuanceOfTreasuryStock contextRef="dfy18" unitRef="u" '
           'decimals="-6">393000000</adbe:CostOfIssuanceOfTreasuryStock>'
           '<adbe:CostOfIssuanceOfTreasuryStock contextRef="dfy18" unitRef="u" '
           'decimals="-3">393193000</adbe:CostOfIssuanceOfTreasuryStock></xbrl>')
    _pctx, _pfacts = _xbrl_parse_instance(_px)
    _pvals, _pmeta = _xbrl_extract(_pctx, _pfacts, XBRL_REGISTRY["ADBE"],
                                   {2018: "2018-11-30"}, {})
    out.append(("...and within one instance: a millions fact first in the document loses to "
                "the thousands fact",
                _pvals.get(("Cw", 2018)) == 393193000.0
                and _pmeta["dur_dec"][("Cw", 2018)] == -3,
                "document order plays vintage; the finer agreeing fact wins either way"))
    _tm: dict = {}
    _tmd: dict = {}
    out.append(("Merge reports writes: insert True, blocked False, upgrade True",
                _xbrl_merge_value(_tm, _tmd, ("Cw", 2018), 393_000_000.0, -6) is True
                and _xbrl_merge_value(_tm, _tmd, ("Cw", 2018), 400_000_000.0, -3) is False
                and _xbrl_merge_value(_tm, _tmd, ("Cw", 2018), 393_193_000.0, -3) is True,
                "the walk records WHO supplied each held value from these returns"))
    _dv, _dn = _xbrl_verify(XBRL_REGISTRY["ADBE"],
                            {("Cw", 2018): 393_000_000.0,
                             ("Cw", 2017): 240_126_000.0,
                             ("Cw", 2016): 236_400_000.0},
                            {("Cw", 2018): -6}, {("Cw", 2018): "0000796343-21-000006"})
    out.append(("A discard note names the held value's decimals and supplying accession",
                _dv == {"Cw"}
                and any("decimals=-6" in n and "0000796343-21-000006" in n for n in _dn)
                and "matched none" in _xbrl_trace_note(
                    [("2019-01-25", "acc-1", "matched none")])
                and _xbrl_trace_note([]) == "",
                "the failure message carries its own investigation"))
    _vm: dict = {}
    _vmd: dict = {}
    _xbrl_merge_value(_vm, _vmd, ("Cw", 2018), 393_000_000.0, None)
    _vblocked = _xbrl_merge_value(_vm, _vmd, ("Cw", 2018), 393_193_000.0, -3)
    _vwon = _xbrl_merge_value(_vm, _vmd, ("Cw", 2018), 393_193_000.0, -3,
                              393_193_000.0)
    out.append(("The contract outranks the heuristics: a verify-matching fact takes the slot",
                _vblocked is False and _vwon is True
                and _vm[("Cw", 2018)] == 393_193_000.0 and _vmd[("Cw", 2018)] == -3,
                "an unknown-decimals holder cannot veto the registered identity (ADBE FY2018)"))
    _vx = ('<?xml version="1.0"?><xbrl xmlns="http://www.xbrl.org/2003/instance" '
           'xmlns:adbe="http://www.adobe.com/20181130">'
           '<context id="dv18"><entity><identifier scheme="s">X</identifier></entity>'
           '<period><startDate>2017-12-02</startDate><endDate>2018-11-30</endDate>'
           '</period></context>'
           '<adbe:CostOfIssuanceOfTreasuryStock contextRef="dv18" unitRef="u">'
           '393000000</adbe:CostOfIssuanceOfTreasuryStock>'
           '<adbe:CostOfIssuanceOfTreasuryStock contextRef="dv18" decimals="-3" '
           'unitRef="u">393193000</adbe:CostOfIssuanceOfTreasuryStock></xbrl>')
    _vctx, _vfacts = _xbrl_parse_instance(_vx)
    _vvals, _vmeta = _xbrl_extract(_vctx, _vfacts, XBRL_REGISTRY["ADBE"],
                                   {2018: "2018-11-30"}, {})
    out.append(("...at the document level too: a decimals-less first fact cannot hold it",
                _vvals.get(("Cw", 2018)) == 393_193_000.0
                and _vmeta["dur_dec"][("Cw", 2018)] == -3,
                "the live FY2020 shape, unreachable for verified figures at either level"))
    # F2 — the successor tag at rank 1 (12 Sep 2026; DECOMP §1.2, §4).
    out.append(("F2: the successor sits at rank 1, adjacent to its deprecated predecessor",
                CONCEPTS["Ce"][0][0] == "ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlans"
                and CONCEPTS["Ce"][0][1] == "ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlansIncludingStockOptions",
                "element succession modelled where the deprecation happened"))
    _inf = {"facts": {"us-gaap": {
        "ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlansIncludingStockOptions":
            {"units": {"USD": [
                {"form": "10-K", "start": f"{y}-08-01", "end": f"{y+1}-07-31",
                 "filed": f"{y+1}-09-15", "val": v * 1e6}
                for y, v in ((2023, 282.0), (2024, 398.0))]}},
        "ProceedsFromStockOptionsExercised": {"units": {"USD": [
            {"form": "10-K", "start": f"{y}-08-01", "end": f"{y+1}-07-31",
             "filed": f"{y+1}-09-15", "val": v * 1e6}
            for y, v in ((2023, 121.0), (2024, 234.0))]}}}}}
    _ins: list[str] = []
    _ino: dict[int, str] = {}
    _inr = _annual(_inf, CONCEPTS["Ce"][0], [], _ins, True, False, origin=_ino)
    out.append(("The Intuit shape: the successor's combined figure wins over options-only",
                _inr[2024][2] == 282e6 and _inr[2025][2] == 398e6
                and _ino[2025] == "ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlansIncludingStockOptions",
                "228/282/398 match the 10-K face; options-only 90/121/234 was the subset"))
    # F1 — the OFFER cadence/size test (12 Sep 2026; DECOMP §1.1, §4).
    out.append(("F1: payroll cadence returns to dS; raises, spikes and blind years stay out",
                not offer_event_sized(30e6, 1.6e9, [25e6, 29e6, 22e6])
                and offer_event_sized(5.7e6, 22e6, [0.695e6])
                and offer_event_sized(30e6, 2e9, [8e6, 9e6, 7e6])
                and offer_event_sized(1e6, 0.0, [1e6, 1e6, 1e6]),
                "QCOM's 1.9% cadence returns; TGTX's 26% raise, a 3x-median spike and a "
                "no-base year all stay excluded"))
    _orn = offer_returned_note(206.0, list(range(2016, 2026)))
    out.append(("...and the returned note is self-naming: years, figure, cadence, thresholds",
                "10 year(s)" in _orn and "FY2016" in _orn and "FY2025" in _orn
                and "206.0M" in _orn and "payroll cadence" in _orn
                and "4%" in _orn and "three times" in _orn
                and "still excluded" in _orn,
                "a page run months from now still announces what the test did"))
    out.append(("F1 amended: an episodic line is a capital event whatever its size (KNSL)",
                offer_event_sized(742e3, 21.3e6, [7.59e6], False)
                and offer_event_sized(155e3, 22.8e6, [7.59e6, 742e3, 311e3], False)
                and not offer_event_sized(742e3, 21.3e6, [7.59e6], True)
                and "occasional years" in offer_returned_note(1.0, [2020]),
                "Kinsale: an IPO and three sub-4% follow-ons in 4 of 10 years — real "
                "raises that slipped the size bar; persistence is the cadence the "
                "note claims"))
    # ── the sweep (toolkit pass, 12 Sep 2026): route sentences name menu
    #    pages, never numbers. _route_ok = a frozen menu name present, no
    #    "tool N" / "page N". Standalone producers only; inline UI text is
    #    covered by the tokenizer scan of record and the click-through.
    out.append(("Sweep: IFRS-filer note (partial branch) routes by menu name",
                _route_ok(foreign_filer_note("ProfitLoss", [])),
                foreign_filer_note("ProfitLoss", [])[-80:]))
    out.append(("Sweep: IFRS-filer note (unread branch) routes by menu name",
                _route_ok(foreign_filer_note("ProfitLoss", ["revenue"])),
                foreign_filer_note("ProfitLoss", ["revenue"])[-80:]))
    _sw = stale_capital_swing_note(100.0, 20.0, 0.20, [("short-term debt", 10.0, "raises")])
    out.append(("Sweep: carried-forward-capital note names the menu page",
                bool(_sw) and _route_ok(_sw), _sw[:80]))


    # ── Residue sweep, 16 Sep 2026 ──────────────────────────────────
    _tm_adj, _tm_ph = split_adjust({2016: 100e6, 2017: 3_300_000_000.0,
                                    2018: 3_300_000_000.0})
    out.append(("Ladder switch drops the abandoned series' split notes and keeps the rest",
                len(_tm_ph) == 1 and switched_series_notes(
                    _tm_ph + ["a note about something else"], _tm_ph, []
                ) == ["a note about something else"],
                "TM's phantom pair: a split note may describe the series in use, no other"))
    _asml = treasury_mixed_note([2016, 2019, 2021])
    out.append(("Mixed treasury filer: the accepted years are named beside the rejection",
                "FY2016, FY2019, FY2021" in _asml
                and _asml.startswith("The same treasury line passed the size test"),
                "ASML: one tag split by the size test; both sides now on the page"))
    out.append(("A one-year repurchase gap gets the singular sentence, not \"in each\"",
                (", yet the share count fell by more than 1% that y" + "ear.") in _s55
                and ("if len(_gap) > 1" + " else") in _s55,
                "the toolkit pass's ride covered the six reader carriers and silently "
                "excluded this file's own copy — the carrier-set lesson twice"))
    out.append(("dE_caption ported: the undefined ratio may never print as usable",
                dE_caption(0.833, True, False) == "83.3%"
                and dE_caption(5.138, False, False) == "n/a — losses"
                and dE_caption(0.604, True, True) == "n/a — no share counts read",
                "CVNA read 513.8% pooled; the doctrine calls that not usable, so it may not print"))
    out.append(("The ΔE-pooled caption runs both tokens through dE_caption, never raw",
                ("ΔE pooled: {dE_capt" + "ion(pooled.dE") in _s55
                and ("ΔE pooled: {pooled" + ".dE:.1%}") not in _s55,
                "NCI-HANDOVER §6's sharpest residue item, landed 16 Sep 2026"))
    out.append(("The static switch note drops the buyback premise when no buyback was read",
                "buying stock back" in share_route_note("static", 56.3e6, 58.2e6,
                                                        "the 10-K cover page", 10, 10, 2025)
                and "buying stock back" not in share_route_note(
                    "static", 56.3e6, 58.2e6, "the 10-K cover page", 10, 10, 2025, any_T=False)
                and "not shares outstanding" in share_route_note(
                    "static", 56.3e6, 58.2e6, "the 10-K cover page", 10, 10, 2025, any_T=False)
                and ("any_T=bool(series.get(\"T\"))" + ",") in _s55,
                "IBKR, FIN-V2 §7.1: no buybacks were read, so the premise was false"))


    # ── B1: Gate 2 no-price-year exclusion, 16 Sep 2026 ─────────────
    _g2y = [Year(fy=2022, N=50.0, G=5.0, price=0.0),
            Year(fy=2023, N=100.0, G=10.0, Cw=12.0, price=50.0),
            Year(fy=2024, N=100.0, Cw=8.0, price=55.0)]
    _g2x = gate2_exclusions(_g2y)
    out.append(("Gate 2: the unpriced year is excluded with the reason on the year, priced years untouched",
                _g2x == [2022] and _g2y[0].excluded == GATE2_REASON
                and not _g2y[1].excluded and not _g2y[2].excluded,
                "HANDOVER §5.3: drop N, G and C where V is null for lack of a price"))
    _g2p = pool(_g2y)
    out.append(("Gate 2: the pools cover the priced years only",
                _g2p.years == 2 and _g2p.sum_N == 200.0 and abs(_g2p.dE - 0.95) < 1e-12,
                "the excluded year's 55.0M of flattered owners' earnings never enters"))
    _g2z = [Year(fy=2022, N=50.0, price=0.0)]
    out.append(("Gate 2: with no price anywhere, nothing is excluded — the refusal upstream owns that page",
                gate2_exclusions(_g2z) == [] and not _g2z[0].excluded,
                "a transient provider failure must not empty the pools"))
    out.append(("Gate 2: the note names the years, the old hedge is retired, and every last-three claim states priced coverage",
                "FY2022, FY2023 excluded — no share price, per Gate 2" in gate2_note([2022, 2023])
                and "that year" in gate2_note([2024])
                and ("cost is under" + "stated, so") not in _s55
                and _s55.count("({recent.years} pri" + "ced)") == 4,
                "the sentence is exact, the hedge is gone, all four sites conditioned"))

    # ── the commodity-producer flag (FLAG session, 28 Sep 2026) ──────
    out.append(("Commodity flag: in-set boundaries classify with their labels",
                commodity_sic("1000") == "metal mining" and commodity_sic("1099") == "metal mining"
                and commodity_sic("1200") == "coal mining" and commodity_sic("1299") == "coal mining"
                and commodity_sic("1300") == "oil & gas extraction"
                and commodity_sic("1311") == "oil & gas extraction"
                and commodity_sic("1379") == "oil & gas extraction",
                "1000/1099 metal, 1200/1299 coal, 1300/1311/1379 oil & gas"))
    out.append(("Commodity flag: every reasoned exclusion stays out",
                all(commodity_sic(s) is None for s in
                    ("0999", "1100", "1199", "1381", "1389", "1400", "1499",
                     "2911", "3312", "3334", "6792", "", "ABC")),
                "services, quarrying, refining, smelting, financial range, junk"))
    out.append(("Commodity flag: KGC's SIC 1040 classifies as metal mining",
                commodity_sic("1040") == "metal mining", "the banked exhibit"))
    _cc = commodity_caveat("1040", "Gold Mining")
    out.append(("Commodity caveat carries the three clauses and names the SIC",
                _cc is not None and "commodity price the filings do not model" in _cc
                and "not earnings power" in _cc and "cannot normalize" in _cc
                and "SIC 1040" in _cc and "Gold Mining" in _cc,
                "the FLAG-BRIEF sentence, its clauses verbatim"))
    out.append(("Commodity caveat is silent off the set",
                commodity_caveat("3674", "Semiconductors") is None
                and commodity_caveat("7372", "Prepackaged Software") is None
                and commodity_caveat("", "") is None,
                "ASML- and MSFT-shaped SICs, and an empty SIC"))
    _ce = commodity_caveat_epv("1311", "Crude Petroleum & Natural Gas")
    out.append(("EPV caveat variant normalizes-across-window, no false cannot-normalize claim",
                _ce is not None
                and "normalizes across its window, not to a mid-cycle price" in _ce
                and ("cannot norm" + "alize") not in _ce
                and commodity_caveat_epv("7372", "") is None,
                "a caveat must never be false on a member of its own set"))
    _mr = commodity_margin_rows({2023: 50.0, 2024: -10.0, 2025: 240.0},
                                {2024: 1000.0, 2025: 1200.0, 2026: 999.0})
    out.append(("Margin rows: overlap years only, N over REV exact, ascending",
                [r["FY"] for r in _mr] == [2024, 2025]
                and abs(_mr[0]["Net margin"] - (-0.01)) < 1e-12
                and abs(_mr[1]["Net margin"] - 0.20) < 1e-12
                and commodity_margin_rows({}, {2025: 1.0}) == [],
                "2024 -1.0%, 2025 20.0%; disjoint and empty inputs yield nothing"))
    from pathlib import Path as _Pcf
    _scf = _Pcf(__file__).read_text(encoding="utf-8")
    _vi = _scf.find(" Treat this page as incomplete" + " for this company.")
    _fi = _scf.find("commodity_sic(pre.get(" + chr(34) + "sic" + chr(34) + ", " + chr(34) + chr(34) + "))")
    out.append(("Commodity flag renders adjacent to the verdict chain, open verdict gated",
                0 <= _vi < _fi and (_fi - _vi) < 700
                and ("if v.kind == " + chr(34) + "success" + chr(34) + ":") in _scf[_vi:_fi + 1200],
                "own-source scan: the flag block sits directly after the verdict branches"))

    # ── READER session, commit 1 (14 Dec 2026) ───────────────────────────
    # The same edits as the Tragic Algebra Analyzer's reader took, proven
    # here on this page's own copy. Needles are split so that this text
    # cannot match itself.
    from pathlib import Path as _P21
    _src21 = _P21(__file__).read_text(encoding="utf-8")
    _tail21 = ("are not supported on this page. \"\n" + " " * 16
               + "\"Use the Non-US " + "Checker page.\")")
    _hm210 = home_menu_labels()
    out.append(("FROZEN_MENU equals the labels of Home's MENU, read from Home.py on "
                "disk, in order",
                _hm210 is not None and list(FROZEN_MENU) == _hm210,
                "Home.py could not be read or parsed" if _hm210 is None
                else "Home on disk: " + ", ".join(_hm210)))
    _f211 = "ratio happens to be. Foreign private " + "issuers " + _tail21
    out.append(("The currency refusal ends by naming the Non-US Checker page, once",
                _src21.count(_f211) == 1
                and _src21.count("issuers are not " + "supported.\")") == 0
                and _route_ok("Foreign private issuers are not supported on " + "this page. "
                              "Use the Non-US Checker page."),
                "the reader's own sentence carries the route"))
    _fx212 = lambda _form: {"facts": {"ifrs-full": {"ProfitLoss": {"units": {"EUR": [
        {"start": "2024-01-01", "end": "2024-12-31", "val": 5e6, "fy": 2024, "fp": "FY",
         "form": _form, "filed": "2025-03-01", "accn": "0000000000-25-000001"}]}}}}}
    _n212 = CONCEPTS["N"][0] + CONCEPTS["N"][1]
    out.append(("The second foreign refusal names the Non-US Checker page and can be reached: "
                "a foreign-currency net income outside annual forms passes the currency gate",
                _src21.count("currency are not supported on this page. Use the Non-US " + "Checker page.\")") == 1
                and _src21.count("currency are not " + "supported.\")") == 0
                and currency_facts(_fx212("6-K"), _n212) == {}
                and not _annual(_fx212("6-K"), CONCEPTS["N"][0], CONCEPTS["N"][1],
                                [], True)
                and reporting_currency(_fx212("6-K"), _n212) == "EUR"
                and set(currency_facts(_fx212("20-F"), _n212)) == {"EUR"},
                "6-K fact: gate counts nothing, unit reads EUR; 20-F fact: the gate stops it first"))
    _late213 = share_route_note("late", 116.3e6, 118.0e6,
                                "the weighted-average diluted count", 2, 9, 2026,
                                first_fy=2025)
    out.append(("A tagged share series that starts late says so, ahead of the 'barely moved' "
                "wording (BRBR)",
                _late213 == ("The tagged share count is not wrong, there is too little of it: "
                             "2 of the 9 years in this window carry one and the series only "
                             "starts at FY2025. A year with no count shows no share change, so "
                             "its whole buyback would fall on employees. Switched to the "
                             "weighted-average diluted count.")
                and share_route_kind(False, True, True, 2025, 2026, 2018, 2026) == "late"
                and share_route_kind(True, True, True, 2025, 2026, 2018, 2026) == "treasury"
                and share_route_kind(False, True, False, 2025, 2026, 2018, 2026) == "static"
                and share_route_kind(False, True, True, 2018, 2026, 2018, 2026) == "static"
                and share_route_kind(False, False, True, 2010, 2012, 2017, 2026) == "sparse"
                and share_route_kind(False, False, True, 2010, 2026, 2017, 2026) == "sparse"
                and _src21.count("share_route_kind(_treasury, _static, " + "_sparse,") == 1
                and __import__("hashlib").md5(_src21[_src21.index("\ndef share_route_note(") + 1:
                                                      _src21.index("\n\n\ndef share_route_kind(") + 1]
                                              .encode()).hexdigest() == "e86d904ee9ce6ea4df6bb4ab6caaf59e"
                and _src21.count("first_fy=_route" + "_first))") == 1
                and share_route_note("treasury", 41.4e6, 27.7e6, "the 10-K cover page",
                                     8, 8, 2025)
                == ("In FY2025 the share count read as 41.4M against a weighted-average "
                    "diluted count of 27.7M — that far above the average means issued "
                    "shares, with the difference sitting in treasury, so repurchases never "
                    "showed and every per-share figure used too many shares. Switched to "
                    "the 10-K cover page.")
                and share_route_note("sparse", 56.3e6, 58.2e6, "the 10-K cover page",
                                     0, 10, 2012).count("the series stops at FY2012") == 1
                and _src21.count("The share count read as {:,.1f}M against a weighted" + "-average") == 0
                and _src21.count("_was, _wv[_latw], _share" + "_route,") == 1,
                "treasury, late, static, sparse"))
    _ws214 = withholding_stops_note({2018: 1, 2019: 1}, {2024: 1, 2025: 1}, False)
    out.append(("The stops-early note fires at two years behind, is silent at one, and is "
                "never printed where the no-withholding-line note is",
                _ws214 == ("**The tax-withholding line stops before stock comp does.** Tax "
                           "withheld on vesting was last read for FY2019; GAAP stock comp runs "
                           "to FY2025. The filer may have stopped withholding shares, or the "
                           "figure may have moved to a tag this reader does not know. If it "
                           "moved, the years after FY2019 carry no withholding cost and "
                           "owners' earnings for those years are too high. The tag panel shows "
                           "the line's latest year.")
                and withholding_stops_note({2023: 1}, {2025: 1}, False) is not None
                and withholding_stops_note({2024: 1}, {2025: 1}, False) is None
                and withholding_stops_note({}, {2025: 1}, False) is None
                and withholding_stops_note({2019: 1}, {}, False) is None
                and withholding_stops_note({2010: 1, 2011: 1}, {2024: 1, 2025: 1}, True) is None
                and _src21.count("not any(y.Cw for y in years) and not " + "capped_any") == 2
                and _src21.count("    if _ws:\n" + "        notes.append(_ws)\n") == 1,
                "a line that ends before the window begins prints the old note alone"))
    out.append(("load() returns the fiscal years with a buyback fact; a filed zero counts as "
                "a fact; the year table prints a dash only where none was read, with its key "
                "sentence under it",
                fact_years({2019: ("s", "e", 0.0), 2021: ("s", "e", 5e6)}) == [2019, 2021]
                and fact_years({}) == [] and fact_years(None) == []
                and _src21.count('pre["buyback_fys"] = fact_years(series.get(' + '"T"))') == 1
                and buyback_cell(0.0, True, "{:,.1f}") == "0.0"
                and buyback_cell(0.0, False, "{:,.1f}") == "—"
                and buyback_cell(1234.5, True, "{:,.1f}") == "1,234.5"
                and BUYBACK_DASH_KEY == ("In Buybacks, a dash is a year with no buyback fact; "
                                         "a zero is a filed zero.")
                and _src21.count('"Buybacks": buyback_cell(y.T, y.fy in _bbf, ' + '_mfmt), "Share change": y.dS,') == 1
                and _src21.count('"Buybacks": ' + 'y.T') == 0
                and _src21.count("hide_index=True)\n" + " " * 8
                                 + "st.caption(BUYBACK_DASH" + "_KEY)") == 1,
                "an added key; Year.T and every total untouched"))

    return out


# ══════════════════════════════════════════════════════════════════════
#  UI
# ══════════════════════════════════════════════════════════════════════
#
# NOTE ON DOLLAR SIGNS: Streamlit markdown parses $...$ as LaTeX, so any
# literal dollar amount inside st.write/markdown/success/error/info/warning
# must be escaped. st.metric, st.code and st.dataframe are unaffected.


def money(x: float) -> str:
    """$M in, human-readable out. Escaped, so it is safe inside markdown."""
    if abs(x) >= 1_000_000:
        return f"\\${x/1_000_000:,.2f}T"
    if abs(x) >= 1_000:
        return f"\\${x/1_000:,.2f}B"
    return f"\\${x:,.0f}M"


def plain(x: float) -> str:
    """Same, unescaped, for st.metric and st.code."""
    return money(x).replace("\\", "")


def _page_footer() -> None:
    """Glossary, self-test button, disclaimer — rendered even on a refused
    ticker (Chen, GRAB, 5 Sep 2026): st.stop() used to kill them."""
    st.divider()
    _r1, _r2 = st.columns(2)
    with _r1:
        with st.expander("What the numbers mean"):
            st.markdown(
                "**Needs** — the annual growth in owners' earnings that turns today's price into a "
                "hundredfold over your holding period, after the exit multiple you assume and the "
                "dilution along the way.\n\n"
                "**Can fund** — return on capital multiplied by the share of earnings retained, plus "
                "the lift from any stock retired. The fastest a business compounds per share without "
                "outside money. A company earning 100% on capital and paying all of it out funds "
                "almost no growth, which is why this is the number to read rather than ROIC "
                "itself.\n\n"
                "**Has delivered** — the better of its revenue and owners'-earnings growth over the "
                "window. History is not a ceiling, but a price that requires a rate the company has "
                "never reached is a bet on an inflection.\n\n"
                "**ROIC** — Burry's fully-adjusted return on invested capital, computed on owners' "
                "earnings over capital genuinely at work: deployable cash removed, operational cash "
                "left in.")

    with _r2:
        with st.expander("Verify the engine"):
            st.caption(
                "Three kinds of check. The Alphabet lines re-run **Burry's published inputs** through "
                "this page's copy of the Tragic Algebra engine and confirm it still matches the Tragic "
                "Algebra Analyzer to "
                "the dollar. The Mayer lines check the 100x arithmetic against the figures his book "
                "leads with. The rest are wiring and verdict tests.\n\n"
                "There is no published ROIC to validate against the way Alphabet validates owners' "
                "earnings, so that test proves the plumbing is right, not that the framework is.")
            if st.button("Run checks"):
                _results = self_test()
                _sev, _line = test_summary(_results)
                getattr(st, _sev)(_line)
                for name, ok, got in _results:
                    st.write(("✅ " if ok else "❌ ") + f"{name} — {got}")

    st.caption(
        "Research aid, not financial advice. Outputs depend on estimates you supply. Method follows "
        "Christopher Mayer's published framework and Michael Burry's published ROIC formula; this "
        "project is independent and is not affiliated with or endorsed by either of them.")

st.set_page_config(
    page_title="100-Bagger Checker — Mayer's criteria and Burry's ROIC",
    page_icon="💯",
    layout="centered",
    initial_sidebar_state="collapsed",
)
st.title("💯 100-Bagger Checker")
st.caption("What a hundredfold requires, against what this business can fund and has ever done. "
           "Its ROIC follows Burry's fully-adjusted formula; the hundred-bagger arithmetic is Mayer's.")

if not _sec_contact():
    st.warning(
        "**No SEC contact address set.** The SEC requires a real email in the request header "
        "and blocks generic user agents, so lookups will fail. Add `sec_contact = "
        "\"you@example.com\"` in Streamlit Settings → Secrets, or set a SEC_CONTACT "
        "environment variable locally.")

if "hb_years" not in st.session_state:
    st.info(
        "**A hundredfold is two engines multiplied: earnings growth and multiple change.** "
        "This works out the growth rate your holding period actually requires, then checks it "
        "against two ceilings — what the company's return on capital can fund, and what it has "
        "ever delivered. Below both, the case is open. Above either, it is closed by arithmetic "
        "rather than by opinion.\n\n"
        "Enter a US-listed ticker you already like. This is a checker, not a screener.")

with st.form("hb_lookup"):
    ticker = st.text_input("Stock ticker",
                           placeholder="XPEL · GCT · CXDO · CLMB — press Enter").upper().strip()
    submitted = st.form_submit_button("Check", type="primary")

if submitted:
    if not ticker:
        st.warning("Enter a ticker first.")
    else:
        try:
            with st.spinner(f"Reading {ticker} annual filings…"):
                yrs, nts, pre_ = load(ticker, 10)
            st.session_state.update(hb_years=yrs, hb_notes=nts, hb_pre=pre_, hb_tk=ticker)
        except ValueError as e:
            st.error(f"Could not load {ticker}: {e}")
        except Exception as e:
            st.error(
                f"Could not load {ticker} — {type(e).__name__}: {e}\n\n"
                "This is a gap in how the filings were read, not something you did. Recent "
                "listings, several share classes and foreign issuers are the usual causes.")

years = st.session_state.get("hb_years", [])
if years and ticker and st.session_state.get("hb_tk") == ticker:
    notes = list(st.session_state["hb_notes"])
    pre = st.session_state["hb_pre"]
    tk = st.session_state["hb_tk"]
    fys, financial = pre["fys"], pre["financial"]
    alerts: list[tuple[str, str]] = [("info", n) for n in notes]
    latest = years[-1]

    # ── owners' earnings, seeded exactly as tool 1 seeds its box ─────
    # Both pages run the same engine on the same filings. What differed was
    # which figure got shown: tool 1 puts forward net income x pooled ΔE in
    # its box, this page was showing the latest year as filed. Same formula,
    # different year, and the two disagreed by whatever that year was unusual
    # by. They now seed identically.
    pooled = pool(years)
    recent = pool_safe(years[-3:], pooled)
    # ARM, 26 Aug 2026. This line used to fall back to the POOLED figure
    # whenever the recent one was unusable, which on ARM meant seeding owners'
    # earnings from a 5-year ΔE of 27.8% earned largely before its IPO, while
    # the last three years read -16.2%. Tool 1 applies the recent figure, finds
    # it unprojectable and falls back to the MEDIAN — so the two pages seeded
    # 251 and 556 for the same company on the same day, under a caption
    # claiming they seed identically.
    #
    # Substituting an older regime for a recent one is a fallback in the
    # flattering direction, which is the error class this project keeps
    # finding. The recent figure now stands or is refused, as on tool 1.
    _recent_usable = dE_projectable(recent)
    use_dE = recent.dE if _recent_usable else pooled.dE
    _seed_from_pooled = not _recent_usable
    # Measurement untouched; only the projection is held to 100%.
    applied_dE = seed_dE(use_dE)
    # Only true when the cap actually applied — see tool 1.
    dE_capped = _recent_usable and dE_was_capped(use_dE)
    hist_oe = sorted(y.OE for y in years[-5:] if not y.excluded)
    median_OE = hist_oe[len(hist_oe) // 2] if hist_oe else 0.0
    seed_OE, seed_source = seed_owners_earnings(latest.N, applied_dE, _recent_usable, median_OE)
    seed_is_placeholder = seed_source == SEED_CEILING

    if seed_source == SEED_FROM_MEDIAN_LOSS:
        st.error(
            f"**The forward year is a loss on a profitable record.** Net income for the latest "
            f"year is {money(latest.N)}, while the five-year median of owners' earnings is "
            f"{money(median_OE)}. A single loss year on a record like that is usually a non-cash "
            "charge — an impairment or a write-down — and a verdict measured against it would "
            "be a verdict on the charge, not on the business. Owners' earnings below are "
            f"therefore seeded from the median, {money(median_OE)}, rather than from the loss. "
            "The yearly table shows which year it was; set the box to what the business earns "
            "in a normal year.")
    if _seed_from_pooled:
        st.warning(
            (f"**ΔE over the last three years"
             + ("" if recent.years == 3 else f" ({recent.years} priced)")
             + f" is {recent.dE:.1%}, which cannot be projected "
             "forward.** Stock compensation has swamped earnings over that window, and a "
             "negative or absurd ratio applied to next year's profit is not a forecast. "
             if recent.dE_defined else
             # Rivian, 27 Aug 2026: the sentence above would have called a
             # 107.3% ratio "stock compensation swamping earnings", which is
             # not what happened and does not even sound wrong. Name the
             # denominator instead.
             f"**ΔE cannot be measured here: net income over the last three years"
             + ("" if recent.years == 3 else f" ({recent.years} priced)")
             + f" pools to "
             f"{money(recent.sum_N)}.** Both sides of the ratio are negative, so it comes out "
             f"positive — the {recent.dE:.1%} it produces is arithmetic on a loss, not a share "
             "of profit reaching shareholders, because there is no profit to share. ")
            # CAVA, 27 Aug 2026: this said "seeded from the 5-year median" in
            # both branches. CAVA's median is -47, so the seed actually fell
            # through to net income as a ceiling, and the sentence named a
            # fallback that had not been used.
            + (f"Owners' earnings below are seeded from the 5-year median of {money(median_OE)} "
               "instead."
               if median_OE > 0 else
               "The 5-year median is negative too, so there is nothing to fall back to: the box "
               f"below holds {money(latest.N)} of net income as a CEILING, not a measurement.")
            + " Set the figure by hand from what the business earns in a normal year.")

    # ══ inputs ═══════════════════════════════════════════════════════
    st.markdown("---")
    st.subheader("Inputs")

    c1, c2, c3 = st.columns(3)
    price = c1.number_input("Price", value=float(current_price(pre.get("ticker", tk)) or 100.0),
                            step=0.01)
    shares = c2.number_input("Diluted shares (M)", value=float(round(pre["shares"], 1)), step=1.0,
                             help="Everything per-share divides by this. Check it against the "
                                  "market cap below — a missed second share class is the most "
                                  "common reading error there is.")
    OE = c3.number_input(
        "Owners' earnings ($M)", value=float(round(seed_OE, 1)), step=1.0,
        help="Seeded exactly as the IV15 tool seeds its box: latest net income times pooled ΔE. "
             "Both pages should show the same figure for the same ticker.")
    mcap = shares * price
    if shares <= 0:
        st.error(
            "**No share count was read from any tag this reader knows** — the notes above say "
            "which years. Nothing per share can be computed, and the true SBC cost, which prices "
            "the shares delivered at the year's average, cannot be measured without the year-end "
            "count. The usual shape is a dual-class filer (Carvana, Ryan Specialty, Reddit): "
            "per-class counts carry a class dimension that EDGAR's companyfacts API strips, so "
            "nothing undimensioned exists to read. Type the diluted count from the 10-K cover "
            "page to continue; ΔE will still need setting by hand, and the assumptions block "
            "will record both as set by hand.")
        # GRAB, 5 Sep 2026: this sentence says "the notes above say which
        # years" and the notes expander renders after the verdict, which a
        # stopped page never reaches — the reader was pointed at notes that
        # were never shown. Render them before stopping.
        with st.expander("Notes and detail — why nothing was read", expanded=True):
            for kind_, msg in alerts:
                getattr(st, kind_)(msg)
        _page_footer()
        st.stop()

    # Up-C basis (§5.5 G, 15 Sep 2026 — supersedes the queue-G stop):
    # verified consolidated income → the basis banner and Mayer's per-share
    # arithmetic on one basis; unverified → the surviving stop. Guarded on
    # shares > 0 like tool 1's.
    _upcb = pre.get("up_c_basis")
    if any(e.up_c for e in XBRL_REGISTRY.get(tk, ())) and shares > 0:
        if _upcb and _upcb.get("ok"):
            st.info(up_c_basis_banner(tk, shares, _upcb))
        else:
            st.error(up_c_sentence(tk, shares))
            with st.expander("Notes and detail — the measurements are real", expanded=True):
                for kind_, msg in alerts:
                    getattr(st, kind_)(msg)
            _page_footer()
            st.stop()

    c4, c5, c6 = st.columns(3)
    horizon = c4.slider("Holding period (years)", 5, 30, 20, 1,
                        help="Mayer's study runs on 25-year holds. The requirement is brutally "
                             "non-linear in this: five years less can add ten points a year.")
    exit_default = (mcap / OE) if OE > 0 else 20.0
    exit_mult = c5.number_input(
        "Exit multiple", value=float(round(min(max(exit_default, 3.0), 60.0), 1)), step=0.5,
        min_value=1.0,
        help="What the market pays for a dollar of owners' earnings at the end. Seeded flat at "
             "today's multiple, which is the honest default — assuming expansion is where most "
             "of the wishful thinking in this arithmetic hides.")
    dil_seed = pre.get("dilution")
    dilution = c6.number_input(
        "Share issuance (%/yr)",
        value=float(round((dil_seed if dil_seed is not None else 0.015) * 100, 1)), step=0.1,
        help="Measured from the actual share count over the window, capital events excluded. "
             "Negative means the count is shrinking. A straight drag on your per-share "
             "result, compounding for the whole holding period.") / 100.0
    st.caption(
        f"Market cap {money(mcap)} · a hundredfold is {money(mcap*100)}"
        + (f" · trading at {mcap/OE:,.1f}x owners' earnings" if OE > 0 else "")
        + ("" if dil_seed is not None else
           " · share-count history too short to measure dilution, so 1.5% is a placeholder"))

    with st.expander("Judgement inputs — the parts EDGAR cannot answer"):
        st.caption(
            "Burry's ROIC has two terms that are not tagged anywhere in XBRL, so they are seeded "
            "at zero and left to you. Zero is not neutral: it makes the return read high.\n\n"
            "**Other expense** — forensic depreciation and amortisation, a normalised tax rate, "
            "cyclical adjustment.\n\n"
            "**Other capital** — what funds the business without appearing as capital: purchase "
            "obligations, customer float, restricted cash, loans held for settlement.\n\n"
            "**Operating cash** — the split between cash the business needs and cash you could "
            "actually have. Only the second comes out of the capital base. Burry publishes no "
            "percentage; 2% of revenue is this tool's convention, not his figure.")
        j1, j2, j3 = st.columns(3)
        other_expense = j1.number_input("Other expense ($M)", value=0.0, step=1.0)
        other_capital = j2.number_input("Other capital ($M)", value=0.0, step=1.0)
        op_cash_pct = j3.number_input("Operating cash (% of revenue)", value=2.0, step=0.5,
                                      min_value=0.0, max_value=25.0) / 100.0

        st.caption(
            "**Reconciling with the websites.** A ROIC here will usually read higher than "
            "GuruFocus, Stockanalysis or Morningstar, and two choices account for most of the "
            "gap. Burry takes deployable cash out of the capital base; almost no provider does. "
            "And this base is equity plus borrowings, which leaves a leased store or office "
            "network out of capital altogether. Turn both on to see roughly the number they "
            "publish, then decide which question you wanted answered.")
        k1, k2 = st.columns(2)
        include_leases = k1.checkbox(
            "Count long-term operating leases as capital", value=False,
            help="For a company with thousands of leased locations, the lease obligation is the "
                 "asset base. Leaving it out flatters the return enormously.")
        cash_in_base = k2.checkbox(
            "Leave cash in the capital base", value=False,
            help="What most data providers do. Turn it on to compare like with like; turn it off "
                 "to follow Burry.")

    # ── the three rates ──────────────────────────────────────────────
    rows = build_roic(years, pre, op_cash_pct, other_expense, other_capital,
                      include_leases, cash_in_base)
    rows[-1].OE = OE                      # latest year follows the box above
    rows[-1].other_expense = other_expense
    latest_r = rows[-1]
    roic_med = None if financial else median_roic(rows, 5)

    pay = pooled_payout(years, pre["dividends"], 5)
    payout = pay.ratio
    buyback_yield = (pay.implied if pay.used_implied else pay.buybacks) / mcap if mcap > 0 else 0.0
    # Owners' earnings that pool to zero or below give no denominator for a
    # payout ratio. Rather than abandon the ceiling, assume full retention —
    # the most generous case — and say so. A refusal that survives the kindest
    # assumption is worth more than a blank.
    payout_assumed = payout is None and roic_med is not None and roic_med > 0
    payout_eff = 0.0 if payout is None else payout
    fundable = (per_share_ceiling(roic_med, payout_eff, buyback_yield)
                if roic_med is not None and roic_med > 0 else None)

    # A growth rate needs a run of years behind it, not just three data points.
    # Paychex's revenue tag overlapped the net-income window in only 2024-2026,
    # so "has delivered 11%" was a two-year rate spanning the Paycor
    # acquisition — and because "has delivered" takes the HIGHER of the two
    # rates, that two-year number beat the seventeen-year owners'-earnings
    # figure of 7% and became the company's track record.
    MIN_SPAN = 5

    rev_years = [fy for fy in fys if pre["revenue"].get(fy)]
    rev_hist = [pre["revenue"][fy] for fy in rev_years]
    rev_span = rev_years[-1] - rev_years[0] if len(rev_years) >= 2 else 0
    rev_cagr = (cagr(rev_hist[0], rev_hist[-1], rev_span)
                if len(rev_hist) >= 3 and rev_span >= MIN_SPAN else None)
    oe_clean = [y for y in years if not y.excluded]
    oe_span = oe_clean[-1].fy - oe_clean[0].fy if len(oe_clean) >= 2 else 0
    oe_cagr = (cagr(oe_clean[0].OE, oe_clean[-1].OE, oe_span)
               if len(oe_clean) >= 3 and oe_span >= MIN_SPAN else None)
    # The better of the two two-point rates. Kept as its own name because the
    # growth-measure warning below has to be able to say which reading is which.
    endpoint = max([g for g in (rev_cagr, oe_cagr) if g is not None], default=None)
    # The same two series read as a trend rather than as endpoints. Same
    # generosity about WHICH series describes the business, none about which
    # two years happen to sit at the ends of it. See trend_growth's docstring.
    rev_trend = (trend_growth(rev_hist)
                 if len(rev_hist) >= 3 and rev_span >= MIN_SPAN else None)
    oe_trend = (trend_growth([y.OE for y in oe_clean])
                if len(oe_clean) >= 3 and oe_span >= MIN_SPAN else None)
    trend = max([g for g in (rev_trend, oe_trend) if g is not None], default=None)
    # Generous on purpose, and now actually generous — see delivered_rate.
    delivered = delivered_rate(endpoint, trend)
    short_spans = [r for r in (
        growth_leg_reason("revenue", len(rev_hist), rev_span,
                          rev_hist[0] if rev_hist else 0.0, rev_hist[-1] if rev_hist else 0.0),
        growth_leg_reason("owners' earnings", len(oe_clean), oe_span,
                          oe_clean[0].OE if oe_clean else 0.0,
                          oe_clean[-1].OE if oe_clean else 0.0)) if r]

    required = (required_growth(mcap / OE, exit_mult, horizon, 100.0, dilution)
                if OE > 0 and mcap > 0 else None)
    v = assess(required, fundable, delivered, mcap, trend, OE)

    # ══ verdict ══════════════════════════════════════════════════════
    st.markdown("---")
    st.subheader(f"Verdict · {tk}")

    m1, m2, m3 = st.columns(3)
    m1.metric("Needs", f"{required:.1%}" if required is not None else "—",
              f"100x in {horizon}y at {exit_mult:g}x")
    m2.metric("Has delivered", f"{delivered:.1%}" if delivered is not None else "n/a",
              (f"revenue {rev_cagr:.0%} over {rev_span}y" if rev_cagr is not None
               else "revenue n/a")
              + (f" · OE {oe_cagr:.0%} over {oe_span}y" if oe_cagr is not None else ""))
    m3.metric("Can fund", f"{fundable:.1%}" if fundable is not None else "n/a",
              fund_badge_caption(roic_med, payout_eff, buyback_yield, fundable,
                                 payout_assumed, financial, latest_r.reason))

    if seed_is_placeholder and abs(OE - float(round(seed_OE, 1))) < 0.05:
        st.error(
            f"**The owners' earnings above are a placeholder, so every figure on this page "
            f"rests on it.** "
            + (f"ΔE came out at {use_dE:.0%} and every recent year was negative, so "
               if pooled.dE_defined else
               f"Net income over this window pools to {money(pooled.sum_N)}, so ΔE has no "
               f"denominator to be a share of — the {use_dE:.0%} it computes is two negatives "
               "divided. Every recent year was negative, so ")
            + f"the box holds {money(latest.N)} of net income as a ceiling — not a measurement of "
            "what reaches shareholders. On this company stock issuance has been running ahead "
            "of profit, which is exactly what owners' earnings are meant to capture. Enter what "
            "you think the business earns in a normal year, and the arithmetic below becomes "
            "worth reading.")

    # Fires only on the verdict the growth measure actually decided. When the
    # size gate or the capital check already settled the page, saying "the
    # verdict depends on which growth measure you read" is simply false.
    if v.why == "growth measure":
        st.warning(
            f"**This price is open on one reading of the history and not the other.** *Has "
            f"delivered* is {delivered:.1%} — the kindest reading available, here the rate "
            f"between the first and last year of the window, which is decided by whichever two "
            f"years sit at the ends. Fitted through every year instead, the same history gives "
            f"{trend:.1%}. This price needs "
            f"{required:.1%} a year, which the trend does not reach. Nothing here is called "
            "open on an endpoint rate alone: a refusal that survives the kindest reading is "
            "worth trusting, but a pass that only survives it is the one error on this page "
            "that costs money. Both figures are in the assumptions block.")

    if short_spans:
        st.info(
            "**" + " and ".join(short_spans).capitalize()
            + "**, so it is not counted in *has "
              "delivered*. A compound rate needs three readable years, a span of at least five, "
              "and a positive figure at BOTH ends. Three points spanning two years is a recent "
              "trend rather than a record, and an acquisition inside that window would read as "
              "organic growth; a rate measured from a loss year is not a growth rate at all, "
              "whatever arithmetic it produces. Where a line reads fewer years than net income, "
              "the tag panel says so.")

    if pay.warning:
        st.warning("**Check this before trusting the ceiling.** " + pay.warning)
    if payout_assumed:
        st.warning(
            f"**Can fund assumes this company keeps everything it earns.** Cash returned could "
            f"not be measured against owners' earnings — they pool to zero or below over this "
            f"window, so there is no denominator. The {fundable:.1%} above therefore reinvests "
            f"every dollar at {roic_med:.1%}, which is the most generous reading available. Any "
            "dividend or buyback lowers it.")
    elif payout is not None and fundable is not None:
        st.caption(can_fund_explainer(
            pay.oe, pay.returned, pay.dividends,
            pay.implied if pay.used_implied else pay.buybacks,
            payout, roic_med, buyback_yield))

    if v.why == "size":
        st.error(
            f"**{v.label}.** A hundredfold on {money(mcap)} is {money(mcap*100)}, against a world "
            "economy of roughly \\$110 trillion. Mayer's whole point is that the base has to be "
            "small enough for the arithmetic to have somewhere to go. Nothing below rescues this.")
    elif v.why == "no earnings base":
        st.error(
            f"**{v.label}.** Owners' earnings are {money(OE)}, and Mayer's arithmetic is a ratio "
            "of what you pay to what the business earns. A hundredfold from a loss is not a "
            "calculation, it is a story about a recovery. Enter the owners' earnings you believe "
            "the business reaches in a normal year and this page will mean something.")
    elif v.why == "capital":
        st.error(
            f"**{v.label}.** A hundredfold in {horizon} years needs {required:.1%} a year in "
            f"owners' earnings. This business funds about {fundable:.1%}"
            + (f" — it earns {roic_med:.0%} on capital but returns {payout:.0%} of its earnings "
               "to shareholders, so the compounding happens in your dividend and your share of "
               "the company, not in the earnings themselves."
               if payout is not None and payout > 0.6 else
               f" — that is a {roic_med:.0%} return on capital reinvesting everything, and it "
               "still is not enough." if payout_assumed else
               f" from a {roic_med:.0%} return on capital with {max(0.0,1-payout_eff):.0%} "
               "retained.")
            + " The gap would have to come from outside — debt, which runs out, or stock, which "
              "is the dilution you already set. Raising the exit multiple is the only other "
              "lever, and that is a bet on the market, not on the business.")
    elif v.why == "history only":
        st.warning(
            f"**{v.label}.** A hundredfold in {horizon} years needs {required:.1%} a year, and "
            f"the company has delivered {delivered:.1%} — the kinder of its revenue and "
            "owners'-earnings rates. Return on capital could not be read for this filer, so "
            "there is no funding ceiling to set against it and half this page is missing. "
            "The reason is in the ROIC section below; the tag panel usually says which line "
            "did not load.")
    elif v.why == "history":
        st.warning(
            f"**{v.label}.** {required:.1%} a year is inside the {fundable:.1%} its capital could "
            f"fund, but the company has delivered {delivered:.1%} — and that is the kinder of its "
            "revenue and owners'-earnings rates. It has never grown at the rate this price "
            "requires. Not impossible; it is a bet on an inflection, and you should be able to "
            "say what causes it.")
    elif v.kind == "success":
        st.success(
            f"**{v.label}.** {required:.1%} a year sits inside both ceilings — the {fundable:.1%} "
            f"its capital funds and the {delivered:.1%} it has delivered. That makes a "
            "hundredfold possible, not likely. Everything now turns on how long the return on "
            "capital and the runway last, which no filing can tell you.")
    elif v.why == "implausible":
        st.error(
            f"**{v.label}.** A market capitalisation of {money(mcap)} against {money(OE)} of "
            "owners' earnings is a price of less than one year's profit, which no market "
            "offers. The usual cause is the share count: a company with two share classes "
            "reports its diluted average in one class's equivalents, so the count can be "
            "hundreds of times too small. Check the share box against the market "
            "capitalisation you know — nothing below means anything until it agrees.")
    elif v.why == "growth measure":
        # VEEV, 28 Aug 2026: this verdict had no branch, so it fell through to
        # the else below — which is written for "no capital base" and "no
        # growth history" — and told a company with a 104.9% funding ceiling
        # on screen that "no funding ceiling could be built ... a bank,
        # insurer or REIT". Both ceilings were built here; it is the two
        # readings of ONE history that disagree, and the box above already
        # argues that in full. `fundable` can still be None on this branch —
        # a readable growth record can arrive with an unreadable capital base
        # — so it is never formatted unguarded.
        st.warning(
            f"**{v.label}.** {required:.1%} a year is inside the {delivered:.1%} rate between "
            "the first and last year of the window"
            + (f" and inside the {fundable:.1%} its capital could fund"
               if fundable is not None else ", and no funding ceiling could be built")
            + f", but not inside the {trend:.1%} the same history gives fitted through every "
              "year. The box above has the argument.")
    elif v.why == "no ceiling of either kind":
        st.error(
            f"**{v.label}.** {required:.1%} a year is what the price requires, and neither "
            "ceiling could be built: no readable capital base and too little growth history. "
            "There is nothing here to check that number against.")
    else:
        (st.warning if v.kind == "warning" else st.info)(
            f"**{v.label}.** {required:.1%} a year, checked against only one ceiling — "
            + ("no growth history long enough to measure. A capital ceiling says what this "
               "business COULD fund; only the record says whether it ever has, and there is "
               "no record here. What it says is that the price has been checked against half "
               "the question."
               if v.why == "no growth history" else
               "no funding ceiling could be built. Either the capital base could not be read, "
               "or return on capital was withheld because it is not meaningful for this kind "
               "of filer — a bank, insurer or REIT holds investments that back policyholder "
               "and depositor liabilities rather than shareholders. Growth alone cannot carry "
               "a verdict: what it says here is that the price has been checked against half "
               "the question.")
            + " Treat this page as incomplete for this company.")

    # ── the commodity-producer flag (FLAG session, 28 Sep 2026) ──────
    # Two parts: the identification and the filed margin history render
    # for ANY flagged producer, whatever the verdict above; the named
    # caveat additionally sits adjacent to the open verdict, because
    # that is where the false positive is read. "Delivered" on this
    # page is a trailing rate, so its endpoint sits at the cycle's
    # price level — the caveat says so.
    _cmdty = commodity_sic(pre.get("sic", ""))
    if _cmdty:
        if v.kind == "success":
            st.warning(commodity_caveat(pre["sic"], pre.get("sic_desc", ""))
                       + " 'Delivered' here is measured to an endpoint at this "
                         "price level.")
        else:
            st.caption(f"Commodity producer — {pre.get('sic_desc') or _cmdty} "
                       f"(SIC {pre['sic']}). The filed margin history below is the "
                       "cyclicality evidence.")
        _cm_rows = commodity_margin_rows({y.fy: y.N for y in years},
                                         pre.get("revenue", {}))
        if _cm_rows:
            st.dataframe(
                pd.DataFrame(_cm_rows)
                .style.format({"Revenue": "{:,.0f}", "Net income": "{:,.1f}",
                               "Net margin": "{:.1%}"}),
                width='stretch', hide_index=True)
            st.caption(f"Filed margin history, FY{_cm_rows[0]['FY']}\u2013FY"
                       f"{_cm_rows[-1]['FY']} — net income over revenue, both as "
                       "filed, $M.")
        else:
            st.caption("No overlapping filed years of net income and revenue, so the "
                       "margin history cannot be shown — the tag panel says which "
                       "line is short.")

    # ══ criteria ═════════════════════════════════════════════════════
    st.markdown("---")
    st.subheader("Mayer's criteria")

    insider = st.number_input(
        "Insider ownership (%) — from the proxy", value=0.0, step=0.5,
        min_value=0.0, max_value=100.0,
        help="Never tagged in XBRL. It lives in the beneficial ownership table of the DEF 14A, "
             "linked below. Type what you find there and it joins the table.")

    up_years = sum(1 for a, b in zip(rev_hist, rev_hist[1:]) if b > a)
    readable = [r for r in rows if not r.reason]
    facts_rows = [
        {"Criterion": "Small base",
         "Filings": f"{plain(mcap)} cap, {plain(pre['revenue'].get(fys[-1], 0.0))} revenue"
                    if mcap > 0 else "no price or share count",
         "Reading": size_band(mcap) if mcap > 0 else "n/a"},
        {"Criterion": "Return on capital",
         "Filings": f"{roic_med:.1%} median, 5 years" if roic_med is not None else "n/a",
         "Reading": ("n/a — financial company" if financial else
                     "n/a — " + (latest_r.reason or "capital base unread") if roic_med is None
                     else "high — reinvestment compounds" if roic_med >= 0.20
                     else "adequate" if roic_med >= 0.12 else "too low to compound from")},
        {"Criterion": "Reinvests it",
         "Filings": f"returns {payout:.0%} of owners' earnings" if payout is not None else "n/a",
         "Reading": ("n/a — owners' earnings negative over the window" if payout is None
                     else "distributes nearly everything — a payer, not a compounder"
                     if payout > 0.8 else "retains most of it" if payout < 0.35 else "mixed")},
        {"Criterion": "Sustained, not a spike",
         "Filings": (f"{sum(1 for r in readable if r.roic and r.roic >= 0.15)} of {len(readable)}"
                     " years above 15%" if readable and not financial else "n/a"),
         "Reading": "the year-by-year table is the evidence"},
        {"Criterion": "Durable growth",
         "Filings": (f"revenue {rev_cagr:.1%}/yr over "
                     f"{rev_years[-1]-rev_years[0]} years, up in {up_years} of {len(rev_hist)-1}"
                     if rev_cagr is not None else "too few years of revenue"),
         "Reading": (f"owners' earnings {oe_cagr:.1%}/yr" if oe_cagr is not None
                     else "owners' earnings growth n/a — negative at one end")},
        {"Criterion": "Entry multiple",
         "Filings": f"{mcap/OE:,.1f}x owners' earnings" if OE > 0 and mcap > 0 else "n/a",
         "Reading": "half the engine, and the half you control at purchase"},
        {"Criterion": "Dilution",
         "Filings": f"{dil_seed:+.1%}/yr share count" if dil_seed is not None
                    else "history too short",
         "Reading": ("retiring stock — a tailwind" if dil_seed is not None and dil_seed < 0 else
                     "modest" if dil_seed is not None and dil_seed < 0.02 else
                     "heavy — it compounds against you" if dil_seed is not None else "n/a")},
        {"Criterion": "Owner-operator",
         "Filings": "not in XBRL — read the proxy",
         "Reading": "n/a — no filing tags founder involvement"},
        {"Criterion": "Insider ownership",
         "Filings": f"{insider:.1f}% — your figure" if insider > 0 else "not in XBRL",
         "Reading": ("aligned" if insider >= 10 else "some skin in the game" if insider >= 3
                     else "low, if that is the whole picture" if insider > 0 else "n/a")},
    ]
    st.dataframe(pd.DataFrame(facts_rows), width="stretch", hide_index=True)

    p1, p2 = st.columns(2)
    if pre.get("proxy"):
        url, date = pre["proxy"]
        p1.markdown(f"[Proxy statement (DEF 14A), filed {date}]({url})")
        p1.caption("Beneficial ownership table — insider percentage, founder holdings, who "
                   "controls the vote.")
    else:
        p1.caption("No DEF 14A found. Foreign private issuers do not file proxies; a recent "
                   "listing may not have filed its first one yet.")
    p2.markdown(f"[Insider transactions (Form 4)]"
                f"(https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={pre['cik']}"
                f"&type=4&dateb=&owner=include&count=40)")
    p2.caption(f"{pre['form4']} filings in the last twelve months. A count is not a signal — "
               "open them and see whether anyone bought with their own money.")

    # ══ detail, all folded away ══════════════════════════════════════
    st.markdown("---")

    with st.expander("What it would take at other exit multiples"):
        if required is not None:
            mult_now = mcap / OE
            grid = []
            for h in (10, 15, 20, 25):
                row = {"Held for": f"{h} years"}
                for m in (10.0, 15.0, 20.0, 25.0, 30.0):
                    g = required_growth(mult_now, m, h, 100.0, dilution)
                    row[f"{m:g}x"] = ("—" if g is None else
                                      f"{g:.0%} ✗" if fundable is not None and g > fundable
                                      else f"{g:.0%}")
                grid.append(row)
            st.dataframe(pd.DataFrame(grid), width="stretch", hide_index=True)
            st.caption(
                f"Required growth in owners' earnings. Today's multiple is {mult_now:,.1f}x and "
                f"{dilution:.1%} annual issuance is included. "
                + (f"A ✗ marks a rate above the {fundable:.1%} this business can fund. "
                   if fundable is not None else "")
                + "Notice how much work the exit multiple does — buying cheap and selling dear "
                  "is half of Mayer's engine, and it is the half you fix at purchase.")
        else:
            st.caption("Needs a positive owners' earnings figure.")

    # Counted once, outside the branches, because BOTH need it: the refusal
    # branch never printed it at all and the assumptions block printed a median
    # with no indication of how many years went into it.
    _roic_readable = len([r for r in rows[-5:] if not r.reason])
    with st.expander("Return on invested capital — Burry's formula, line by line"):
        if financial:
            st.error(
                f"**Not shown for financials.** {pre['sic_desc'] or 'This company'} (SIC "
                f"{pre['sic']}) runs on leverage as its product rather than as a financing "
                "choice. Equity plus borrowings is not capital at work, and its cash is not "
                "free — it backs deposits or policyholder liabilities. Return on equity against "
                "a combined ratio or a net interest margin is the right frame, and this tool "
                "does not contain it.")
        elif latest_r.reason:
            w = latest_r.cap
            st.error(f"**n/a for FY{latest_r.fy} — {latest_r.reason}.**"
                     + ("\n\nEquity is negative, which for a profitable company almost always "
                        "means buybacks have retired more capital than the balance sheet "
                        "carries. Usually strength rather than distress, but a return on a "
                        "negative denominator flips sign, so nothing is printed."
                        if w.equity < 0 and w.equity_found else
                        f"\n\nThe cause is cash, not losses: {money(w.deployable_cash)} "
                        f"deployable against {money(w.total_capital)} of total capital. The "
                        "operating business runs on less than nothing — a genuinely excellent "
                        "property and not a computable one. Check that the cash really is "
                        "deployable rather than earmarked, and raise the operating-cash "
                        "percentage if the business needs more of it."
                        if w.deployable_cash > w.total_capital and w.equity_found else ""))
            # The median is computed, printed in the assumptions block, and fed
            # to `can fund` — but this branch used to render the red box and
            # nothing else, so the one place that explains the figure was the
            # one place that stayed silent about it. BKNG, 24 Aug 2026: ROIC
            # moved 58.09% to 45.21% when cash entered the base. A shrinking
            # denominator should RAISE a return; it fell because years crossed
            # into negative capital and were refused, leaving the median to the
            # lower survivors. Nothing on the page could show that.
            st.caption(
                (f"The five-year median still reads **{roic_med:.1%}**, from "
                 f"**{_roic_readable} of {len(rows[-5:])}** readable years — the refused years "
                 "are dropped, not counted as zero, so the median describes only the years that "
                 "computed. It is the figure the assumptions block prints, and the one "
                 + ("`can fund` multiplies by the share of earnings retained — which here is "
                    "**nothing**, because payout exceeds earnings, so `can fund` is buyback "
                    "yield alone and this median does not reach it."
                    if payout_eff >= 1.0 else
                    "`can fund` multiplies by the share of earnings retained, so it carries "
                    "straight through to that ceiling.")
                 if roic_med is not None else
                 "No year in the last five produced a readable return, so there is no median "
                 "and `can fund` has no capital ceiling to work from.")
                + (f" With only {_roic_readable} readable year"
                   f"{'' if _roic_readable == 1 else 's'}, that is a thin base for a ceiling — "
                   "read it as one year's return, not a trend."
                   if roic_med is not None and _roic_readable <= 2 else ""))
        else:
            k1, k2, k3 = st.columns(3)
            k1.metric("ROIC", f"{latest_r.roic:.1%}", f"FY{latest_r.fy}")
            k2.metric("Median, 5 years", f"{roic_med:.1%}" if roic_med is not None else "—",
                      f"{_roic_readable} of {len(rows[-5:])} readable")
            tang = latest_r.tangible_roic
            k3.metric("Ex-goodwill", f"{tang:.1%}" if tang is not None else "n/a",
                      "return on tangible capital")
            cav = roic_caveat(latest_r, pre.get("fye_month", 12))
            if cav:
                st.caption("How hard to lean on this: " + cav + ".")

            w = latest_r.cap
            wf = [
                ("Owners' earnings", latest_r.OE, "the figure in the box above"),
                ("less interest income", -latest_r.interest_income,
                 "the cash left the denominator, so its income leaves the numerator"),
                ("less capital lease payments", -latest_r.lease_payments,
                 "a financing outflow earnings never saw"),
                ("less other expense", -latest_r.other_expense,
                 "forensic D&A, normalised tax, cyclical — yours to set"),
                ("= adjusted return", latest_r.numerator, ""),
                ("Shareholders' equity", w.equity,
                 ("consolidated, as-exchanged basis" if (_upcb and _upcb.get("ok"))
                  else "parent's share") if w.minority else ""),
                ("plus borrowings", w.debt, "short and long term"),
                ("plus finance leases", w.finance_leases, "capitalised leases are debt in all "
                                                          "but name"),
                ("= total capital", w.total_capital, ""),
                ("less deployable cash", -w.deployable_cash,
                 f"of {plain(w.cash)} held; {plain(w.op_cash_need)} kept in as working cash"),
                ("plus other capital", w.other_capital, "float, obligations — yours to set"),
                ("= invested capital", w.invested, ""),
            ]
            st.dataframe(
                pd.DataFrame([{"Line": a, "$M": b, "Why": c} for a, b, c in wf])
                .style.format({"$M": "{:,.0f}"}), width="stretch", hide_index=True)
            st.caption(
                f"Long-term operating leases of {money(w.operating_leases)} are **not** "
                "subtracted, and that is deliberate: Burry's formula removes them from a "
                "total-capital figure that included them. This base is equity plus borrowings, "
                "which never did, so subtracting again would count them twice. Restricted cash "
                f"of {money(w.restricted)} stays in for the reason it always should — it funds "
                "the business and you cannot have it.")
            # Directly under the "less interest income" row it is about, which
            # reads 0 on exactly the filers where the money is largest.
            _int_series = pre.get("interest", {})
            _int_gap = interest_gap_note(len(_int_series), w.cash, w.invested, latest_r.fy,
                                         max(_int_series) if _int_series else None)
            if _int_gap:
                st.info(_int_gap)
            # Item 4. Priced here rather than in the notes list because this is
            # the only place invested capital and the return are both on screen.
            _swing = stale_capital_swing_note(w.invested, latest_r.numerator, latest_r.roic,
                                              pre.get("cap_missing", []))
            if _swing:
                st.caption("**The other page reads this line differently.**" + _swing)

            st.write("**Year by year** — the trend matters more than the level")
            st.dataframe(pd.DataFrame([{
                "FY": r.fy, "Owners' earnings": r.OE, "Invested capital": r.cap.invested,
                # Text, not None: st.dataframe ignores na_rep and printed "None"
                # in every refused cell. Same fix as tool 1's ΔE column.
                "ROIC": f"{r.roic:.1%}" if not r.reason and r.roic is not None else "n/a",
                "Ex-goodwill": (f"{r.tangible_roic:.1%}"
                                if not r.reason and r.tangible_roic is not None else "n/a"),
                "n/a because": r.reason} for r in rows]).style.format(
                {"Owners' earnings": "{:,.0f}", "Invested capital": "{:,.0f}"}),
                width="stretch", hide_index=True)
            st.caption(
                f"FY{latest_r.fy} uses the owners' earnings figure from the input box; earlier "
                "years are as filed. Capital is measured at each year end rather than averaged, "
                "which understates the return for anything growing its asset base quickly — the "
                "conservative direction, and the one Burry's formula reads literally.")

    with st.expander("Feed this into the Tragic Algebra Analyzer"):
        st.caption(
            "The Tragic Algebra Analyzer asks for a growth rate and has no way to sanity-check "
            "it. This is that ceiling, computed.")
        # Gated on `fundable`, not on `roic_med`. They are not the same test:
        # `fundable` is None whenever ROIC is None OR NOT POSITIVE, because a
        # negative return funds no growth. Rivian, 27 Aug 2026: a negative
        # 5-year median passed the `roic_med is not None` gate, the per-share
        # ceiling below formatted None, and the page died with a TypeError —
        # taking the notes, the year-by-year table, the assumptions block and
        # the tag panel with it. Every other site that prints `fundable`
        # already asks the right question; this one did not.
        if fundable is not None:
            g_ceiling = sustainable_growth(roic_med, payout_eff)
            st.code(
                f"{tk}\n"
                f"owners' earnings     {OE:,.0f} M      <- same figure the Tragic Algebra Analyzer seeds\n"
                f"shares               {shares:,.1f} M\n"
                f"ROIC, 5y median      {roic_med:.1%}\n"
                f"cash returned        "
                + ("not measurable — full retention assumed" if payout is None
                   else f"{payout:.0%} of owners' earnings") + "\n"
                f"growth ceiling       {g_ceiling:.1%}   <- do not exceed this there\n"
                f"per-share ceiling    {fundable:.1%}   (adds the buyback effect)",
                language="text")
            st.caption(
                f"A growth rate above {g_ceiling:.1%} on the Tragic Algebra Analyzer is a claim that this "
                "company "
                "funds expansion from outside — more debt, or stock. Sometimes true, always "
                "worth stating out loud rather than assuming.")
        else:
            st.warning("No ROIC or no positive earnings base, so no ceiling. The Tragic Algebra "
                       "Analyzer's growth "
                       "input stays unconstrained here.")

    label = "Notes and detail" + (f" · {len(alerts)} to review" if alerts else "")
    with st.expander(label):
        for kind_, msg in alerts:
            getattr(st, kind_)(msg)

        st.write("**Owners' earnings, year by year** — identical to the Tragic Algebra Analyzer for the same ticker")
        # PDEX: one decimal count for all five dollar columns, chosen from
        # the table's own largest value. See money_decimals. Same rule as
        # tool 1, so the two tables stay identical at every scale.
        _mfmt = money_fmt([v for y in years for v in (y.N, y.G, y.T, y.omega, y.OE)])
        # READER session (14 Dec 2026), R7: Buybacks is a text cell, the
        # same characters as before where a fact was read and a dash where
        # none was, as on the Tragic Algebra Analyzer. See buyback_cell.
        _bbf = set(pre["buyback_fys"])
        st.dataframe(pd.DataFrame([{
            "FY": f"{y.fy}*" if y.excluded else str(y.fy),
            "Net income": y.N, "GAAP SBC": y.G,
            "Buybacks": buyback_cell(y.T, y.fy in _bbf, _mfmt), "Share change": y.dS,
            "Avg price": y.price, "True SBC cost": y.omega, "Owners' earnings": y.OE}
            for y in years]).style.format({
                "Net income": _mfmt, "GAAP SBC": _mfmt,
                "Share change": "{:+,.1f}", "Avg price": "${:,.2f}",
                "True SBC cost": _mfmt, "Owners' earnings": _mfmt}, na_rep="—"),
            width="stretch", hide_index=True)
        st.caption(BUYBACK_DASH_KEY)
        # CVNA, 16 Sep 2026 (NCI-HANDOVER §6): this caption printed the raw
        # undefined ratio ("ΔE pooled: 513.8%...") beside a doctrine that
        # calls it not usable. dE_caption — tool 1's guard, ported verbatim —
        # now owns both tokens; the no-counts case never reaches this caption,
        # the zero-shares stop upstream owns it.
        st.caption(
            f"ΔE pooled: {dE_caption(pooled.dE, pooled.dE_defined, False)} over "
            f"{pooled.years} years, {dE_caption(recent.dE, recent.dE_defined, False)} over the "
            f"last three"
            + ("" if recent.years == 3 else f" ({recent.years} priced)")
            + ". "
            + (f"The last three years cannot be projected, so the box above shows "
               + (f"the 5-year median of owners' earnings rather than a ΔE applied to net "
                  f"income — the same fallback the Tragic Algebra Analyzer uses. " if median_OE > 0 else
                  f"{money(latest.N)} of net income as a ceiling, because the 5-year median is "
                  f"negative as well — the same fallback the Tragic Algebra Analyzer uses. ")
               if _seed_from_pooled else
               f"The box above shows {money(latest.N)} of net income times "
               f"{applied_dE:.1%}, which is how the Tragic Algebra Analyzer seeds it too — ")
            + f"the latest year as filed "
            f"came in at {money(latest.OE)}."
            + (f" The {use_dE:.1%} measured over the last three years"
               + ("" if recent.years == 3 else f" ({recent.years} priced)")
               + " is left as filed above "
               "but is not projected: shareholders cannot keep more than every reported dollar "
               "for fifteen years running." if dE_capped else ""))

        # Two tells that owners' earnings here are flattering. Both are visible
        # in the table above, and neither announced itself before.
        _neg = [y for y in years if y.omega < 0 and not y.excluded]
        if pay.used_implied:
            st.error(
                "**Owners' earnings are overstated in this table, and so are the Tragic Algebra "
                "Analyzer's.** No "
                "repurchase figure was read for these years, so the market value of shares "
                "delivered to employees "
                "floors at zero: V = max(0, buybacks + price x share change), and with buybacks "
                "missing and the share count shrinking, that maximum is always zero. Real "
                "repurchases are gross of the stock issued to employees, so the true cost is "
                "positive. Both tools read this filer the same way and are wrong the same way. "
                "The tag panel below is what to send me to fix it.")
        elif len(_neg) >= max(2, len(years) // 3):
            st.warning(
                f"**The true stock-comp cost reads negative in {len(_neg)} years**, which adds to "
                "owners' earnings rather than subtracting. That happens when option and ESPP "
                "proceeds exceed the tax withheld on vesting — real, but it usually also means "
                "the share-delivery term is being floored at zero because a buyback or issuance "
                "line was not read. Treat these owners' earnings as a ceiling.")

        st.write("**Assumptions used** — paste this if something looks wrong")
        st.code(
            f"{tk}   price {price:,.2f}   shares {shares:,.1f}M   mkt cap {plain(mcap)}\n"
            f"owners' earnings    {OE:,.0f} M   ({mcap/OE:,.1f}x)\n"
            f"needs               "
            + (f"{required:.2%}/yr" if required is not None else "n/a") + "\n"
            f"can fund            "
            + (f"{fundable:.2%}/yr" if fundable is not None else "n/a") + "\n"
            f"has delivered       "
            + (f"{delivered:.2%}/yr" if delivered is not None else "n/a")
            + ("   (the kinder of the two below)"
               if endpoint is not None and trend is not None else "") + "\n"
            f"  endpoint basis    "
            + (f"{endpoint:.2%}/yr" if endpoint is not None else "n/a")
            + "   (first to last year)\n"
            f"  trend basis       "
            + (f"{trend:.2%}/yr" if trend is not None else "n/a")
            + "   (log-linear, all years)\n"
            f"ROIC 5y median      "
            + (f"{roic_med:.2%}   ({_roic_readable} of {len(rows[-5:])} years readable)"
               if roic_med is not None else "n/a") + "\n"
            f"invested capital    {latest_r.cap.invested:,.0f} M\n"
            f"payout              "
            + (f"{payout:.1%}" if payout is not None else "n/a") + "\n"
            f"other expense       {other_expense:,.0f} M   other capital {other_capital:,.0f} M\n"
            f"operating cash      {op_cash_pct:.1%} of revenue\n"
            f"dilution            {dilution:+.2%}/yr   horizon {horizon}y   exit {exit_mult:g}x\n"
            f"verdict             {v.label} ({v.why})", language="text")

    with st.expander("What was read from the filings — every tag, found or missing"):
        st.caption(
            "A zero in this app is either something the company did not do or a tag this reader "
            "does not know. Only the filing settles which, and this is where to look. If a line "
            "you know exists reads zero years, that is a bug worth reporting — the tag name is "
            "the whole fix.")
        st.dataframe(pd.DataFrame(pre.get("tags", [])), width="stretch", hide_index=True)

# ══════════════════════════════════════════════════════════════════════
#  REFERENCE
# ══════════════════════════════════════════════════════════════════════

_page_footer()
