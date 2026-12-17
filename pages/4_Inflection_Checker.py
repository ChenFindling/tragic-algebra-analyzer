"""
Inflection Checker
==================
A page for companies whose income statement looks terrible but whose trend
tells a story: revenue compounding, losses narrowing, operating leverage
appearing. It answers two questions in order — is that story actually visible
in the annual filings, and if it continues, what is it worth at 15%.

THREE PARTS, AND WHICH IS WHOSE
-------------------------------
1. The trend evidence is this app's own design. Ten years of GAAP operating
   margin, gross margin, incremental margin, total costs against revenue,
   cash burn against cash, and dilution as the price of the runway. No
   published framework — it is what a careful reader tabulates.
2. The pricing is Burry's Stage 0, on tool 1's engine: project the margin
   geometrically from the company's own trend to a stated terminal margin
   over stated years, then run the normal stages at the 15% required return.
   A geometric margin path times a geometric revenue path IS a constant
   growth rate, so IVParams.stage0_years / stage0_growth carry it exactly.
3. The refusals are this app's, and they fire often. The rule that does not
   move: the page never prints a number it cannot stand behind.

The reader below is tool 1's, copied verbatim (a Streamlit page cannot be
imported without executing its UI) with four lines added that tools 1 and 2
do not fetch: operating income, gross profit / cost of revenue, cash from
operations and capital expenditure. Everything else — the Year dataclass,
pooling, the IV ladder, the seed helper, split handling, the share ladder,
the tag panel — is unchanged, and the self-test pins the ported engine
against tool 1's Alphabet figures.

Run:  streamlit run Home.py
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
import os
import statistics
import threading
import time
from dataclasses import dataclass, field

import pandas as pd
import requests
import streamlit as st

# ══════════════════════════════════════════════════════════════════════
#  CONSTANTS
# ══════════════════════════════════════════════════════════════════════

# The SEC requires a real contact address in the User-Agent and blocks generic
# ones. Keep it OUT of the repo: set it in Streamlit secrets (Settings →
# Secrets) as   sec_contact = "you@example.com"   and it never appears in your
# source. Falls back to an environment variable for local runs.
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

# SEC allows 10 requests/second per user agent and blocks offenders. One person
# clicking around never gets close; ten people sharing an app, or one watchlist
# run, easily does. All SEC traffic funnels through _sec_get, which spaces
# requests process-wide and backs off when throttled.
_SEC_MIN_INTERVAL = 0.15          # ~6.7 req/s, comfortably inside the limit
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
            time.sleep(2 ** attempt)          # 1s, 2s, 4s
            continue
        r.raise_for_status()
    raise RuntimeError(
        "SEC is throttling this app. Wait a minute and try again. If it keeps happening, "
        "check that SEC_HEADERS at the top of the file has a real email address in it — "
        "the SEC blocks generic user agents outright.")


@dataclass(frozen=True)
class Tier:
    stage1_years: int
    stage2_years: int
    stage2_multiplier: float
    terminal_growth_cap: float
    debt_capacity_ebitda: float

    @property
    def horizon(self) -> int:
        return self.stage1_years + self.stage2_years

    traded_multiple: float = 14.5

    @property
    def perpetuity_equivalent(self) -> float:
        """(1+g)/(r-g) at r=15% — the multiple this tier's own terminal growth
        already implies. A useful floor, but too punitive as a default: Burry
        applies 'a multiple based on my experience with traded multiples' to
        year-15 earnings, and traded multiples sit well above perpetuity maths."""
        return (1 + self.terminal_growth_cap) / (0.15 - self.terminal_growth_cap)

    @property
    def default_exit_multiple(self) -> float:
        return self.traded_multiple


# Stage durations, multipliers, terminal caps and debt capacity are published.
# The traded exit multiple is NOT — these are calibrated so that the growth rate
# needed to reproduce a published IV15 matches the company's actual growth.
# Adobe is the anchor: at 14.5x, reaching his $262 needs 11.1% growth, and Adobe
# grew 11%. Treat them as reasonable starting points, not gospel.
AICT: dict[str, Tier] = {
    "Fortress": Tier(8, 16, 0.70, 0.07, 3.0, 20.0),
    "Castle":   Tier(7, 13, 0.55, 0.05, 2.5, 16.0),
    "Chapel":   Tier(5, 10, 0.45, 0.04, 2.0, 14.5),
    "Stone":    Tier(4,  7, 0.35, 0.03, 0.0,  9.0),
    "Wood":     Tier(2,  4, 0.25, 0.00, 0.0,  5.0),
}

TIER_BLURB = {
    "Fortress": "regulated or platform; owns its AI; no acute seat risk",
    "Castle":   "strong moat; owned AI at material scale; outcome fairly certain",
    "Chapel":   "acute AI threat but owned AI at decent scale plus switching costs",
    "Stone":    "meaningful threat without strong adaptability, or chronic pressure",
    "Wood":     "borrowed AI; no credible R&D; direct attack from foundation models",
}

VALUATION_BRACKETS = [(0.50, 35), (0.75, 32), (0.90, 28), (1.00, 24), (1.25, 20),
                      (1.50, 17), (2.00, 14), (3.00, 8), (5.00, 5), (10.0, 3)]

RUNG_MEANING = {8: "baseline intrinsic value, upper", 10: "baseline intrinsic value, lower",
                12: "a fair price", 15: "the benchmark buy target",
                18: "deep margin of safety", 20: "crisis pricing"}

# ══════════════════════════════════════════════════════════════════════
#  TRAGIC ALGEBRA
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
    cash_settled_sbc: bool = False   # MELI-style: no equity gap to close
    excluded: str = ""        # non-empty means capital formation, not pay

    @property
    def C(self) -> float:
        return self.Cw - self.Ce

    @property
    def V(self) -> float:
        """Market value of shares delivered to EMPLOYEES.

        Floored at zero: you cannot deliver a negative number of shares.

        `A` is stock issued to buy a company, and it is netted out here rather
        than through dS. The protocol has always excluded M&A issuance — it is
        a corporate transaction, not pay — but the exclusion was routed through
        the share count, which meant finding a tagged number of SHARES. Filers
        mostly do not publish one. Salesforce publishes the dollar
        consideration instead, and a tagged value is better than a count in any
        case, because the count has to be priced at the year's average while
        the value is what the deal actually cost.

        Untreated, Slack put $11.3B and Tableau $15.6B into Salesforce's
        stock-comp column. Pooled dE read 19.7% against Burry's published
        54.7%, and four separate years printed dE below -200%.
        """
        if self.cash_settled_sbc:
            return 0.0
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
    def gaap_overstatement(self) -> float:
        return (self.sum_omega - self.sum_G) / self.sum_OE if self.sum_OE else float("nan")

    @property
    def street_overstatement(self) -> float:
        return self.sum_omega / self.sum_OE if self.sum_OE else float("nan")

    @property
    def dE_defined(self) -> bool:
        """dE = OE/N only means something when N is positive.

        With a negative denominator the sign flips and a loss-making company
        that ALSO bled value to stock comp reports a healthy-looking positive
        ratio. HubSpot: cumulative net income -$587M, owners' earnings
        -$3,964M, dE = +675%. Read naively that looks excellent. It is the
        opposite."""
        return self.sum_N > 0

    @property
    def tragic_tier(self) -> bool:
        return self.sum_OE < 0

    def retention(self, t: int) -> float:
        """dE ** t. Under the assumption that the dilution pace producing this
        dE persists, this approximates the per-share level after t years
        relative to an undiluted path. dE itself is a level ratio (OE/N),
        not an annual retention factor — constant dE with N growing at g
        grows OE at g. The 11 Sep 2026 Reddit concession; the metric and
        banner wording carry the condition out loud."""
        return self.dE ** t

    def true_cagr(self, gaap_growth: float) -> float:
        """(1 + g) * dE - 1: per-share growth IF the dilution pace producing
        this dE persists — the conditional form (11 Sep 2026 concession).
        The 1/(1+g) break-even holds only under that assumption."""
        return self.dE * (1.0 + gaap_growth) - 1.0


def pool_recent(years: list[Year], n: int = 3) -> Pooled:
    """Pooled dE over just the last n years.

    The long window is the honest diagnostic, but where capital policy has
    changed the recent regime is what should feed a forward estimate.
    Salesforce is the clear case: 54.7% pooled over eleven years, 90.4% over
    the last three once buybacks overwhelmed issuance.
    """
    return pool(years[-n:])


def pool(years: list[Year]) -> Pooled:
    years = [y for y in years if not y.excluded]
    sN = sum(y.N for y in years)
    if not years or sN == 0:
        raise ValueError("Not enough data to pool.")
    return Pooled(
        dE=sum(y.OE for y in years) / sN,
        sum_N=sN, sum_OE=sum(y.OE for y in years),
        sum_omega=sum(y.omega for y in years), sum_G=sum(y.G for y in years),
        years=len(years),
    )


# ══════════════════════════════════════════════════════════════════════
#  INTRINSIC VALUE LADDER
# ══════════════════════════════════════════════════════════════════════


@dataclass
class IVParams:
    OE: float               # $M
    shares: float           # M
    tier: str
    growth: float           # decimal
    net_cash: float = 0.0   # $M
    exit_multiple: float = 20.0
    blend: float = 0.5      # weight on the perpetuity model
    stage0_years: int = 0
    stage0_growth: float = 0.0
    m2_style: str = "dcf"   # "dcf" = discount the stream, then a year-15 exit
                            # multiple. "hold" = buy, let it compound, sell in
                            # year 15 — no interim cash. See note below.


def _stream(p: IVParams, n: int) -> list[float]:
    t = AICT[p.tier]
    g2 = p.growth * t.stage2_multiplier
    out, e = [], p.OE
    for y in range(1, n + 1):
        if y <= p.stage0_years:
            g = p.stage0_growth
        elif y <= p.stage0_years + t.stage1_years:
            g = p.growth
        else:
            g = g2
        e *= 1.0 + g
        out.append(e)
    return out


def intrinsic_value(p: IVParams, required_return_pct: float) -> float:
    """IV15 -> intrinsic_value(p, 15).

    Two models sharing one earnings stream, blended:
      model 1  stages 1 and 2, then a terminal perpetuity at the tier cap
      model 2  project to year 15, apply a market multiple

    Every rung is a full re-run at its own discount rate. Scaling one rung off
    another does not work — published IV12/IV15 ratios span 1.33 to 1.44.

    A negative result is meaningful: no share price delivers that return.
    """
    r = required_return_pct / 100.0
    t = AICT[p.tier]
    if r <= t.terminal_growth_cap or p.shares <= 0:
        return float("nan")

    n = t.horizon + p.stage0_years
    s = _stream(p, n)
    pv = sum(cf / (1 + r) ** y for y, cf in enumerate(s, 1))
    m1 = pv + s[-1] * (1 + t.terminal_growth_cap) / (r - t.terminal_growth_cap) / (1 + r) ** n

    # Two readings of the Buffett leg, and the published figures do not settle
    # which is right:
    #   "dcf"  — a normal DCF that finishes with a market multiple instead of a
    #            perpetuity. Fits Salesforce, Adobe, Paycom at blends of 0.5-1.
    #   "hold" — buy the business, let it reinvest, sell in year 15. No interim
    #            cash reaches you. Only this reading reaches Paylocity's
    #            published IV15, but it makes the blend a ~3x lever.
    s2 = _stream(p, 15)
    if p.m2_style == "hold":
        m2 = s2[-1] * p.exit_multiple / (1 + r) ** 15
    else:
        pv2 = sum(cf / (1 + r) ** y for y, cf in enumerate(s2, 1))
        m2 = pv2 + s2[-1] * p.exit_multiple / (1 + r) ** 15

    return (p.blend * m1 + (1 - p.blend) * m2 + p.net_cash) / p.shares


def model_legs(p: IVParams, required_return_pct: float = 15.0) -> tuple[float, float]:
    """Per-share value from each leg, so the blend's effect is visible rather
    than buried. A wide spread means the blend choice is doing a lot of work."""
    a = IVParams(**{**p.__dict__, "blend": 1.0})
    b = IVParams(**{**p.__dict__, "blend": 0.0})
    return (intrinsic_value(a, required_return_pct),
            intrinsic_value(b, required_return_pct))


def ladder(p: IVParams) -> dict[int, float]:
    return {n: intrinsic_value(p, n) for n in (8, 10, 12, 15, 18, 20)}


def expected_return(price: float, p: IVParams) -> float:
    """IVB — the CAGR implied by today's price. Needs no required return chosen
    in advance, which arguably makes it the most useful single output."""
    lo, hi = AICT[p.tier].terminal_growth_cap + 1e-6, 3.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if intrinsic_value(p, mid * 100) > price else (lo, mid)
    out = (lo + hi) / 2
    # Saturating at the ceiling is not a 300% forecast, it means the inputs are
    # wrong — nearly always a bad share count.
    return float("inf") if out > 2.5 else out


def solve_growth(target_iv15: float, p: IVParams,
                 lo: float = -0.30, hi: float = 1.00) -> float | None:
    """Growth rate reproducing a given IV15, by bisection.

    Intrinsic value rises monotonically with growth, so bisection is exact
    enough and avoids a scipy dependency for one root-find.
    """
    f = lambda g: intrinsic_value(IVParams(**{**p.__dict__, "growth": g}), 15) - target_iv15
    flo, fhi = f(lo), f(hi)
    if flo != flo or fhi != fhi or flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def valuation_points(ratio: float) -> int:
    if ratio < 0:
        return -2
    for ceiling, pts in VALUATION_BRACKETS:
        if ratio <= ceiling:
            return pts
    return -2


def zone(ratio: float) -> tuple[str, str]:
    if ratio < 0:
        return "Not investible", "error"
    if ratio <= 1.0:
        return "Fat Pitch", "success"
    if ratio <= 1.5:
        return "Just Outside", "info"
    return "Out Field", "error"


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
    "SHD": (["WeightedAverageNumberOfDilutedSharesOutstanding",
             "WeightedAverageNumberOfSharesOutstandingDiluted"], []),
    # Shares issued for reasons that are NOT compensation. The extraction
    # protocol excludes these from dS explicitly: M&A issuance, public
    # offerings and debt-to-equity conversions are corporate transactions,
    # not pay. Salesforce issued heavily for Slack, Tableau, MuleSoft and
    # Informatica; charging those to employees makes dE far too negative.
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
    # ── Added for this page only (31 Aug 2026). Tools 1 and 2 do not read an
    # operating line; this page projects one. Signed, NOT abs() — a loss is
    # the whole point. Gross profit is optional: many filers tag only cost
    # of revenue, so the page derives it and says so; where neither is tagged
    # the gross-margin cell is refused rather than guessed.
    "OI":   (["OperatingIncomeLoss"], ["ProfitLossFromOperatingActivities"]),
    "GP":   (["GrossProfit"], ["GrossProfit"]),
    "COGS": (["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold",
              "CostOfServices"], ["CostOfSales"]),
    "CFO":  (["NetCashProvidedByUsedInOperatingActivities",
              "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
             ["CashFlowsFromUsedInOperatingActivities"]),
    "CAPEX": (["PaymentsToAcquirePropertyPlantAndEquipment",
               "PaymentsToAcquireProductiveAssets"],
              ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"]),
    # IFRS names on OI, COGS, CFO and CAPEX (1 Sep 2026): Grab reports in
    # USD under IFRS, so tool 1's net-income fallback let it load and this
    # page then read no operating line at all.
}

BALANCE = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue",
             "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "sti":  ["ShortTermInvestments", "MarketableSecuritiesCurrent",
             "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    # LongTermInvestments is LAST because it is broader, not a synonym. The two
    # ahead of it are debt securities — cash-like, and safe to add to net cash.
    # LongTermInvestments is total long-term investments and can hold strategic
    # equity stakes in other companies, which are not deployable cash.
    # Booking Holdings, 24 Aug 2026: it tagged AvailableForSale...Noncurrent for
    # the last time in 2010 and has used LongTermInvestments since 2017, so the
    # page carried a fifteen-year-old balance into today's net cash with no note.
    # The recency rule promotes the fresher tag and the fallback note names the
    # swap — which is the point of keeping the narrower one preferred.
    "lti":  ["MarketableSecuritiesNoncurrent",
             "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent",
             "LongTermInvestments"],
    # DebtLongtermAndShorttermCombinedAmount is LAST because it is broader, not
    # a synonym: it is the whole debt balance, long-term and current together.
    # Progressive, 25 Aug 2026: it does not tag LongTermDebtNoncurrent at all
    # and stopped tagging LongTermDebt after 2015, so the capital base carried
    # no borrowings from 2016 on — $6,897M missing at FY2025 with nothing on the
    # page to show it. Its LongTermDebtCurrent is tagged and reads exactly zero
    # every year, so the combined figure double-counts nothing here.
    # Keeping the two narrower tags preferred is what confines this to filers
    # where they have gone stale, and makes the fallback note name the swap.
    "ltd":  ["LongTermDebtNoncurrent", "LongTermDebt",
             "DebtLongtermAndShorttermCombinedAmount"],
    "std":  ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings", "CommercialPaper"],
    # Not debt in Burry's sense — his ROIC formula subtracts long-term operating
    # leases from capital rather than treating them as borrowings. Shown so a
    # retailer's zero-debt line doesn't look like a failed lookup.
    "lease": ["OperatingLeaseLiabilityNoncurrent", "OperatingLeaseLiability"],
}

ANNUAL_FORMS = ("10-K", "10-K/A", "20-F", "40-F")

# The display name for each balance-sheet line, in panel order. Hoisted out of
# the panel builder so the staleness guard below reads the same list: a guard
# that keeps its own copy is one edit away from checking a line the panel does
# not show, or missing one it does.
BALANCE_ROWS = (
    ("Cash", BALANCE["cash"]),
    ("Short-term investments", BALANCE["sti"]),
    ("Long-term investments", BALANCE["lti"]),
    ("Long-term debt", BALANCE["ltd"]),
    ("Short-term debt", BALANCE["std"]),
    ("Operating leases", BALANCE["lease"]),
)


@st.cache_data(ttl=86400, show_spinner=False)
def _ticker_map() -> dict[str, str]:
    r = _sec_get("https://www.sec.gov/files/company_tickers.json", timeout=15)
    return {e["ticker"].upper(): str(e["cik_str"]).zfill(10) for e in r.json().values()}


@st.cache_data(ttl=86400, show_spinner=False)
def _sic(cik: str) -> tuple[str, str]:
    """SIC code and description, for sector-specific guards."""
    try:
        j = _sec_get(f"https://data.sec.gov/submissions/CIK{cik}.json", timeout=20).json()
        return str(j.get("sic", "")), str(j.get("sicDescription", ""))
    except Exception:
        return "", ""


def is_financial(sic: str) -> bool:
    """SIC 6000-6799: banks, insurers, brokers, REITs. For these, investments
    back policyholder or depositor liabilities and are not shareholder cash, so
    a balance-sheet 'net cash' figure is meaningless and hugely overstated."""
    return sic.isdigit() and 6000 <= int(sic) <= 6799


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


FILL_KEYS = {"T", "Cw", "Ce", "DIV", "INT", "LEASEPAY", "CAPEX", "MA", "OFFER", "CONV", "G", "N",
             "OI", "GP", "COGS", "CFO"}   # the four lines this page adds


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

# Build-A-Bear, 29 Aug 2026: the holes note said "nothing read for FY2018".
# Nothing was missing. BBW moved its year end from late December to the
# Saturday nearest 31 January in 2018, so fiscal 2017 ended December 2017 and
# fiscal 2018 ended February 2019, and a reader that names each year by the
# calendar year it ended in puts consecutive filings on labels two apart. The
# figures were right; the sentence was false. Telling the two cases apart
# needs the period-end MONTH, which the reader sees and discards — that is
# the proper fix and it is queued. Until then a one-label hole says which
# two things it can be, and asserts neither.
HOLE_OR_FYE_CHANGE = (
    " A single missing label can also be a change of fiscal year end: consecutive filings "
    "whose year end moved by more than a month land on labels two apart, and nothing is "
    "missing. The period-end dates in the filing settle which this is.")

DE_SEED_CEILING = 1.00    # highest dE that may be projected forward
DE_UNUSABLE_ABOVE = 1.25  # above this, refuse rather than cap


def seed_dE(measured: float) -> float:
    """The dE to project forward. Never above 100%; the measurement is untouched."""
    return min(measured, DE_SEED_CEILING)


def dE_was_capped(measured: float) -> bool:
    """True when the projection is being held below what the filings measured."""
    return DE_SEED_CEILING < measured <= DE_UNUSABLE_ABOVE


def buybacks_shrank_count(win) -> bool:
    """Did buybacks actually retire more stock than this window issued?

    The ONLY thing that licenses saying so. VEEV, 28 Aug 2026: the capped-ΔE
    note named buybacks as the cause of a 113.5% reading on a company whose
    share count ROSE in all three years of the window and which repurchased
    nothing at all until FY2026. ΔE above 100% has a second cause with no
    buyback in it — the stock-comp cost measured off the share count pooling
    below the GAAP charge — and the note has to know which one it found.

    XPEL, 29 Aug 2026: the same wrong sentence by another door. Nothing
    bought back in FY2023-24, $3.0M in FY2025, and the count moved by about
    -0.04M on 27.6M over the window — enough to pass both tests above. The
    excess over 100% was 3.8, which is exactly the GAAP charge of 7.6 less
    the measured cost of 3.8: the second cause, with a token buyback standing
    in front of it. So a third question: were there enough buyback dollars
    to account for the excess being credited to them? Apple, PDEX and Adobe
    clear it by orders of magnitude; XPEL's 3.0 against 3.8 does not, and
    gets the sentence that names the charge instead.
    """
    excess = sum(y.G - y.omega for y in win)
    return (sum(y.T for y in win) > 0 and sum(y.dS for y in win) < 0
            and sum(y.T for y in win) >= excess)


def dE_projectable(p: "Pooled") -> bool:
    """Can this ΔE be applied to next year's profit?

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
    radio captions and to the wording of the refusals, but not to the gate
    that decides whether the number gets projected.
    """
    return p.dE_defined and 0.0 < p.dE <= DE_UNUSABLE_ABOVE


def stale_instant_lines(bal_fy: dict[str, str], ni_fy: int,
                        rows=BALANCE_ROWS) -> list[tuple[str, int, int]]:
    """Balance-sheet lines whose latest year trails net income's. ITEM 9.

    Item 1a refuses when NET INCOME is old. The same disease turned up on
    lines that have nothing to do with earnings, and with no symptom at all:
    AutoZone's short-term debt ends FY2014, Adobe's old debt tag ended FY2009,
    Progressive's goodwill ends FY2022. The year-by-year table ran to the
    current year and every other line was current. A wrong number, silently.

    INSTANTS ONLY, and that restriction is the whole design. A flow line can
    legitimately stop: Booking's acquisitions ended in 2018, and Progressive
    genuinely stopped repurchasing stock after 2016 — its share count rose in
    seven of the nine years since. A guard that does not draw that distinction
    fires on every healthy company. A BALANCE SHEET cannot stop. Every 10-K
    reports the position at fiscal year end, so if net income reached FY2025
    and a balance line stops at FY2014, one of two things is true and both are
    wrong on the page:

      - the balance is still there under a tag this reader does not know, or
      - the company no longer has that line and the figure should be zero.

    `g()` takes max(d.items()) per line independently, so either way the last
    figure found is carried into today's net cash as though it were current.

    Any gap at all counts. No threshold is invented here: unlike item 1a,
    which tolerates two years because a December filer read in January sits
    behind its own newest 10-K, both years compared here come out of the SAME
    filings, so a gap of one is already a gap.

    Lines with no data at all are excluded — the panel already says "none of
    the tags this reader knows are in the filing", which is a different
    finding with a different fix.
    """
    out = []
    for name, ks in rows:
        fy = bal_fy.get(ks[0], "—")
        if not fy.isdigit():
            continue
        if int(fy) < ni_fy:
            out.append((name, int(fy), ni_fy - int(fy)))
    return out


# How each balance-sheet line enters net cash. Leases are 0 because they do
# not: they are shown, and handled inside tool 2's capital base instead.
NET_CASH_SIGN = {"Cash": 1, "Short-term investments": 1, "Long-term investments": 1,
                 "Long-term debt": -1, "Short-term debt": -1, "Operating leases": 0}


def stale_swing_note(net_cash: float, contributions: list[tuple[str, float]]) -> str:
    """How much of net cash rests on a figure that is being carried forward.

    ITEM 4, and the reason it is a note rather than a rule. The two pages treat
    a stale balance-sheet line in opposite ways — this one carries the last
    figure found forward, tool 2 adds the missing component as zero — and
    NEITHER is conservative in general, because the direction flips with the
    side of the balance sheet:

      asset carried forward  -> overstates cash    -> flatters IV15
      asset zeroed           -> understates cash   -> conservative
      liability carried fwd  -> subtracts a stale, usually smaller debt
      liability zeroed       -> ignores the debt entirely -> flatters badly

    Adobe is the proof that unifying on zero would be worse, not better:
    `LongTermDebtNoncurrent` stopped at FY2009, and zeroing it would have
    dropped $6.1B of real debt instead of subtracting $1.0B of stale debt.
    So neither treatment is imposed. The size of what is at stake is stated
    and the reader is pointed at the tag, which is what actually fixed Adobe,
    Progressive and TransDigm.

    Returns "" when no stale line touches net cash — an operating-lease line
    is reported by the caller but moves nothing here.
    """
    live = [(n, v) for n, v in contributions if abs(v) > 0.05]
    if not live:
        return ""
    alt = net_cash - sum(v for _, v in live)
    return (f" Net cash reads {net_cash:,.0f}M with "
            + ", ".join(f"{n.lower()} at {abs(v):,.0f}M" for n, v in live)
            + f" carried forward; treated as zero instead it would read {alt:,.0f}M, a swing of "
            + (f"{abs(alt - net_cash):,.1f}M" if abs(alt - net_cash) < 1 else f"{abs(alt - net_cash):,.0f}M")
            + ". Which of the two is right depends on whether the "
              "balance moved to another tag or genuinely ended, so the tag name is the fix and "
              "neither figure is guessed at here.")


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


def shd_input_seed(diluted: float, wv: dict, split_factor: float) -> tuple[float, str]:
    """SHD input-seed fallback (HANDOVER §1.10 job 3, the RDDT-era item;
    landed 16 Sep 2026).

    The seed cascade read `wavg` from dual_class_signal's same-year
    comparison value, which is 0.0 whenever the outstanding and average
    series share no year — including the shape where the year-end count
    reads NOTHING at all (an unregistered dual-class trio). The filled
    weighted-average series may still know a count, and the Hundred
    Bagger Checker already seeds from it (202.1M for RDDT, before the
    per-filing XBRL route served that name). A labeled average beats an
    empty box. Scaled like every other share figure.

    Returns (seed, note); the note is empty when the fallback did not
    fire, and the seed is the input unchanged.
    """
    if diluted > 0 or not wv:
        return diluted, ""
    fy = max(wv)
    seed = wv[fy] / 1e6 * split_factor
    return seed, (
        f"The diluted share count is seeded from the weighted-average diluted count "
        f"({seed:,.1f}M, FY{fy}) because no year-end share count was read. That count "
        "is an average over the year rather than a year-end snapshot, so check it "
        "against the market cap. The yearly table still has no share series: the true "
        "stock-comp cost and ΔE stay unmeasured there and need setting by hand.")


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
    """Currency this filer actually reports in.

    Everything downstream assumes USD. A foreign private issuer filing a 20-F
    in EUR has perfectly good data under a EUR unit key that this reader never
    looks at, which used to surface as 'no net income found' and blame the
    taxonomy. Naming the currency turns a confusing dead end into a clear
    limitation.
    """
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
            d = dt.datetime.utcfromtimestamp(ts)
            out[f"{d.year:04d}-{d.month:02d}"] = float(c)

    # Yahoo has used both {"numerator": 2, "denominator": 1} and
    # {"splitRatio": "2:1"} over the years, and returns the block under
    # different keys depending on the endpoint version. Parse defensively:
    # a split this reader cannot read must leave the factor at 1.0 rather
    # than throw, because the whole price series is riding on this call.
    splits: dict[str, float] = {}
    for s in ((res.get("events") or {}).get("splits") or {}).values():
        try:
            day = dt.datetime.utcfromtimestamp(int(s["date"])).date().isoformat()
        except (KeyError, TypeError, ValueError, OSError):
            continue
        num, den = s.get("numerator"), s.get("denominator")
        if not (num and den):
            try:
                num, den = str(s.get("splitRatio", "")).split(":")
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
    vals, d = [], s
    while d <= e:
        v = closes.get(f"{d.year:04d}-{d.month:02d}")
        if v:
            vals.append(v)
        d = (d.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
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


MAX_SPLIT = 200.0   # no real split comes near this; see split_adjust


def split_adjust(shares: dict[int, float]) -> tuple[dict[int, float], list[str]]:
    """Restate historical share counts onto the current basis.

    Gate 3 of the published QA protocol: year-on-year share counts must stay
    within [0.35, 2.85]. Outside that band is a stock split, not real dilution.

    This matters enormously. XBRL reports shares as-filed, so pre-split years
    carry the old basis, while market prices are already split-adjusted. Mixing
    the two makes dS jump by the whole split in one year, and since
    V = T + P x dS, the SBC cost explodes. ServiceNow's 5-for-1 turned a
    pooled dE of about -79% into -2391%.
    """
    # Drop non-positive entries first. Dual-class filers report each class
    # separately and a class can read as zero in some years; a zero here made
    # the reverse-split branch compute 1/0.
    shares = {k: v for k, v in shares.items() if v and v > 0}
    fys, notes = sorted(shares), []
    if len(fys) < 2:
        return dict(shares), notes
    adjusted, factor = {}, 1.0
    for i in range(len(fys) - 1, -1, -1):
        fy = fys[i]
        adjusted[fy] = shares[fy] * factor
        if i > 0 and shares[fys[i - 1]] > 0:
            # Raw-to-raw. Comparing the ADJUSTED current year against the raw
            # prior year re-detects the same split on every pass and compounds
            # the factor geometrically.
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
            # A share count that MULTIPLIES from a small base is usually a
            # listing, not a split. Splits move a large, established count.
            if ratio > 2.85 and shares[fys[i - 1]] < 25e6:
                continue
            if ratio > 0 and (ratio > 2.85 or ratio < 0.35):
                # Round to a plausible split ratio. Reverse splits must be
                # rounded on the reciprocal: round(0.1 * 2) / 2 is zero.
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
                                 "restated onto the current basis; without this the SBC cost "
                                 "would be wildly overstated. A first listing or a "
                                 "recapitalisation produces the same jump and this reader "
                                 "cannot tell them apart, so if the company did not split, the "
                                 "restated years are wrong.")
    return adjusted, notes


TAG_LABELS = {
    "N": "Net income", "G": "GAAP stock comp", "T": "Buybacks",
    "Cw": "Tax withheld on vesting", "Ce": "Option / ESPP proceeds",
    "REV": "Revenue", "INT": "Interest income", "LEASEPAY": "Finance lease payments",
    "DIV": "Dividends paid", "CAPEX": "Capital expenditure",
    "MA": "Shares issued for acquisitions", "OFFER": "Shares issued in offerings",
    "CONV": "Shares from conversions",
    "MAV": "Value of stock issued for acquisitions",
    "OI": "Operating income", "GP": "Gross profit", "COGS": "Cost of revenue",
    "CFO": "Cash from operations",
    # Without an entry here the panel printed the raw dictionary key "SHD"
    # beside a "— Shares: diluted average" row and looked like a duplicate.
    # They are two different reads of the same idea: this one is unfilled and
    # feeds the dual-class check, the row below is filled across three tags
    # and feeds the share ladder. Named for what it is used for.
    "SHD": "Diluted shares — dual-class check",
}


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


def split_asof(share_fys, fy_ends: dict, cover_asof: str = "",
               use_cover: bool = False) -> str:
    """The date the share counts in use were filed as of. BRIEF ITEM 1c.

    A post-filing split is detected by comparing split dates against this
    anchor: anything AFTER it has not reached the filings, so the counts need
    scaling. The anchor was taken from the NET INCOME series, which is a
    different series that can end in a different year.

    The damage runs one way. Where the share counts stop before net income
    does — AutoZone's stop at FY2018 against earnings reaching FY2025 — the
    anchor reads 2025 and a split in, say, 2020 looks OLDER than the data.
    It is not: the 2018 counts are pre-split and never get scaled, so every
    per-share figure, market cap and IV15 is wrong by the split ratio. The
    brief called this out and the earlier fix folded in the cover-page date
    instead, which repairs it only when the cover-page route happens to win.

    Anchoring to the year of the series actually being scaled fixes it for
    every route. The cover-page date is still folded in where that route won,
    because a cover figure is dated at the FILING rather than the year end and
    is therefore the more recent evidence.
    """
    fys = [fy for fy in (share_fys or [])]
    asof = fy_ends.get(max(fys), "") if fys else max(fy_ends.values(), default="")
    if use_cover and cover_asof:
        asof = max(asof, cover_asof)
    return asof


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


def growth_trend_phrase(cagr3: float, latest: float) -> str:
    """Describe a change in growth rate without lying about its direction.

    Shell, 26 Aug 2026: -6.1% latest against -11.2% over three years satisfied
    `latest - cagr3 > 0.05` and printed "revenue growth is accelerating" about
    a company whose revenue was shrinking in both readings. Arithmetically an
    increase, verbally false. The sign of each rate decides the words.
    """
    if latest > cagr3:
        if latest <= 0:
            return "shrinking, though less quickly than it was"
        return "growing faster than it was" if cagr3 > 0 else "back in growth after shrinking"
    if latest < 0 <= cagr3:
        return "shrinking after growing"
    return "shrinking faster than it was" if latest < 0 else "growing more slowly than it was"


def treasury_signal(shares_out: dict[int, float], wavg: dict[int, float],
                    ratio: float = 1.15) -> tuple[bool, int | None]:
    """Is the tagged share count inflated by treasury stock? Compared IN ONE YEAR.

    The test is sound: a year-end count materially above the weighted-average
    diluted count means treasury shares are being counted, because the average
    excludes them by construction. What was unsound was the years it compared.
    It took max(shares_out) against max(wavg) with nothing requiring those to
    be the same year, and on a filer whose tagged series stopped years ago the
    gap it measured was mostly elapsed time.

    AutoZone, checked against EDGAR on 26 Aug 2026. The ladder reads
    CommonStockSharesOutstanding here, which stops at FY2018:

        CommonStockSharesOutstanding     FY2018   25.7M
        WeightedAverageNumber...Diluted  FY2018   27,424,000   ratio 0.94
        WeightedAverageNumber...Diluted  FY2025   17,245,000   ratio 1.49
        (CommonStockSharesIssued         FY2018   27,530,000   ratio 1.004)

    In its own year the count sits BELOW the diluted average, which is what
    dilution looks like and the opposite of a treasury block — and the issued
    tag beside it is barely above. The guard fired anyway, and the note told
    the reader the difference was "sitting in treasury": a false statement
    about that company, produced entirely by seven years of buybacks between
    one series' last year and the other's.

    Returns (fired, year). With no year in common the test is SKIPPED rather
    than guessed at: a series with no overlap at all is a coverage problem, and
    the sparse branch is what handles those.
    """
    common = set(shares_out) & set(wavg)
    if not common:
        return False, None
    fy = max(common)
    return shares_out[fy] > ratio * wavg[fy], fy


def dual_class_signal(outstanding: dict[int, float], wavg: dict[int, float],
                      factor: float = 1.0) -> tuple[str, int | None, float, float]:
    """Is the outstanding count missing a share class? Compared IN ONE YEAR.

    ITEM 7. Two defects, one fix.

    First, the same cross-year comparison treasury_signal had: it took
    max(shares_out) against max(SHD) with nothing tying them to a year. Under a
    heavy buyback an outstanding count from 2025 against an average from 2019
    reads like a missing share class, and a genuine dual-class filer whose
    outstanding tag is current would read clean.

    Second, the series. The ladder fills the weighted-average from three tags
    (diluted, its alternate spelling, and BASIC as a last resort); the
    dual-class test read `SHD`, which is unfilled and knows two. A filer that
    tags only the basic count therefore had a `_wv` for the ladder and nothing
    here, so the test silently did not run and a missing share class would have
    gone unreported. Same idea, two lengths, and the shorter one was guarding.
    Both now read the filled series.

    Returns (kind, fy, outstanding, wavg) with kind one of:
      "dual" — outstanding is far below the average: classes are missing
      "gap"  — a smaller divergence, worth naming but not worth overriding
      "none" — agreement, or no year in common to compare in
    """
    common = set(outstanding) & set(wavg)
    if not common:
        return "none", None, 0.0, 0.0
    fy = max(common)
    o = outstanding[fy] / 1e6
    w = wavg[fy] / 1e6 * factor
    if o <= 0 or w <= 0:
        return "none", fy, o, w
    if o / w < 0.65:
        return "dual", fy, o, w
    if abs(o / w - 1) > 0.03:
        return "gap", fy, o, w
    return "none", fy, o, w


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


def holes_note(fys) -> str | None:
    """The note for a window whose labels are not consecutive, or None.

    Paychex is the case it was written for: net income read for 2009-2015 and
    2024-2026, ten rows spanning eighteen years, two eras blended. A gap of
    exactly one label is different — see HOLE_OR_FYE_CHANGE — and gets the
    clause that says so. Wording unchanged otherwise.
    """
    span = max(fys) - min(fys) + 1
    if span <= len(fys):
        return None
    missing = [y for y in range(min(fys), max(fys) + 1) if y not in fys]
    return (
        f"**The filing history has holes.** {len(fys)} annual figures span {span} calendar "
        f"years, with nothing read for FY{missing[0]}"
        + (f"-FY{missing[-1]}" if len(missing) > 1 else "")
        + ". The year-by-year table draws these rows next to each other as though they were "
          "consecutive. Growth rates here are measured across the real calendar gap, so they "
          "are not wrong, but they blend two eras of the company with a hole in the middle — "
          "and the pooled ΔE weights whichever era has more years. The tag panel shows how "
          "many years each line actually read."
        + (HOLE_OR_FYE_CHANGE if len(missing) == 1 else ""))


def negative_sbc_note(years) -> str | None:
    """The note for a true stock-comp cost that reads below zero, or None.

    Two ways it earns a note. Many years: the count test, unchanged since it
    was written — Rivian trips it at 3 of 7 and must go on doing so. One year
    of a size that swamps everything else: BellRing FY2020, 28 Aug 2026, the
    only negative year in its window and so invisible to the count, reading
    -524 against a GAAP charge of 2 and net income of 24. Owners' earnings
    for the year came out at 550 and its ΔE cell at 2342.1%, and nothing on
    the page mentioned it. With no withholding line found, a negative reading
    IS option and ESPP proceeds, and proceeds twenty times the year's profit
    are the October 2019 spin-off financing tagged where exercises would be —
    the same shape as Rivian's FY2019 pre-IPO round. The size test: the
    negative cost outweighs the year's net income, so the year's owners'
    earnings are at least double what was reported. A negative year that
    fails both tests gets nothing, as before.
    """
    kept = [y for y in years if not y.excluded]
    neg = [y for y in kept if y.omega < 0]
    if len(neg) >= max(2, len(years) // 3):
        return (
            f"The true stock-comp cost reads negative in {len(neg)} of {len(years)} years, which "
            "ADDS to owners' earnings instead of subtracting and pushes ΔE above 100%. It happens "
            "legitimately when option and ESPP proceeds exceed the tax withheld, but it is also "
            "what a missing buyback or issuance line looks like. Check the tag panel below: if "
            "buybacks read fewer years than net income, that is the cause and ΔE here is a "
            "ceiling rather than a measurement.")
    big = [y for y in neg if abs(y.omega) > abs(y.N)]
    if big:
        y = max(big, key=lambda y: abs(y.omega))
        return (
            f"The true stock-comp cost reads {y.omega:,.0f}M in FY{y.fy} against a GAAP charge of "
            f"{y.G:,.0f}M and net income of {y.N:,.0f}M, so that year's owners' earnings of "
            f"{y.OE:,.0f}M are more than double what was reported. A negative reading means option "
            "and ESPP proceeds exceeded the tax withheld, and proceeds that dwarf both the charge "
            "and the year's profit are almost always financing — a listing, a spin-off or an "
            "offering — tagged where employee exercises would be. The year is not excluded from "
            "the pooled figures, so that year's ΔE cell, and any pool that includes it, is a "
            "ceiling rather than a measurement.")
    return None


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


def load(ticker: str, n_years: int = 10):
    cmap = _ticker_map()
    resolved = resolve_ticker(ticker, cmap)
    if resolved is None:
        raise ValueError(
            f"'{ticker}' is not in the SEC company list. Class shares are listed with a "
            "hyphen rather than a dot — BRK-B, BF-B, HEI-A — and both spellings are "
            "accepted here, so this is more likely a delisted, foreign or private company.")
    ticker = resolved
    facts = _facts(cmap[ticker])
    sic, sic_desc = _sic(cmap[ticker])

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
                "currency throughout, and mixing a euro income statement with a dollar share "
                "price would produce numbers that look fine and are wrong. Foreign private "
                "issuers filing in their home currency are not supported on this page. "
                "Use the Non-US Checker page.")
        raise ValueError(
            f"No annual net income found for {ticker}. The filer uses tags this reader does "
            "not recognise, which happens with unusual structures and some foreign issuers. "
            "Nothing can be computed without it.")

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
    # Bind `notes` HERE, not further down. The share-count ladder below appends
    # to it, and Python makes a name local to the whole function the moment it
    # is assigned anywhere in it — so initialising notes after the ladder threw
    # UnboundLocalError on every ticker that tripped the ladder (AZO, HRB, TDG)
    # while leaving every other ticker working. Keep this line above the ladder.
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
    # Read separately from shares_out purely so the tag panel can report how many
    # years each source covers. TDG's bug was invisible until the panel showed
    # CommonStockSharesOutstanding at 3 years against a 16-year cover page.
    _c_out = _instant(facts, ["CommonStockSharesOutstanding"], unit="shares")
    _c_iss = _instant(facts, ["CommonStockSharesIssued"], unit="shares")
    _treas = _instant(facts, ["TreasuryStockCommonShares", "TreasuryStockShares",
                              "TreasuryStockNumberOfSharesHeld",
                              "TreasuryStockCommonSharesHeld"], unit="shares")
    _share_route = "as tagged"
    _route_note, _route_extra = None, None
    _route_first = None
    if _wv and shares_out:
        _lat, _latw = max(shares_out), max(_wv)
        _win0 = sorted(series["N"])[-n_years:]
        _static = len({round(v) for v in shares_out.values()}) <= 2
        # Same year on both sides, or no test at all — see treasury_signal.
        _treasury, _treas_fy = treasury_signal(shares_out, _wv)
        # A third failure, found on TransDigm: the tagged series is neither
        # inflated nor static, just SHORT. CommonStockSharesOutstanding covered
        # 3 of 10 years against a 16-year cover page, so the share change read
        # +0.0 in every year and the whole buyback fell on employees — the same
        # damage as the treasury case, arriving by a different door. Coverage is
        # the thing to test, not the symptom that first made it visible.
        # Captured before shares_out is replaced below, or the note would count
        # coverage of the series that WON rather than the one it is describing.
        _covered_by = dict(shares_out)
        _sparse = sum(1 for fy in _win0 if fy in shares_out) < 0.6 * len(_win0)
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
            else:
                _pick, _share_route = _wv, "the weighted-average diluted count"
            shares_out, _extra = split_adjust(_pick)
            # The abandoned first-choice series' split notes go with the
            # series (TM's phantom pair; residue sweep, 16 Sep 2026).
            notes[:] = switched_series_notes(notes, _split_notes0, _extra)
            # Held back until the post-filing split factor below is known, so
            # the figures quoted are on the same basis as every other share
            # count on the page. Booking is the case: 64.5M against 32.6M is
            # the right ratio in units nothing else on the page uses.
            # For the treasury branch the figures and the year are the ONES THE
            # TEST USED, not the newest of each series independently.
            # `_covered_by`, NOT `shares_out`: shares_out has already been
            # replaced by the series that WON, so reading it here quoted the
            # cover-page count the ladder switched TO rather than the tagged
            # count it switched FROM. Booking printed "791.8M against a
            # weighted-average diluted count of 816.0M — that far above the
            # average means issued shares" about a figure BELOW the average.
            _t_fy = _treas_fy if _treasury and _treas_fy is not None else _lat
            _route_first = min(_covered_by)
            _route_note = (share_route_kind(_treasury, _static, _sparse,
                                            _route_first, max(_covered_by),
                                            _win0[0], _win0[-1]),
                           _covered_by.get(_t_fy, _was) if _treasury else _was,
                           _wv.get(_t_fy, _wv[_latw]) if _treasury else _wv[_latw],
                           _share_route,
                           sum(1 for fy in _win0 if fy in _covered_by), len(_win0), _t_fy)
            if _share_route.startswith("the weighted"):
                _route_extra = (
                    "That count is an average over each year rather than a year-end snapshot, so "
                    "its change lags the repurchase and the true stock-comp cost below will be "
                    "erratic — compare it against the GAAP charge before trusting any year.")

    # Checked HERE, outside the ladder, against whichever series won. Inside
    # the ladder it could only fire when the ladder RAN, and the ladder is
    # gated on `_wv and shares_out` — so the filer shape that needs it most
    # could never receive it. Shell tags none of the US-GAAP share concepts, so
    # both series were empty, the ladder was skipped, and a 4-year cover page
    # covered 4 of 10 years in silence.
    _win_cov = sorted(series["N"])[-n_years:]
    _cov_n = sum(1 for fy in _win_cov if fy in shares_out)
    if _win_cov and _cov_n < 0.6 * len(_win_cov):
        notes.append(
            f"Only {_cov_n} of the {len(_win_cov)} years in this window have a share count from "
            "any tag this reader knows. Years without one show no share change, so their "
            "stock-comp cost is the whole buyback and their owners' earnings are understated. "
            "Treat the year-by-year table as partial.")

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
    # change was being priced at a market price on the other basis, market cap
    # was wrong by the split factor, and IV15 — a per-share figure built on the
    # filed count — was being compared against a price that was not.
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
    # (dilution, P/IV15, market cap) comes out invariant.
    _asof = split_asof(shares_out, {fy: v[1] for fy, v in series["N"].items()},
                       _cover_asof(facts), _share_route == "the 10-K cover page")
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
              f"same basis. Without this the market cap would be wrong by that factor and IV15 "
              f"would be measured against a price it does not match. The next annual filing "
              f"makes the adjustment unnecessary and it will stop being applied.")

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

    fys = sorted(series["N"])[-n_years:]
    # Below this there is no history to reason about. Toyota returned two years
    # and the page rendered a full verdict on them. ΔE is pooled over roughly a
    # decade and IV15 projects fifteen years past it; four annual figures is the
    # least that can carry either.
    if len(fys) < 4:
        raise ValueError(
            f"Only {len(fys)} year(s) of annual figures could be read for {ticker}"
            + (f" (FY{min(fys)}" + (f"-FY{max(fys)})" if len(fys) > 1 else ")") if fys else "")
            + ". ΔE is a pooled figure over roughly ten years and IV15 projects fifteen more, "
              "so both are statements about a long run of history. Four years is the minimum "
              "this tool will reason from. A recent listing, a filer using tags this reader "
              "does not know, or a foreign issuer are the usual causes.")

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

    non_sbc_total = 0.0
    _off_returned = 0.0
    _off_ret_years: list[int] = []
    # Presence in at least 70% of the window years = the cadence the
    # returned note claims (the KNSL amendment, 12 Sep 2026).
    _off_persistent = (sum(1 for _fy in fys if _fy in series.get("OFFER", {}))
                       >= 0.7 * len(fys))
    years: list[Year] = []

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
        price = _avg_price(closes, start, end) or 0.0

        years.append(Year(fy=fy, N=N / 1e6, G=get("G"), T=get("T"), dS=dS,
                          Cw=get("Cw"), Ce=get("Ce"), price=price, A=get("MAV")))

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

    # An IPO converts preferred to common and sells new stock in one go. Valuing
    # that at the market price treats a capital raise as compensation, which is
    # what drives absurd negative dE for recently listed companies. The tell is
    # the first year a market price exists carrying a share jump no payroll
    # could produce.
    # Compensation dilutes 1-3% of the share count a year. Alphabet's worst year
    # is 1.4%, Meta's 1.6%. A double-digit jump is a capital event — a listing,
    # an all-stock acquisition or a secondary — and pricing it at market charges
    # the whole deal to employees. Broadcom's VMware year alone put roughly $86B
    # of phantom SBC cost into a 10-year pool that should total $51.6B.
    priced = [i for i, y in enumerate(years) if y.price > 0]
    for i in priced:
        base = shares_out.get(fys[i] - 1, 0.0) / 1e6
        if base <= 0:
            continue
        jump = years[i].dS / base
        first_priced = (i == priced[0])
        if jump > (0.25 if first_priced else 0.15):
            kind = "listing year" if first_priced else "share-funded acquisition"
            years[i].excluded = kind
            notes.append(
                f"FY{years[i].fy} excluded — the share count rose {jump:.0%} in one year, which "
                "no payroll produces. That is a "
                + ("listing: preferred converts to common and new stock is sold."
                   if first_priced else
                   "capital event — an all-stock acquisition or an equity raise.")
                + " Counting it as compensation would swamp every other year in the pool. The "
                  "pooled figures now cover fewer years, so read them with that in mind.")

    if non_sbc_total:
        notes.append(f"Excluded {non_sbc_total:,.1f}M shares issued for acquisitions, offerings "
                     "or conversions — those are corporate transactions, not compensation. "
                     "Where a company issues stock for deals this matters a great deal.")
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

    # MOVED BELOW THE WITHHOLDING GUARD, 26 Aug 2026. `omega` is a live property
    # over `Cw`, so this ratio changes the moment the guard above zeroes a
    # rejected withholding line — and the note used to be computed before that
    # and printed after it. AutoZone said 41.7x while its own table said 6.5x;
    # TransDigm said 4.9x against a table giving 3,334/1,095 = 3.05x, the gap of
    # 2,031 being exactly the four years the guard rejected. The threshold is
    # unchanged: AZO still clears 4x at 6.5x and keeps its note, TDG falls under
    # it at 3.05x and loses the note entirely. That is correct, not a
    # regression — TransDigm's true cost really is large next to its GAAP charge
    # because of its option-plus-dividend-equivalent structure, not because
    # non-pay issuance is being miscounted.
    _kept = [y for y in years if not y.excluded]
    _sg = sum(y.G for y in _kept)
    _som = sum(y.omega for y in _kept)
    if _sg > 0 and _som / _sg > 4.0:
        notes.append(
            f"True SBC cost is {_som/_sg:.1f}x the GAAP charge. Across the whole NASDAQ-100 that "
            "ratio is about 1.9x and the worst single name is 3.6x, so anything past roughly 4x "
            "usually means shares issued for something other than pay — an offering, an "
            "acquisition or a preferred conversion — are being counted as compensation. Treat ΔE "
            "here as a floor, not a measurement.")

    # Count OR size — see negative_sbc_note. BellRing FY2020 was one year
    # among nine and the largest distortion in its table.
    _neg_note = negative_sbc_note(years)
    if _neg_note:
        notes.append(_neg_note)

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
    _holes = holes_note(fys)
    if _holes:
        notes.append(_holes)

    # READER session (14 Dec 2026). The last argument is the condition of the
    # block below, word for word: where that block prints, this note does not.
    _ws = withholding_stops_note(series.get("Cw", {}), series.get("G", {}),
                                 not any(y.Cw for y in years) and not capped_any)
    if _ws:
        notes.append(_ws)

    if not any(y.Cw for y in years) and not capped_any:
        # The "flattering" claim holds only where the GAAP charge itself read.
        # On Shell neither read, and the buyback was charged in full as stock
        # comp in six years — understating owners' earnings, the exact
        # opposite of what this note asserted.
        notes.append("No tax-withholding line found. That understates the SBC cost, so "
                     "owners' earnings here are flattering rather than conservative."
                     if any(y.G for y in years) else
                     "Neither a stock-comp charge nor a tax-withholding line was found. With no "
                     "charge to size it against, any year that also lacks a share count charges "
                     "its whole buyback as compensation, so owners' earnings in those years are "
                     "understated rather than flattering. Check the tag panel before using them.")

    _bal: dict[str, list[str]] = {}
    # Coverage and latest year are captured HERE, from the same read that
    # feeds net cash, rather than looked up again when the panel is built. A
    # panel running its own lookup can report a series the page did not use.
    _bal_n: dict[str, int] = {}
    _bal_fy: dict[str, str] = {}

    _skips: list[tuple[str, int, str, int]] = []

    _bal_v: dict[str, float] = {}

    def g(ks):
        src: list[str] = []
        d = _instant(facts, ks, "USD", src, _skips, prefer_recent=True)
        v = (max(d.items(), default=(0, 0.0))[1]) / 1e6
        _bal[ks[0]] = src
        _bal_n[ks[0]] = len(d)
        _bal_fy[ks[0]] = _latest_fy(d)
        # Kept so the item 9 note can say what the carried-forward figure is
        # worth. See stale_swing_note.
        _bal_v[ks[0]] = v
        return v

    cash_total = g(BALANCE["cash"]) + g(BALANCE["sti"]) + g(BALANCE["lti"])
    debt_total = g(BALANCE["ltd"]) + g(BALANCE["std"])
    lease_total = g(BALANCE["lease"])
    net_cash = cash_total - debt_total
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
    _stale_bal = stale_instant_lines(_bal_fy, years[-1].fy if years else 0)
    if _stale_bal:
        notes.append(
            "**A balance-sheet line here stops before net income does.** "
            + "; ".join(f"{_n.lower()} ends at FY{_y}, {_g} year{'s' if _g > 1 else ''} behind"
                        for _n, _y, _g in _stale_bal)
            + f". Net income reaches FY{years[-1].fy if years else 0}, and a balance sheet is "
              "reported at every year end, so this is not the company having a quiet year — "
              "either the balance moved to a tag this reader does not know, or the line ended "
              "and the figure should now be zero. Net cash above carries the last figure found "
              "forward as though it were current, so it is wrong in one direction or the other."
            + stale_swing_note(
                net_cash,
                [(_n, NET_CASH_SIGN.get(_n, 0) * _bal_v.get(dict(BALANCE_ROWS)[_n][0], 0.0))
                 for _n, _y, _g in _stale_bal])
            + " The tag panel names the tag; that name is usually the whole fix.")
    if debt_total == 0 and lease_total > 0:
        notes.append(f"No funded debt found, which for many companies is simply true — plenty "
                     f"fund themselves entirely from operations. It does carry "
                     f"{lease_total:,.0f}M of long-term operating "
                     "lease obligations — real commitments, but Burry's framework handles leases "
                     "inside the capital base rather than as borrowings, so they are not "
                     "subtracted here.")
    if is_financial(sic):
        notes.append(f"{sic_desc or 'Financial company'} (SIC {sic}). Investments here back "
                     "policyholder or depositor liabilities rather than belonging to "
                     "shareholders, so net cash has been set to zero. This page does not price "
                     "financials; the Financials Checker prices banks, insurers, REITs and "
                     "client-asset brokers on tangible book, returns and payout.")
        cash_total = debt_total = net_cash = 0.0

    # First in the list, because it governs how every other note reads.
    _unread = [_l for _l, _empty in (("stock compensation", not any(y.G for y in years)),
                                     ("the share count", not shares_out),
                                     ("the balance sheet", cash_total == 0 and debt_total == 0))
               if _empty]
    _ff = foreign_filer_note(_nsrc[0] if _nsrc else "", _unread)
    if _ff:
        notes.insert(0, _ff)

    # Most recent shares OUTSTANDING beats trailing weighted-average diluted.
    # Under a heavy buyback the weighted average is stale and systematically
    # high, which depresses every per-share figure. Adobe: 427M weighted vs
    # ~408M actual, a 4.7% error straight through to IV15.
    # Shares outstanding is preferred (buybacks make the trailing weighted
    # average stale), BUT under a dual-class structure the outstanding count is
    # tagged per class and we may be seeing only one of them. Weighted-average
    # diluted is reported consolidated, so when the two diverge by more than a
    # buyback could explain, trust the diluted figure.
    # `_wv` rather than series["SHD"]: same idea, filled from three tags
    # instead of two. See dual_class_signal. The scaling is still applied, or
    # the test compares a post-split count against a pre-split one and fires on
    # a company with one share class.
    _dc_kind, _dc_fy, _dc_out, _dc_wv = dual_class_signal(shares_out, _wv, _split_factor)
    outstanding = shares_out[max(shares_out)] / 1e6 if shares_out else 0.0
    wavg = _dc_wv
    diluted = outstanding or wavg
    # SHD input-seed fallback — see shd_input_seed: `wavg` above is a
    # same-year comparison artifact and reads 0.0 for the read-nothing
    # trio shape even when the filled series knows a count.
    diluted, _shd_note = shd_input_seed(diluted, _wv, _split_factor)
    if _shd_note:
        notes.append(_shd_note)
    if _dc_kind != "none":
        if _dc_kind == "dual":
            # The COMPARISON is same-year; the count that replaces it must
            # still be the most recent one, or a filer whose average stops in
            # 2019 would be valued on a 2019 share count.
            diluted = _wv[max(_wv)] / 1e6 * _split_factor
            notes.append(f"In FY{_dc_fy} shares outstanding read as {_dc_out:,.1f}M but "
                         f"weighted-average diluted is {_dc_wv:,.1f}M — too big a gap for "
                         "buybacks. This usually means multiple share classes and only one was "
                         f"picked up. Using the diluted figure ({diluted:,.1f}M); check it "
                         "against the market cap below.")
        else:
            # Both figures from FY{_dc_fy}, so the ratio quoted is the one tested.
            notes.append(f"In FY{_dc_fy} shares outstanding read {_dc_out:,.1f}M against "
                         f"weighted-average diluted {_dc_wv:,.1f}M. Using the current count; "
                         "buybacks make the average stale.")

    rev = series.get("REV", {})
    ry = sorted(rev)
    latest_rev = rev[ry[-1]][2] / 1e6 if ry else 0.0
    # Seed from the LATEST year-over-year rate, not a 3-year CAGR. A trailing
    # CAGR averages in growth that has already ended: Paycom decelerated 23% ->
    # 11% -> 9% -> 7%, and its 3-year CAGR still reads 8.9%. Forward-looking
    # valuation should start from the most recent rate, with the CAGR shown
    # alongside so the trend is visible.
    growth, raw_growth, cagr3 = 0.08, None, None
    if len(ry) >= 2 and rev[ry[-2]][2] > 0 and rev[ry[-1]][2] > 0:
        raw_growth = rev[ry[-1]][2] / rev[ry[-2]][2] - 1
    if len(ry) >= 4 and rev[ry[-4]][2] > 0 and rev[ry[-1]][2] > 0:
        cagr3 = (rev[ry[-1]][2] / rev[ry[-4]][2]) ** (1 / 3) - 1
    if raw_growth is not None and cagr3 is not None and cagr3 - raw_growth > 0.05:
        notes.append(
            f"Revenue is {growth_trend_phrase(cagr3, raw_growth)} — {cagr3:.1%} over three "
            f"years but {raw_growth:.1%} "
            "in the latest. The seed uses the recent rate. Burry typically goes lower still: he "
            "projects owners' earnings, not revenue, and cuts further for competitive and AI-era "
            "risk. For Paycom his figure implies about 3.5% against 7% recent revenue growth.")
    elif raw_growth is not None and cagr3 is not None and raw_growth - cagr3 > 0.05:
        notes.append(
            f"Revenue is {growth_trend_phrase(cagr3, raw_growth)} — {cagr3:.1%} over three "
            f"years, {raw_growth:.1%} in the latest. The seed uses the recent rate; satisfy "
            "yourself it is durable.")

    # Applied to EVERY company, not just one branch above. A company emerging
    # from near-zero revenue throws an enormous rate that must never compound
    # for fifteen years; ROIC is the real ceiling and hypergrowth belongs in a
    # short Stage 0 instead.
    if raw_growth is not None:
        growth = max(-0.10, min(raw_growth, 0.25))
        if abs(raw_growth - growth) > 1e-9:
            notes.append(
                f"Latest revenue growth is {raw_growth:.0%}, which is a launch rate, not a "
                f"durable one — capped at {growth:.0%} for the seed. Nothing compounds at that "
                "pace for fifteen years, and return on capital is the real ceiling. If the "
                "surge is genuinely still ahead, use the hypergrowth years in Model settings "
                "instead of raising this.")

    tags = tag_report(facts, series, tag_sources)
    _kept_oe = sorted(y.OE for y in years[-5:] if not y.excluded)
    _med = _kept_oe[len(_kept_oe) // 2] if _kept_oe else 0.0
    tags = tags + [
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
    ] + ([{
        "Line": "— Shares: XBRL route", "Years read": len(_xr["SHO"]),
        "Latest year": _latest_fy(_xr["SHO"]),
        "XBRL tag": "per-filing instance route (registered)",
        "Status": "used — per-class counts summed where nothing undimensioned "
                  "exists; the route note above names the filings",
    }] if _xr and _xr["SHO"] else []) + [
        {"Line": f"— {name}", "Years read": _bal_n.get(ks[0], 0),
         "Latest year": _bal_fy.get(ks[0], "—"),
         "XBRL tag": " + ".join(_bal.get(ks[0], [])) or "—",
         "Status": "read" if _bal.get(ks[0]) else "none of the tags this reader knows are in "
                                                 "the filing"}
        for name, ks in BALANCE_ROWS]
    # ── Added for this page: the operating lines by fiscal year, in $M, for
    # the same window as `years`. Absent means the tag did not answer for that
    # year; the page refuses the cell rather than reading zero. OI, GP and
    # CFO keep their sign; cost of revenue and capex are outflows and read
    # positive. `shares_by_fy` is the split-restated year-end count the page
    # shows dilution from — the same series every dS above was built on.
    _signed = lambda k, fy: (series[k][fy][2] / 1e6) if fy in series.get(k, {}) else None
    _outflow = lambda k, fy: (abs(series[k][fy][2]) / 1e6) if fy in series.get(k, {}) else None
    _trend = {fy: {"rev": _signed("REV", fy), "oi": _signed("OI", fy),
                   "gp": _signed("GP", fy), "cogs": _outflow("COGS", fy),
                   "cfo": _signed("CFO", fy), "capex": _outflow("CAPEX", fy)}
              for fy in fys}
    _shares_by_fy = {fy: shares_out[fy] / 1e6 for fy in fys if fy in shares_out}
    return years, notes, {"up_c_basis": _upcb, "tags": tags, "net_cash": net_cash, "cash": cash_total, "debt": debt_total,
                          "trend": _trend, "shares_by_fy": _shares_by_fy,
                          "median_OE": _med, "revenue": latest_rev, "cagr3": cagr3,
                          "leases": lease_total,
                          # The form that resolved against the SEC list. Yahoo uses the
                          # same hyphenated spelling, so pricing BRK.B as typed returned
                          # nothing and the page fell back to its $100.00 default beside
                          # a real market cap.
                          "ticker": ticker,
                          "shares": diluted, "growth": growth, "sic": sic,
                          "sic_desc": sic_desc, "financial": is_financial(sic),
                          # READER session (14 Dec 2026), R7: the fiscal years
                          # in which the buyback line carried a fact, a filed
                          # zero included. An added key only: Year.T and every
                          # total are as they were.
                          "buyback_fys": fact_years(series.get("T"))}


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


# ══════════════════════════════════════════════════════════════════════
#  THE DERIVED-EBIT PORT (19 Sep 2026) — the MF-LEGS block, taken whole
# ══════════════════════════════════════════════════════════════════════
#
# Decision of record (Chen, 19 Sep 2026, the port session): the block
# between the two markers below is the Magic Formula session's shared
# derived-EBIT machinery, spliced BYTE-VERBATIM from page 11 — this page
# is its second page carrier (third counting the Baselines app), and the
# marker-bounded region must stay hash-identical across all of them. A
# fix lands in every carrier or in none. Nothing between the markers may
# be edited here; this comment sits OUTSIDE them on purpose.
#
# What this page uses from it: the D1 + D4 ladder (one derivation per
# filer, the tag deciding), the reconciling arithmetic formatter, the
# per-tag interest note and the lag ceiling. The rest of the block
# (waterfall, EV, capital, legs) rides whole because the block is one
# auditable unit — unused here, proven here by the same re-proof checks
# page 11 runs, so the hash can never be "identical except".
#
# What must NEVER arrive from page 11: the raw-legs fallback that lives
# BELOW the block there, behind its own banner, page-11-local by
# decision of record (Chen, 18 Sep 2026). A self-test in this file scans
# this file's own source and fails loudly if it ever appears.

# >>> MF-LEGS BLOCK START
# Decision of record (Chen, 18 Sep 2026): this block builds as ONE
# contiguous, hash-auditable unit with its own tests, and the Magic
# Formula page — and any later port — takes it WHOLE, byte-identical,
# proved by hash at each build. Nothing in it touches Streamlit or the
# network: series in, records out. The design settled in session:
# ladder trimmed to D1 + D4 on the screener-30 census's evidence (the
# deferred rungs D2/D2b/D3 live in the handover with their designs
# intact; the first filer that refuses on a missing shape is the
# evidence case that builds its rung); lag ceiling 3; PPE two-tag with
# the swap named; managed-care carve-out at exactly SIC 6324 with a
# zero-excess cash default.

MF_TAGS = {
    # EBIT, rung D1 — the filed operating-income subtotal (page 4's
    # proven line; page 10 copies it too).
    "OI": (["OperatingIncomeLoss"], ["ProfitLossFromOperatingActivities"]),
    # EBIT, rung D4 — the all-in filed expense total. Known hazard,
    # carried by note not refusal: some filers run this straight to
    # pretax with interest inside (ADP's shape); the interest note
    # quantifies where a filed interest line exists.
    "CAE": (["CostsAndExpenses"], []),
    # Note-only: quantifies the D4 interest content where it reads.
    "INTEXP": (["InterestExpense", "InterestExpenseNonoperating",
                "InterestIncomeExpenseNet"], []),
    # The three instant lines Greenblatt's capital base needs. PPE is a
    # TWO-TAG ladder on the census's clearest catch: OMC's narrow tag
    # stale at 2020 and PBI's at 2021 while both tag the combined
    # PP&E-plus-finance-lease element current — read with the balance
    # groups' prefer_recent + skip-note machinery so any swap is named,
    # with the definitional caveat (the combined line includes
    # finance-lease ROU assets — slightly wider than the book's net
    # fixed assets, and the filer's own presented line).
    "CA": ["AssetsCurrent"],
    "CL": ["LiabilitiesCurrent"],
    "PPE": ["PropertyPlantAndEquipmentNet",
            "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAsset"
            "AfterAccumulatedDepreciationAndAmortization"],
}

# Years EBIT's last readable year may trail the filed latest. Within it,
# the legs print with the lag named; beyond it, the leg refuses — a note
# must not be licensed to carry arbitrary staleness (Chen's guard,
# 18 Sep 2026, the page-4 staleness family's reasoning).
MF_LAG_CEILING = 3

# The working-cash convention, shared verbatim with the 100-Bagger
# Checker's ROIC waterfall: no published figure exists for the split,
# so it is a stated convention — a percentage of revenue, adjustable.
MF_OP_CASH_PCT_DEFAULT = 0.02

# The method's-boundary carve-out, exactly. Greenblatt's screen
# classifies managed care as health care and publishes CI; the kit's
# gate reads SIC 6324 as an insurer. On this page the exclusion is the
# method's, so 6324 passes with a banner — and with a zero-excess cash
# default (floor = the whole cash pool), because the pool likely backs
# policy liabilities; the box carries the user's judgement of the true
# excess. Extended only on evidence.
MF_MANAGED_CARE_SIC = ("6324",)


def mf_ebit_ladder(oi: dict[int, float], rev: dict[int, float],
                   cae: dict[int, float]) -> tuple[str, int, dict[int, tuple[float, str]]]:
    """(rung, headline fy, {fy: (EBIT $M, arithmetic string)}).

    One derivation per filer, the tag deciding, never the statement's
    wording (HRB: the words say "total operating expenses", the tag is
    CostsAndExpenses, the rung is D4). D1 when the filed subtotal
    reaches within MF_LAG_CEILING of the filed latest; else D4 where
    revenue and the all-in total overlap; else a refusal — "stale"
    when a subtotal exists but died beyond the ceiling with nothing to
    derive from, "none" when no line exists at all. D4 cells carry the
    subtraction printed as arithmetic; a refusal returns an empty map.
    """
    latest_filed = max(set(rev) | set(oi) | set(cae), default=0)
    if oi and latest_filed - max(oi) <= MF_LAG_CEILING:
        return "D1", max(oi), {fy: (v, "") for fy, v in oi.items()}
    d4_years = sorted(set(rev) & set(cae))
    if d4_years and latest_filed - d4_years[-1] <= MF_LAG_CEILING:
        cells = {fy: (rev[fy] - cae[fy], mf_arith(rev[fy], cae[fy]))
                 for fy in d4_years}
        return "D4", d4_years[-1], cells
    return ("stale" if (oi or d4_years) else "none"), 0, {}


def mf_arith(a: float, b: float) -> str:
    """a − b printed at the coarsest precision where the DISPLAYED terms
    reproduce the DISPLAYED result exactly. Arithmetic whose whole point
    is that the reader can check it by hand must check by hand: rounding
    each term independently printed "3,945 − 3,038 = 908" on HRB's first
    capture, which is 907 — caught 18 Sep 2026, and this formatter is
    the fix, not a wording patch."""
    for nd in range(0, 7):
        fa, fb, fd = f"{a:,.{nd}f}", f"{b:,.{nd}f}", f"{a - b:,.{nd}f}"
        redo = float(fa.replace(",", "")) - float(fb.replace(",", ""))
        if f"{redo:,.{nd}f}" == fd:
            return f"{fa} − {fb} = {fd}"
    return f"{a:,.6f} − {b:,.6f} = {a - b:,.6f}"


def mf_balance_at(series: dict[int, float], fy_star: int) -> tuple[float, str]:
    """(value, note) for a balance line at the headline year: the latest
    value at or before it. Fresh is silent; within MF_LAG_CEILING it is
    carried with the gap named; beyond the ceiling the line is treated
    as no longer filed and EXCLUDED AT ZERO with the note saying so —
    the same ceiling EBIT's lag gets, because a note is not licensed to
    carry arbitrary staleness (the SIRI FY2011 short-term-debt catch,
    18 Sep 2026); absent entirely, zero with the note."""
    eligible = [fy for fy in series if fy <= fy_star]
    if not eligible:
        return 0.0, "no year at or before"
    got = max(eligible)
    gap = fy_star - got
    if gap == 0:
        return series[got], ""
    if gap <= MF_LAG_CEILING:
        return series[got], f"at FY{got}, {gap} behind"
    return 0.0, (f"last filed FY{got}, {gap} behind — beyond the ceiling, "
                 "treated as no longer filed, excluded at zero")


def mf_interest_note(fy: int, val: float | None, tag: str, latest: int) -> str:
    """The D4 interest note. Reads are PER TAG, never merged across the
    family (recency across sign conventions printed "interest expense of
    −101M" on PBI's first capture): the note names the tag it read and
    prints the figure as the filing signs it; the net element carries
    its own clause; no current line, and the note says the content
    cannot be quantified from a filed line."""
    if val is None:
        last = f"FY{latest}" if latest else "never"
        return ("interest note: no filed interest line reads at FY"
                f"{fy} (last {last}) — the interest content cannot be "
                "quantified from a filed line; the reconciliation line "
                "carries the honesty")
    net = (" — a net figure, interest income offsets it"
           if tag == "InterestIncomeExpenseNet" else "")
    return (f"interest note: the filed total includes {tag} of "
            f"{val:,.1f}M at FY{fy}, as the filing signs it{net} — the "
            "derived figure sits between EBIT and pretax income by that "
            "amount")


def mf_capital_artifact(capital: float, ev) -> bool:
    """True when the capital base is real but under 1% of EV — the
    stated trigger — so the return-on-capital figure is the artifact of
    a nearly empty denominator and the page's caption says so plainly
    rather than printing 16,000% with a straight face."""
    return bool(ev) and ev > 0 and capital > 0 and capital < 0.01 * ev


def mf_rung_disagreement(derived: dict[str, float], tol: float = 0.5) -> str:
    """Named DERIVED candidates for one year that disagree beyond tol
    ($M) — the page prints all and refuses to pick. With the ladder at
    D1 + D4 there is at most one derived candidate, so this guard is
    dormant by construction; the function and its check pin the
    principle for the rungs the handover defers. The filed subtotal is
    never a candidate here: D1 outranks derivation by definition, and
    OI differing from Rev − CostsAndExpenses is normal, not a defect."""
    if len(derived) < 2:
        return ""
    vals = sorted(derived.items())
    if max(v for _, v in vals) - min(v for _, v in vals) <= tol:
        return ""
    return " vs ".join(f"{k} {v:,.0f}" for k, v in vals)


def mf_lag(latest_filed: int, ebit_fy: int) -> tuple[int, str]:
    """(years behind the filings, 'ok' | 'note' | 'refuse')."""
    lag = max(0, latest_filed - ebit_fy)
    return lag, ("ok" if lag == 0 else "note" if lag <= MF_LAG_CEILING else "refuse")


def mf_class_floor(sic: str, revenue: float, cash_total: float,
                   op_cash_pct: float) -> float:
    """The working-cash floor. Managed-care carve-outs default to the
    whole pool (excess cash zero — conservative on both legs); everyone
    else keeps the shared percentage-of-revenue convention."""
    if sic in MF_MANAGED_CARE_SIC:
        return max(0.0, cash_total)
    return max(0.0, revenue * op_cash_pct)


def mf_cash_split(cash_current: float, cash_total: float,
                  floor: float) -> tuple[float, float]:
    """(cash kept in working capital, excess cash netted in EV).

    One waterfall so no cash dollar counts twice or vanishes: cash up
    to the floor stays working — capped at the current cash actually
    there — and everything above the floor is excess. Long-term
    investments were never in current assets, so they can only ever be
    excess."""
    f = max(0.0, floor)
    kept = min(max(0.0, cash_current), f)
    excess = max(0.0, cash_total - f)
    return kept, excess


def mf_nwc(ca: float, cl: float, std: float, cash_current: float,
           kept: float) -> float:
    """Greenblatt's own appendix definition: excess cash out of current
    assets (only the working slice stays), interest-bearing short-term
    debt out of current liabilities (it is already counted in EV)."""
    return (ca - max(0.0, cash_current) + kept) - (cl - std)


def mf_capital(nwc: float, ppe: float) -> float:
    """max(NWC, 0) + net fixed assets — a negative-working-capital
    business gets zero, never a credit (the AZO shape)."""
    return max(0.0, nwc) + ppe


def mf_ev(mktcap: float, debt: float, excess: float) -> float:
    return mktcap + debt - excess


def mf_legs(ebit: float, ev: float, capital: float
            ) -> tuple[float | None, float | None, str, str]:
    """(yield, roc, yield refusal reason, roc refusal reason). A
    negative EBIT prints — cyclicality is shown, not hidden — but a
    non-positive denominator is not a number and each leg refuses
    alone: EV at or below zero means the market prices the business
    below its cash pool (a finding, stated); capital at zero means the
    floor and the fixed-asset line left nothing to divide by."""
    y_why = "" if ev > 0 else "EV is zero or negative — the market prices the " \
                              "business at or below its cash pool"
    r_why = "" if capital > 0 else "capital is zero — floored working capital " \
                                   "plus net fixed assets leaves no base"
    return (ebit / ev if ev > 0 else None,
            ebit / capital if capital > 0 else None, y_why, r_why)

# <<< MF-LEGS BLOCK END


# ── Page 11's ladder-input readers and reconciliation pieces, spliced
#    verbatim (each runs on this file's own machinery) ─────────────────

def _mf_flow(facts: dict, spec: tuple, recent: bool = False) -> dict[int, float]:
    us, ifrs = spec
    raw = _annual(facts, us, ifrs, None, False, recent, {})
    return {fy: raw[fy][2] / 1e6 for fy in raw}


def _mf_rev(facts: dict) -> dict[int, float]:
    raw = _annual(facts, *CONCEPTS["REV"], None, "REV" in FILL_KEYS,
                  "REV" in RECENCY_KEYS, {})
    return {fy: raw[fy][2] / 1e6 for fy in raw}


def _mf_intexp_into(rec: dict, facts: dict, fy_star: int):
    """Per-tag interest read — never merged across the family; the note
    names the tag it read (the PBI −101M catch)."""
    rec["intexp_at"], rec["intexp_tag"], rec["intexp_latest"] = None, "", 0
    for tag in MF_TAGS["INTEXP"][0]:
        ser = _mf_flow(facts, ([tag], []))
        if ser:
            rec["intexp_latest"] = max(rec["intexp_latest"], max(ser))
        if rec["intexp_at"] is None and fy_star in ser:
            rec["intexp_at"], rec["intexp_tag"] = ser[fy_star], tag


def money(x) -> str:
    return f"\\${x:,.2f}" if abs(x) < 100 else f"\\${x:,.0f}"


# Pretax income, page-local, for the D4 reconciliation line only — the
# same two sibling elements the EPV page reads. Not in MF_TAGS because
# MF_TAGS is the shared hash-audited block and this line feeds one
# sentence on this page alone.
MF_PRETAX_TAGS = (["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                   "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
                  [])


def mf_recon_sentence(ebit: float, pretax, fy: int) -> str:
    """The D4 reconciliation line: derived EBIT beside filed pretax, the
    residual named — the line that makes a nonsense derivation visible."""
    if pretax is None:
        return (f"Reconciliation: no filed pretax income reads at FY{fy}, so the "
                "derived figure cannot be bracketed against it — the tag panel shows "
                "what was looked for.")
    resid = ebit - pretax
    return (f"Reconciliation: derived EBIT {money(ebit)}M vs filed pretax income "
            f"{money(pretax)}M at FY{fy} — non-operating items net to "
            f"{money(resid)}M. A derivation that drifts far from pretax without a "
            "reason visible in the filing is the cell to distrust.")


# ── This page's own seam onto the block ──────────────────────────────
#
# The readers directly above (_mf_rev, _mf_flow, _mf_intexp_into and the
# pretax read inside inf_derived) are page 11's, spliced verbatim, and
# they run on THIS file's _annual — which is byte-identical to page 11's
# (md5-matched at port time). Identical block, identical reads, identical
# machinery: the derived figures on this page and on the Magic Formula
# page cannot disagree for the same ticker on the same day, and the port
# acceptance runs both pages in one sitting to prove it live.
#
# The seam itself is four small functions. The trend table, the margins,
# the incremental margins, the crossings, the below-the-line flag and the
# seed export all consume TrendYear.oi — so patching the trend dict's oi
# cells BEFORE build_trend() is the whole integration: one write, every
# downstream figure consistent, and the reader region above untouched.


def inf_derived(ticker: str) -> dict:
    """The derived-EBIT record for one name, mf_record's read shape.

    Runs for every ticker; on a D1 filer the record is inert (nothing is
    patched, nothing extra renders) and the page is behaviourally
    identical to its pre-port self — the guard is the rung. Uses the
    cached facts fetch, so this costs no second network call after
    load() has run.
    """
    cmap = _ticker_map()
    resolved = resolve_ticker(ticker, cmap)
    facts = _facts(cmap[resolved])
    rev = _mf_rev(facts)
    oi, cae = _mf_flow(facts, MF_TAGS["OI"]), _mf_flow(facts, MF_TAGS["CAE"])
    rung, fy_star, cells = mf_ebit_ladder(oi, rev, cae)
    drv = {"rung": rung, "fy": fy_star, "cells": cells,
           "oi_s": oi, "rev_s": rev, "cae_s": cae}
    _mf_intexp_into(drv, facts, fy_star)
    drv["pretax_s"] = {fy: v[2] / 1e6 for fy, v in
                       _annual(facts, *MF_PRETAX_TAGS, None, True, False, {}).items()}
    return drv


def inf_apply_derived(trend: dict, drv: dict) -> dict:
    """Patch the trend dict's oi cells from the D4 derivation — and ONLY
    then. D1 passes through untouched (the filed subtotal outranks
    derivation by definition); stale and none pass through untouched (a
    refusal patches nothing); years the derivation covers outside the
    window are ignored, because the window is the page's. One derivation
    per filer is the block's doctrine, so on D4 every window cell the
    derivation reaches is the derived one — a franken-series mixing
    filed and derived cells per year would be worse than either
    (Chen, 19 Sep 2026)."""
    if drv.get("rung") != "D4":
        return trend
    for fy in trend:
        if fy in drv["cells"]:
            trend[fy]["oi"] = drv["cells"][fy][0]
    return trend


def inf_oi_state(drv: dict) -> str:
    """The banner's OI-state line: WHY this filer is on the derived
    route, named — absent subtotal and stale-beyond-the-ceiling subtotal
    are different situations and the sentence says which."""
    oi_s = drv.get("oi_s") or {}
    if not oi_s:
        return "This filer presents no operating-income subtotal in its filings."
    return (f"The filed operating-income subtotal stopped at FY{max(oi_s)}, more than "
            f"{MF_LAG_CEILING} years behind the filings, and is treated as no longer "
            "filed.")


def inf_derived_banner(drv: dict) -> str:
    """The derived banner, built here so a self-test can hold it still
    (the DBD render lesson: a banner assembled inline in the UI is a
    banner nothing can test). Names the situation, the derivation, the
    interest content in its filer's variant, and where the derived
    figure sits relative to EBIT and pretax."""
    note = mf_interest_note(drv["fy"], drv["intexp_at"], drv["intexp_tag"],
                            drv["intexp_latest"])
    where = ("" if "between EBIT and pretax" in note else
             " Wherever interest sits inside the filed total, the derived figure "
             "sits between EBIT and pretax income.")
    return ("**EBIT (derived).** " + inf_oi_state(drv) + " Every operating-income "
            "figure on this page is derived as revenue minus the filed all-in "
            "expense total (CostsAndExpenses), with the subtraction printed year "
            "by year in the derivation expander under the table. The " + note +
            "." + where)


def inf_oi_caption(rung: str, missing: list[int], oi_last: int) -> str:
    """The operating-income sentence in the trend-table caption, by rung.

    D1 keeps the pre-port sentence to the byte, so a readable filer's
    page is unchanged. D4 names the derivation and any years it could
    not reach. stale and none name the REAL cause in page 11's own
    refusal wording — this page's sibling of page 10's queued 0-years
    wording ride, shipped here from day one because this page is gaining
    exactly the filers that expose the wrong-cause sentence."""
    fys = f"FY{', FY'.join(str(f) for f in missing)}" if missing else ""
    if rung == "D4":
        s = "Operating income is derived (see the banner above)"
        if missing:
            s += (f"; it could not be derived for {fys} — revenue or the expense "
                  "total did not read at those years")
        return s + ". "
    if not missing:
        return ""
    if rung == "none":
        return ("Operating income is refused for every year: neither an "
                "operating-income subtotal nor an all-in expense total is in the "
                "filing — the tag panel shows what was looked for. ")
    if rung == "stale":
        return (f"A filed operating-income subtotal exists but stopped at "
                f"FY{oi_last}, more than {MF_LAG_CEILING} years behind the "
                "filings, with no all-in expense total to derive from — "
                f"refused for {fys}. ")
    return f"Operating income could not be read for {fys}. "


def inf_derived_tag_rows(drv: dict) -> list[dict]:
    """Tag-panel rows for the derivation's own lines, appended whenever
    the ladder did anything other than land D1 — on the derived route
    the panel must show BOTH lines (the dead or absent subtotal and the
    live expense total), and on a refusal it must show why nothing could
    be derived. On D1 this returns nothing and the panel is unchanged."""
    if drv.get("rung") == "D1":
        return []
    cae, pretax = drv.get("cae_s") or {}, drv.get("pretax_s") or {}
    d4 = drv.get("rung") == "D4"
    itag, iat = drv.get("intexp_tag", ""), drv.get("intexp_at")
    return [
        {"Line": "— EBIT derivation: all-in expense total", "Years read": len(cae),
         "Latest year": _latest_fy(cae), "XBRL tag": "CostsAndExpenses",
         "Status": ("used — every derived cell is revenue minus this line" if d4
                    else "not in the filing" if not cae else
                    "read, but too far behind the filings to derive from")},
        {"Line": "— EBIT derivation: interest line", "Years read": 0 if iat is None else 1,
         "Latest year": (f"FY{drv.get('intexp_latest')}" if drv.get("intexp_latest") else "—"),
         "XBRL tag": itag or "—",
         "Status": ("quantifies the interest content inside the total" if iat is not None
                    else "no filed interest line reads at the headline year")},
        {"Line": "— EBIT derivation: pretax (reconciliation only)", "Years read": len(pretax),
         "Latest year": _latest_fy(pretax),
         "XBRL tag": MF_PRETAX_TAGS[0][0],
         "Status": ("brackets the derived figure — see the derivation expander" if d4
                    else "read — unused, no derivation ran")},
    ]


# ══════════════════════════════════════════════════════════════════════
#  INFLECTION — the trend evidence (this app's design, not Burry's)
# ══════════════════════════════════════════════════════════════════════
#
# Everything from here to the self-test is new. The reader above is tool
# 1's. The line between the two matters: nothing below changes a figure
# the other pages compute, and the year-by-year table this page prints is
# identical to tool 1's for the same ticker — the self-test pins it.
#
# What is projected, and why that choice is ours. Burry says Stage 0
# projects "the trajectory of the prior few years' margin as well as
# mature competitors' margin ... geometrically" and does not say which
# margin. This page uses GAAP OPERATING margin: it is one tag in every
# 10-K, it sits above interest, tax and one-offs (Uber's FY2024 tax
# benefit cannot pollute it), and it is what anyone means by "a mature
# competitor earns 30%". Net margin is shown beside it and drives nothing.

def d(x, dp=2):
    """Escaped dollar amount, safe inside markdown."""
    return f"\\${x:,.{dp}f}"


TREND_STEPS = 3            # the trend rule reads the last four years, three steps
STAGE0_DEFAULT_YEARS = 5   # a convention in a judgement box, not evidence
STAGE0_GROWTH_CAP = 0.50   # revenue growth through Stage 0 is capped here for the seed
STAGE1_GROWTH_CAP = 0.25   # tool 1's own cap for the seed after Stage 0
TAX_DEFAULT = 0.21         # US statutory; Burry normalises per company (MSFT 19%, ADBE 18%)
INCR_MIN_REV_CHANGE = 0.05 # revenue must move 5% for an incremental-margin cell to mean anything
BELOW_LINE_MIN = 1.05      # net income above operating income by this much -> something is below the line


@dataclass
class TrendYear:
    """One fiscal year of the operating lines, $M. None means the tag did
    not answer for that year — the cell is refused, never read as zero."""
    fy: int
    rev: float | None
    oi: float | None
    gp: float | None
    gp_source: str          # "GrossProfit", "revenue − cost of revenue", or ""
    cfo: float | None
    capex: float | None
    N: float                # net income, from the Year row
    omega: float            # true SBC cost, from the Year row
    shares: float | None    # year-end count, M, split-restated
    excluded: str           # carried from the Year row; trend columns ignore it

    @property
    def opm(self) -> float | None:
        return self.oi / self.rev if self.rev and self.oi is not None else None

    @property
    def gm(self) -> float | None:
        return self.gp / self.rev if self.rev and self.gp is not None else None

    @property
    def nm(self) -> float | None:
        return self.N / self.rev if self.rev else None

    @property
    def costs(self) -> float | None:
        """Total costs = revenue − operating income. An identity, so exact."""
        return self.rev - self.oi if self.rev is not None and self.oi is not None else None

    @property
    def fcf(self) -> float | None:
        if self.cfo is None:
            return None
        return self.cfo - (self.capex or 0.0)

    @property
    def omega_pct(self) -> float | None:
        return self.omega / self.rev if self.rev else None


def gross_profit(rev: float | None, gp: float | None, cogs: float | None) -> tuple[float | None, str]:
    """Tagged gross profit first; revenue less cost of revenue second; refused third."""
    if gp is not None:
        return gp, "GrossProfit"
    if rev is not None and cogs is not None:
        return rev - cogs, "revenue − cost of revenue"
    return None, ""


def build_trend(years: list[Year], trend: dict, shares_by_fy: dict) -> list[TrendYear]:
    rows = []
    for y in years:
        t = trend.get(y.fy, {})
        gp, src = gross_profit(t.get("rev"), t.get("gp"), t.get("cogs"))
        rows.append(TrendYear(fy=y.fy, rev=t.get("rev"), oi=t.get("oi"), gp=gp, gp_source=src,
                              cfo=t.get("cfo"), capex=t.get("capex"), N=y.N, omega=y.omega,
                              shares=shares_by_fy.get(y.fy), excluded=y.excluded))
    return rows


def growth_pct(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or prev <= 0:
        return None
    return cur / prev - 1.0


def incremental_margin(prev: TrendYear, cur: TrendYear) -> float | None:
    """How much of each new revenue dollar reached operating income.

    Refused when revenue fell, or moved less than INCR_MIN_REV_CHANGE — a
    full-year swing in costs divided by a 1% change in revenue is a number
    that describes the denominator, not the company. Same reasoning as
    tool 1's dE_cell.
    """
    if None in (prev.rev, cur.rev, prev.oi, cur.oi) or prev.rev <= 0:
        return None
    d_rev = cur.rev - prev.rev
    if d_rev <= 0 or d_rev < INCR_MIN_REV_CHANGE * prev.rev:
        return None
    return (cur.oi - prev.oi) / d_rev


def window_incremental(rows: list[TrendYear]) -> float | None:
    """Incremental margin from the first year with both lines to the last."""
    have = [r for r in rows if r.rev is not None and r.oi is not None]
    if len(have) < 2:
        return None
    a, b = have[0], have[-1]
    d_rev = b.rev - a.rev
    if d_rev <= 0:
        return None
    return (b.oi - a.oi) / d_rev


def post_crossing_incremental(rows: list[TrendYear], cross_fy: int | None) -> float | None:
    """Incremental margin on the revenue added AFTER the crossing — first
    profitable year to the latest, at least two years. TG Therapeutics,
    1 Sep 2026: the window incremental read 76.8% because the window opened
    at 7M of revenue and most of the 468M swing was the loss disappearing;
    on the 382M added after the crossing the company kept 26.7%."""
    if cross_fy is None:
        return None
    have = [r for r in rows if r.fy >= cross_fy and r.rev is not None and r.oi is not None]
    if len(have) < 2:
        return None
    a, b = have[0], have[-1]
    d_rev = b.rev - a.rev
    if d_rev <= 0 or d_rev < INCR_MIN_REV_CHANGE * a.rev:
        return None
    return (b.oi - a.oi) / d_rev


def margin_pace(margins: list[float]) -> float | None:
    """Average step in operating margin over the last TREND_STEPS steps, as a fraction."""
    if len(margins) < TREND_STEPS + 1:
        return None
    m = margins[-(TREND_STEPS + 1):]
    return sum(m[i + 1] - m[i] for i in range(TREND_STEPS)) / TREND_STEPS


def runway_years(cash: float, cfo: float | None, capex: float | None) -> tuple[float | None, float]:
    """(years of cash at the latest burn, the burn). None where there is no burn."""
    if cfo is None:
        return None, 0.0
    fcf = cfo - (capex or 0.0)
    if fcf >= 0:
        return None, 0.0
    burn = -fcf
    # Cash at or below zero is a balance that was not read, not a balance
    # of nothing — Grab, 1 Sep 2026, "0M of cash lasts 0.0 years" for a
    # company holding billions under IFRS tag names this reader lacks.
    return (cash / burn if cash > 0 else None), burn


# ══════════════════════════════════════════════════════════════════════
#  SHAPES — where each sign pattern of operating income is sent
# ══════════════════════════════════════════════════════════════════════
#
# Classified on the SIGN of operating income across the window, oldest to
# newest. Never on ΔE, because ΔE across loss years is exactly what §1 of
# the brief says this page must not project.

SHAPE_ALL_POSITIVE = "all-positive"
SHAPE_PROFIT_THEN_LOSS = "profitable-then-loss"
SHAPE_DIP = "dip-and-recovery"
SHAPE_INFLECTION = "inflection"
SHAPE_ALL_NEGATIVE = "all-negative"
SHAPE_NOISY = "noisy"
SHAPE_TOO_FEW = "too-few"
SHAPE_STALE = "stale-crossing"

SENT_TO_TOOL_1 = (SHAPE_ALL_POSITIVE, SHAPE_PROFIT_THEN_LOSS, SHAPE_DIP, SHAPE_STALE)


def _span(a: int, b: int) -> str:
    return f"in FY{a}" if a == b else f"from FY{a} to FY{b}"


def _fy_range(fys: list[int]) -> str:
    """FY2025, or FY2023–FY2025. Remitly printed 'FY2025–FY2025'."""
    return f"FY{fys[0]}" if len(fys) == 1 else f"FY{fys[0]}–FY{fys[-1]}"


def op_shape(pts: list[tuple[int, float]]) -> tuple[str, str]:
    """(kind, sentence naming the years and signs) for [(fy, operating income)]."""
    pts = [(fy, oi) for fy, oi in pts if oi is not None]
    if len(pts) < 2:
        return SHAPE_TOO_FEW, "Fewer than two years of operating income could be read."
    pos = [oi > 0 for _, oi in pts]
    fys = [fy for fy, _ in pts]
    crossings = sum(1 for i in range(1, len(pos)) if pos[i] != pos[i - 1])
    first, last = pos[0], pos[-1]
    signs = ", ".join(f"FY{fy} {'+' if p else '−'}" for (fy, _), p in zip(pts, pos))
    if all(pos):
        return SHAPE_ALL_POSITIVE, (
            f"Operating income was positive in every year from FY{fys[0]} to FY{fys[-1]}. "
            "There is no loss to inflect from — this company does not need this page.")
    if first and not last:
        neg_from = next(fy for fy, p in zip(fys, pos) if not p)
        return SHAPE_PROFIT_THEN_LOSS, (
            f"Operating income was positive at FY{fys[0]} and negative at FY{fys[-1]} — losses "
            f"appeared on a profitable record from FY{neg_from}. That is deterioration or a "
            "write-down, not an inflection.")
    if first and last:
        loss_fys = [fy for fy, p in zip(fys, pos) if not p]
        return SHAPE_DIP, (
            f"Operating income was positive at both ends of the window with a loss in "
            f"FY{', FY'.join(str(f) for f in loss_fys)} — a loss year on a profitable record. "
            "The Tragic Algebra Analyzer's seed helper already handles this shape.")
    if not first and last:
        if crossings == 1:
            cross = next(fy for fy, p in zip(fys, pos) if p)
            # Crocs, 1 Sep 2026: a -6M operating loss on 1,036M of revenue in
            # FY2016, nine profitable years after it, and the page called it
            # "one crossing, at FY2017". The trend rule reads the last four
            # years; a crossing older than that is outside the evidence this
            # page reasons from, and a margin still rising from a profitable
            # base is tool 1's growth rate, with its own Stage 0 control.
            window = fys[-(TREND_STEPS + 1):]
            if len(fys) > TREND_STEPS and cross < window[0] + 1:
                return SHAPE_STALE, (
                    f"Operating income crossed to positive at FY{cross}, and every year of the "
                    f"trend window (FY{window[0]}–FY{window[-1]}) is profitable — the turn is older "
                    f"than the four years this page reasons from. A margin path from a profitable "
                    "base is the Tragic Algebra Analyzer's growth rate; its Model settings carry a Stage 0 "
                    "for a ramp "
                    "you judge is still ahead.")
            return SHAPE_INFLECTION, (
                f"Operating income was negative {_span(fys[0], cross - 1)} and positive "
                f"{_span(cross, fys[-1])} — one crossing, at FY{cross}.")
        return SHAPE_NOISY, (
            f"The sign of operating income changed {crossings} times across the window "
            f"({signs}). One crossing is an inflection; several is noise this page will not price.")
    if any(pos):
        return SHAPE_NOISY, (
            f"Operating income is negative at both ends of the window with profitable years in "
            f"between ({signs}) — {crossings} sign changes. Not a trend this page will price.")
    return SHAPE_ALL_NEGATIVE, (
        f"Operating income was negative in every year from FY{fys[0]} to FY{fys[-1]}.")


def crossing_year(pts: list[tuple[int, float]]) -> int | None:
    pts = [(fy, oi) for fy, oi in pts if oi is not None]
    for i in range(len(pts) - 1, -1, -1):
        if pts[i][1] <= 0:
            return pts[i + 1][0] if i + 1 < len(pts) else None
    return pts[0][0] if pts else None


# ══════════════════════════════════════════════════════════════════════
#  GATES — each returns the refusal sentence, or "" to pass
# ══════════════════════════════════════════════════════════════════════
#
# In order. The first that fires stops the pricing; the trend table above
# always prints. Every sentence names the years and the figures, because a
# refusal that does not say what it found is worse than no refusal.

def _pct(m: float) -> str:
    return f"{m:+.1%}" if m < 0 else f"{m:.1%}"


def margin_gate(margins: list[tuple[int, float]]) -> str:
    """The trend rule, on the last TREND_STEPS+1 years of operating margin.

    Three tests: the latest step must improve (a trend that has just broken
    is not one the filings support); it must not be the ONLY step that
    improved (one year is not a trend); and the margin at the end must be
    above the margin at the start, with at least two of the three steps
    improving (one dip is tolerated, flat or noisy is not).
    """
    pts = [(fy, m) for fy, m in margins if m is not None]
    if len(pts) < TREND_STEPS + 1:
        return (f"Only {len(pts)} year(s) of operating margin could be read; the trend rule "
                f"needs {TREND_STEPS + 1}.")
    w = pts[-(TREND_STEPS + 1):]
    steps = [(w[i + 1][0], w[i + 1][1] - w[i][1]) for i in range(TREND_STEPS)]
    improving = [s > 0 for _, s in steps]
    path = " → ".join(f"FY{fy} {_pct(m)}" for fy, m in w)
    if not improving[-1]:
        return (f"The latest year reversed the trend: operating margin went from "
                f"{_pct(w[-2][1])} in FY{w[-2][0]} to {_pct(w[-1][1])} in FY{w[-1][0]}. "
                f"Path: {path}.")
    if sum(improving) == 1:
        return (f"One year is not a trend: operating margin improved only in the latest step, "
                f"FY{w[-2][0]} {_pct(w[-2][1])} → FY{w[-1][0]} {_pct(w[-1][1])}, after two steps "
                f"that did not. Path: {path}.")
    if w[-1][1] <= w[0][1]:
        return (f"Flat or noisy: operating margin is {_pct(w[-1][1])} in FY{w[-1][0]} against "
                f"{_pct(w[0][1])} in FY{w[0][0]}, {sum(improving)} of {TREND_STEPS} steps "
                f"improving. Path: {path}.")
    return ""


def coverage_gate(rows: list[TrendYear]) -> str:
    """Operating income read but revenue not (or the reverse) — say which
    line is the gap, before the trend rule counts margins. Sophia Genetics,
    1 Sep 2026: six years of operating income, no revenue under an IFRS name
    this reader lacks, and the page said 'only 0 years of operating margin'."""
    oi_n = sum(1 for r in rows if r.oi is not None)
    rev_n = sum(1 for r in rows if r.rev is not None and r.rev != 0)
    both = sum(1 for r in rows if r.opm is not None)
    if both >= TREND_STEPS + 1 or oi_n == both or oi_n < TREND_STEPS + 1:
        return ""
    return (f"Operating income was read for {oi_n} years but revenue for {rev_n}, so a margin "
            f"exists for only {both}; the trend rule needs {TREND_STEPS + 1}. The revenue line is "
            "the gap — the tag panel names what answered.")


def margin_trend_sentence(margins: list[tuple[int, float]]) -> str:
    """What a PASSING trend looks like, in words, for the page."""
    pts = [(fy, m) for fy, m in margins if m is not None][-(TREND_STEPS + 1):]
    steps = sum(1 for i in range(len(pts) - 1) if pts[i + 1][1] > pts[i][1])
    path = " → ".join(f"FY{fy} {_pct(m)}" for fy, m in pts)
    return (f"Operating margin improved in {steps} of {len(pts) - 1} steps, {_pct(pts[0][1])} to "
            f"{_pct(pts[-1][1])}: {path}.")


def revenue_gate(revs: list[tuple[int, float]]) -> str:
    """This page prices growth-driven leverage. Without revenue growth the
    leverage has no engine, and a margin recovery on flat revenue is a cost
    story — tool 1's median seed, not a Stage 0."""
    pts = [(fy, r) for fy, r in revs if r is not None]
    if len(pts) < TREND_STEPS + 1:
        return f"Only {len(pts)} year(s) of revenue could be read; the trend rule needs {TREND_STEPS + 1}."
    w = pts[-(TREND_STEPS + 1):]
    if w[0][1] <= 0 or w[-2][1] <= 0:
        return f"Revenue reads zero or negative in FY{w[0][0]} or FY{w[-2][0]} — no base to grow from."
    cagr = (w[-1][1] / w[0][1]) ** (1 / TREND_STEPS) - 1
    latest = w[-1][1] / w[-2][1] - 1
    if cagr <= 0 or latest <= 0:
        return (f"Revenue is not compounding: {w[0][1]:,.0f}M in FY{w[0][0]} to {w[-1][1]:,.0f}M "
                f"in FY{w[-1][0]} ({cagr:.1%} a year), {latest:+.1%} in the latest year. A margin "
                "that improves on flat revenue is a cost story, and this page prices growth-driven "
                "leverage.")
    return ""


def start_gate(fy: int, opm: float | None) -> str:
    """A geometric path cannot begin at or below zero. No extrapolation to
    break-even is printed: for Rivian the trailing pace is dominated by one
    early step and would print a number that reads as a forecast."""
    if opm is None:
        return f"Operating margin for FY{fy} could not be read."
    if opm <= 0:
        return (f"No positive start: operating margin was {_pct(opm)} in FY{fy}. A margin path "
                "projected geometrically to a terminal margin has to begin above zero, and this "
                "one does not. Nothing to price.")
    return ""


@dataclass
class OpPooled:
    """ΔE on the base this page projects. Burry's OE = N + G − Ω with N
    replaced by normalised after-tax operating income, pooled over the
    profitable years since the crossing. TG Therapeutics, 1 Sep 2026: on
    net income the FY2023–25 pool read 56.7% and priced a Fat Pitch, and
    FY2025 net income was 3.6x operating income on a tax benefit; take the
    benefit out and the pool is negative. A ratio measured on one base and
    applied to another is a number the page cannot stand behind."""
    fys: list[int]
    sum_base: float     # Σ operating income × (1 − tax)
    sum_G: float
    sum_omega: float
    # Years in the pool whose share change could not be measured — no
    # year-end count for the year or the one before. Carvana, 1 Sep 2026:
    # no count in any of ten years, so V read zero everywhere, Ω came out
    # at −1,751M (equity-raise proceeds read as option proceeds, minus
    # withholding) and "ΔE" printed 185.4%. A ratio whose inputs are
    # missing is not a measurement, and it must not seed the box.
    missing_shares: list[int] = field(default_factory=list)

    @property
    def measurable(self) -> bool:
        return not self.missing_shares

    @property
    def years(self) -> int:
        return len(self.fys)

    @property
    def sum_OE(self) -> float:
        return self.sum_base + self.sum_G - self.sum_omega

    @property
    def dE(self) -> float:
        return self.sum_OE / self.sum_base


def operating_pool(years: list[Year], rows: list[TrendYear], since_fy: int | None,
                   tax: float, shares_by_fy: dict | None = None) -> OpPooled | None:
    by_fy = {r.fy: r for r in rows}
    kept = [(y, by_fy[y.fy]) for y in years
            if y.fy in by_fy and by_fy[y.fy].oi is not None and by_fy[y.fy].oi > 0
            and not y.excluded and (since_fy is None or y.fy >= since_fy)]
    if not kept:
        return None
    sbf = shares_by_fy or {}
    missing = ([y.fy for y, _ in kept if y.fy not in sbf or y.fy - 1 not in sbf]
               if shares_by_fy is not None else [])
    return OpPooled(fys=[y.fy for y, _ in kept],
                    sum_base=sum(r.oi * (1.0 - tax) for _, r in kept),
                    sum_G=sum(y.G for y, _ in kept),
                    sum_omega=sum(y.omega for y, _ in kept),
                    missing_shares=missing)


def financial_sentence(sic_desc: str | None, sic) -> str:
    """Tool 1's SIC 6000–6799 rule, worded for everyone it catches — Compass
    (6531, a brokerage) and Affirm (6141, a lender) were told their revenue
    was 'not an insurer's revenue'."""
    return (f"{sic_desc or 'Financial company'} (SIC {sic}). The Tragic Algebra Analyzer treats SIC 6000–6799 — "
            "banks, insurers, lenders, brokers, REITs — as financial: their investments back "
            "customer liabilities rather than belonging to shareholders, and for many of them "
            "the revenue concept this page's trend table is built on is not their revenue. The "
            "Financials Checker prices banks, insurers and REITs; exchanges and the rest are "
            "priced by no page in this kit yet. This page does not price them at all, and the "
            "table is not shown.")


def shares_gate(shares: float) -> str:
    """Nothing per share exists without a count, and the true SBC cost —
    which needs the year-end count to price the shares delivered — cannot
    be measured either. Carvana reads no count from any tag this reader
    knows (a dual-class filer tagging each class with a dimension)."""
    if shares > 0:
        return ""
    return ("No share count was read from any tag this reader knows — the notes above say which "
            "years. Nothing per share can be computed, and the true SBC cost, which prices the "
            "shares delivered at the year's average, cannot be measured without the year-end "
            "count. Type the diluted count to continue; ΔE will still need setting by hand.")


def profitable_pool(years: list[Year], since_fy: int | None = None) -> tuple[Pooled | None, list[int]]:
    """ΔE pooled over the profitable years SINCE THE CROSSING only — net
    income above zero, from the year operating income turned positive, not
    excluded as a capital event. Loss years are never in this pool; the
    brief's rule is that ΔE is not projected from them.

    `since_fy` matters. Uber's FY2018 net income was positive on divestiture
    gains, five years before operating income crossed, and a pool that takes
    any year with N > 0 measured ΔE over FY2018–FY2025 and called it the
    post-inflection figure. A gain year before the turn is not evidence
    about what shareholders keep after it."""
    kept = [y for y in years if y.N > 0 and not y.excluded
            and (since_fy is None or y.fy >= since_fy)]
    if not kept:
        return None, []
    try:
        return pool(kept), [y.fy for y in kept]
    except ValueError:
        return None, [y.fy for y in kept]


def dE_gate(box_dE: float, measured, fys: list[int]) -> tuple[str, float]:
    """(refusal, applied ΔE). The box is seeded from the measured figure, so
    by default this refuses whenever owners' earnings have not inflected; a
    reader who types a positive ΔE takes Burry's judgement route and the
    assumptions block says so."""
    if box_dE <= 0:
        if measured is not None and getattr(measured, "missing_shares", []):
            _m = measured.missing_shares
            return (f"ΔE cannot be measured: no year-end share count for FY{', FY'.join(str(f) for f in _m)}"
                    + (" (or the year before)" if len(_m) == 1 else " (or the years before)")
                    + ", so the shares delivered in those years priced at zero and the true SBC cost of "
                    f"{measured.sum_omega:,.0f}M is not a measurement. The tag panel names what was read. "
                    "Set ΔE yourself to price this; the assumptions block will record it as set by hand."), 0.0
        if measured is None:
            return ("No profitable year to measure ΔE on, and the box is at or below zero. "
                    "Set ΔE yourself to price this; the assumptions block will record it as "
                    "set by hand."), 0.0
        if measured.dE > 0:
            # The box, not the filings, is what is at zero — say that, not
            # "have not inflected" about a pool that did.
            return (f"ΔE is set at {box_dE:.1%}; nothing above zero reaches shareholders on that "
                    f"input, so there is nothing to price. The measured figure over "
                    f"{_fy_range(fys)} is {measured.dE:.1%}."), 0.0
        _base = getattr(measured, "sum_base", None)
        _base_txt = (f"after-tax operating income totalled {_base:,.0f}M" if _base is not None
                     else f"net income totalled {measured.sum_N:,.0f}M")
        return (f"Owners' earnings have not inflected. Over {_fy_range(fys)} (the "
                f"profitable year{'s' if len(fys) > 1 else ''} since the crossing) {_base_txt} and the GAAP "
                f"stock-comp charge {measured.sum_G:,.0f}M, but the true SBC cost was "
                f"{measured.sum_omega:,.0f}M, so owners' earnings were {measured.sum_OE:,.0f}M "
                f"and ΔE {measured.dE:.1%}. GAAP inflected; what reaches shareholders did not. "
                "The page will not price that. Type a positive ΔE to take the judgement route "
                "Burry takes for DocuSign and ServiceNow — the assumptions block will record "
                "it as set by hand."), 0.0
    if box_dE > DE_UNUSABLE_ABOVE:
        return (f"ΔE of {box_dE:.1%} is above {DE_UNUSABLE_ABOVE:.0%}, the Tragic Algebra Analyzer's line past which "
                "share issuance is not being captured. A company cannot keep more than every "
                "reported dollar. Not projectable."), 0.0
    return "", seed_dE(box_dE)


def gross_margin_gate(terminal: float, gm: float | None) -> str:
    """An identity, so a refusal not a warning: operating margin cannot
    exceed gross margin."""
    if gm is not None and terminal > gm:
        return (f"Terminal operating margin of {terminal:.1%} is above the latest gross margin of "
                f"{gm:.1%}. Operating margin cannot exceed gross margin; no path reaches it.")
    return ""


def runway_gate(years_needed: int, runway: float | None, burn: float, cash: float) -> str:
    if burn > 0 and cash <= 0:
        return (f"Runway cannot be measured: a burn of {burn:,.0f}M (cash from operations less "
                "capex) is filed but no cash balance was read — the tag panel shows which lines "
                "answered. A path that needs funding cannot be priced without knowing the funding. "
                "Type the cash balance to continue.")
    if runway is None or years_needed <= 0:
        return ""
    if runway < years_needed:
        return (f"Runway shorter than the path: reaching the terminal margin needs {years_needed} "
                f"years, and {cash:,.0f}M of cash and investments lasts {runway:.1f} years at the "
                f"latest burn of {burn:,.0f}M (cash from operations less capex). The dilution "
                "that closes that gap is not in this projection. Shorten the path or it stands.")
    return ""


def pace_path_text(m_latest: float, pace: float | None, years: int, gm: float | None) -> str:
    """What the trailing pace would reach in `years` — but never a margin the
    identity forbids. TG Therapeutics printed "reaches 13118.4% in 5y": a
    pace dominated by the FY2022 step, extended past every ceiling there is.
    Above gross margin (or 100% where gross margin is unreadable) the text
    says so instead of printing the arithmetic."""
    if pace is None:
        return "—"
    path = m_latest + pace * years
    ceiling = gm if gm is not None else 1.0
    if path > ceiling:
        return (f"above {'gross margin' if gm is not None else '100%'} within {years}y")
    return f"{path:.1%} in {years}y"


def terminal_default(incr: float | None, m_latest: float, pace: float | None,
                     years: int, gm: float | None, post_incr: float | None = None) -> tuple[float, str]:
    """The lowest of three margins the filings show — the window incremental,
    the incremental on revenue added after the crossing, and the trailing
    pace extrapolated (latest margin plus pace × years) — then capped at
    gross margin. Each fails in a known way: the window figure counts the
    loss disappearing as margin on new revenue; the pace is dominated by one
    early step when losses were deep; the post-crossing figure is a single
    step when the turn is young. Taking the lowest is the conservative side,
    and all three are shown beside the box. Returns (value, what bound it)."""
    cands: list[tuple[float, str]] = []
    if incr is not None:
        cands.append((incr, "the window incremental margin"))
    if post_incr is not None:
        cands.append((post_incr, "the incremental margin since the crossing"))
    if pace is not None:
        cands.append((m_latest + pace * years, f"the trailing pace ({pace:+.1%} × {years}y)"))
    if not cands:
        return m_latest, "the latest margin — no trend to extend"
    v, src = min(cands)
    if gm is not None and v > gm:
        v, src = gm, "gross margin — the ceiling"
    if v < m_latest:
        v, src = m_latest, "the latest margin — neither candidate is above it"
    return v, src


# ══════════════════════════════════════════════════════════════════════
#  STAGE 0 — Burry's pricing step, on tool 1's engine
# ══════════════════════════════════════════════════════════════════════
#
# Margin goes geometrically from m0 to mT over n years; revenue grows at g.
# Then owners' earnings in year t are
#     R0 (1+g)^t · m0 (mT/m0)^(t/n) · (1−tax) · ΔE
# which is R0·m0·(1−tax)·ΔE times a constant factor to the t — a constant
# growth rate. So IVParams.stage0_growth carries the path exactly and
# intrinsic_value() runs untouched. The self-test builds the stream by hand
# and asserts the engine reproduces it.
#
# ΔE is held constant through Stage 0. As margins expand SBC usually falls
# as a share of profit, so ΔE rises; holding it is the conservative side.

def stage0_rate(g_rev: float, m0: float, mT: float, n: int) -> float:
    if m0 <= 0 or mT <= 0 or n < 1:
        raise ValueError("Stage 0 needs a positive starting margin, a positive terminal margin and n ≥ 1")
    return (1.0 + g_rev) * (mT / m0) ** (1.0 / n) - 1.0


def stage0_stream_explicit(rev0: float, m0: float, mT: float, n: int, g_rev: float,
                           tax: float, dE: float) -> list[float]:
    out = []
    for t in range(1, n + 1):
        rev_t = rev0 * (1.0 + g_rev) ** t
        m_t = m0 * (mT / m0) ** (t / n)
        out.append(rev_t * m_t * (1.0 - tax) * dE)
    return out


def oe_seed(rev0: float, m0: float, tax: float, dE: float) -> float:
    return rev0 * m0 * (1.0 - tax) * dE


def revenue_rates(rows: list[TrendYear]) -> tuple[float | None, float | None]:
    """(latest year-over-year growth, 3-year CAGR) from the trend rows — the
    same revenue series the reader used, recomputed here because load()
    returns tool 1's CAPPED growth and this page needs the filed rate.
    Palantir: the box seeded 25% (tool 1's cap) where the filed figures
    were 56.2% latest and 32.9% over three years."""
    revs = [r.rev for r in rows if r.rev is not None]
    latest = revs[-1] / revs[-2] - 1 if len(revs) >= 2 and revs[-2] > 0 and revs[-1] > 0 else None
    cagr3 = (revs[-1] / revs[-4]) ** (1 / 3) - 1 if len(revs) >= 4 and revs[-4] > 0 and revs[-1] > 0 else None
    return latest, cagr3


def stage0_growth_seed(latest: float | None, cagr3: float | None) -> tuple[float, float | None]:
    """(seed, the filed rate it came from): the lower of the latest year and
    the 3-year CAGR, capped at STAGE0_GROWTH_CAP, never below zero."""
    cands = [v for v in (latest, cagr3) if v is not None]
    if not cands:
        return 0.08, None
    raw = min(cands)
    return max(0.0, min(raw, STAGE0_GROWTH_CAP)), raw


# Tool 1's reader writes three notes about how TOOL 1 seeds growth — "the
# seed uses the recent rate", "capped at 25% for the seed ... use the
# hypergrowth years in Model settings instead". On this page every one of
# them misdescribes what happened: this page seeds from the lower of two
# rates, caps at 50%, and IS the Stage 0 those notes point to. A note that
# misdescribes what it found is worse than no note, so they are dropped
# here and the box carries the page's own sentence.
TOOL1_SEED_NOTE_PREFIXES = ("Revenue is ", "Latest revenue growth is ")


def page_notes(notes: list[str]) -> list[str]:
    return [n for n in notes if not n.startswith(TOOL1_SEED_NOTE_PREFIXES)]


def cell(v, fmt: str, blank: str = "—") -> str:
    """Text for one table cell. Streamlit's grid ignores the Styler's na_rep
    and prints the word None (or NaN) into a refused cell — tool 1 found
    this on its ΔE column, and Uber's gross-margin column, refused in every
    year, printed None nine times after coercing to NaN did nothing. So
    every cell is formatted here and the table is handed over as text."""
    if v is None:
        return blank
    try:
        if v != v:
            return blank
    except TypeError:
        pass
    return fmt.format(v)


def ladder_caption(lad: dict) -> str:
    """Escaped, or Streamlit reads the span between two dollar signs as
    LaTeX — the ladder printed half its figures in equation type."""
    return "Ladder: " + "  ·  ".join(f"IV{n} {d(v)}" for n, v in lad.items() if v == v)


def below_line_note(flagged: list[tuple[int, float, float]]) -> str | None:
    """One note for every flagged year, not one paragraph per year."""
    if not flagged:
        return None
    yrs = "; ".join(f"FY{fy} net income {n:,.0f}M against operating income {oi:,.0f}M ({n / oi:.1f}x)"
                    for fy, n, oi in flagged)
    return (f"Net income exceeds operating income in {len(flagged)} profitable year"
            f"{'s' if len(flagged) > 1 else ''} — {yrs}. Something below the operating line — "
            "interest on cash, a tax benefit, a gain — is in net income, and ΔE is measured on that "
            "figure — the Tragic Algebra Analyzer's ΔE is measured on it and flattered by it. "
            "Nothing here is: this "
            "page measures ΔE on after-tax operating income and projects operating margin.")


TERMINAL_TOL = 0.0005   # half of the box's one-decimal display unit


def above_incremental(terminal: float, incr: float | None) -> bool:
    """The box rounds to one decimal; the comparison must not be finer than
    that, or a terminal seeded FROM the incremental margin reads as above it."""
    return incr is not None and terminal > incr + TERMINAL_TOL


def stage1_seed(growth_latest: float | None, g0_seed: float) -> float:
    """Tool 1's rule (latest revenue growth capped at 25%), then never above
    the Stage 0 rate. A first synthetic run seeded 13% through Stage 0 and
    15% after it — growth accelerating once the ramp is over is the wrong
    shape, and no reader should have to notice that."""
    g = min(growth_latest if growth_latest is not None else 0.08, STAGE1_GROWTH_CAP)
    return min(g, g0_seed)


def below_line_years(rows: list[TrendYear]) -> list[tuple[int, float, float]]:
    """Profitable years where net income exceeds OPERATING income — something
    below the operating line (interest on cash, a tax benefit, a gain) is in
    it. Uber FY2024: $9.9B against $2.8B. Informational since 1 Sep: ΔE here
    is measured on after-tax operating income, so these items never enter it."""
    return [(r.fy, r.N, r.oi) for r in rows
            if r.oi is not None and r.oi > 0 and r.N > BELOW_LINE_MIN * r.oi]


def growth_sensitivity(base: IVParams, rev0: float, m0: float, tax: float, dE: float,
                       growths: list[float], years_list: list[int], terminal: float) -> list[list[float]]:
    """IV15 for each Stage 0 revenue growth (rows) by years (columns) at the
    entered terminal margin — the third lever, and the one a launch rate
    inflates. Rows run at or below the seed, since that is where the risk is."""
    grid = []
    for g in growths:
        row = []
        for n in years_list:
            p = IVParams(**{**base.__dict__, "OE": oe_seed(rev0, m0, tax, dE),
                            "stage0_years": n, "stage0_growth": stage0_rate(g, m0, terminal, n)})
            row.append(intrinsic_value(p, 15))
        grid.append(row)
    return grid


def sensitivity(base: IVParams, rev0: float, m0: float, tax: float, dE: float, g_rev: float,
                terminals: list[float], years_list: list[int], gm: float | None) -> list[list[float | None]]:
    """IV15 for each terminal margin (rows) by years (columns). Every cell is
    the same engine call with one input moved; a cell above gross margin is
    refused."""
    grid = []
    for mT in terminals:
        row = []
        for n in years_list:
            if mT <= 0 or n < 1 or (gm is not None and mT > gm):
                row.append(None)
                continue
            p = IVParams(**{**base.__dict__, "OE": oe_seed(rev0, m0, tax, dE),
                            "stage0_years": n, "stage0_growth": stage0_rate(g_rev, m0, mT, n)})
            row.append(intrinsic_value(p, 15))
        grid.append(row)
    return grid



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

def self_test() -> list[tuple[str, bool, str]]:
    out = []

    # 1. The ported engine still agrees with tool 1, to the dollar.
    goog = [(2016, 19478, 6900, 3693, 3304, 97, 47), (2017, 12662, 7900, 4846, 4166, 78, 55),
            (2018, 30736, 10000, 9075, 4993, -2, 61), (2019, 34343, 11700, 18396, 4765, -158, 70),
            (2020, 40269, 12991, 31149, 5720, -263, 73), (2021, 76033, 15376, 50274, 10162, -264, 125),
            (2022, 59972, 19362, 59296, 9300, -412, 117), (2023, 73795, 22460, 61504, 9837, -374, 115),
            (2024, 100118, 22785, 62222, 12190, -243, 164), (2025, 132170, 24953, 45709, 14167, -93, 206)]
    ys = [Year(fy=f, N=n, G=g, T=t, Cw=c, dS=d, price=p) for f, n, g, t, c, d, p in goog]
    out.append(("Ported engine: Alphabet FY2016 V = $8,252M", abs(ys[0].V - 8252) < 1, f"${ys[0].V:,.0f}M"))
    out.append(("Ported engine: Alphabet pooled ΔE = 88.7%", abs(pool(ys).dE - 0.887) < 0.002,
                f"{pool(ys).dE:.2%}"))
    crm = IVParams(OE=7300, shares=1073.3, tier="Chapel", growth=0.069, exit_multiple=21.8, blend=1.0)
    out.append(("Ported engine: Salesforce IV15, his inputs → $69.81",
                abs(intrinsic_value(crm, 15) - 69.81) < 1.0, f"${intrinsic_value(crm, 15):,.2f}"))

    # 2. The Stage 0 identity. A geometric margin path times a geometric
    #    revenue path is a constant growth rate — the engine must reproduce
    #    the hand-built stream to the cent, and land on the terminal margin.
    rev0, m0, mT, n, g, tax, dE = 4000.0, 0.06, 0.30, 5, 0.25, 0.21, 0.80
    explicit = stage0_stream_explicit(rev0, m0, mT, n, g, tax, dE)
    p = IVParams(OE=oe_seed(rev0, m0, tax, dE), shares=100, tier="Chapel", growth=0.15,
                 stage0_years=n, stage0_growth=stage0_rate(g, m0, mT, n))
    engine = _stream(p, n)
    out.append(("Stage 0 identity: engine stream equals the explicit margin path, 5 years",
                all(abs(a - b) < 1e-6 for a, b in zip(explicit, engine)),
                f"year 5: engine {engine[-1]:,.4f} vs explicit {explicit[-1]:,.4f}"))
    _end_margin = engine[-1] / (rev0 * (1 + g) ** n) / ((1 - tax) * dE)
    out.append(("...and year n sits exactly on the terminal margin",
                abs(_end_margin - mT) < 1e-9, f"{_end_margin:.4%} vs {mT:.0%}"))
    _n1 = _stream(IVParams(**{**p.__dict__, "stage0_years": 1,
                             "stage0_growth": stage0_rate(g, m0, mT, 1)}), 1)[0]
    out.append(("...and with n = 1 the whole expansion lands in year one",
                abs(_n1 - rev0 * (1 + g) * mT * (1 - tax) * dE) < 1e-6, f"{_n1:,.2f}"))
    out.append(("Stage 0 refuses a non-positive starting margin",
                _raises(lambda: stage0_rate(g, 0.0, mT, n)) and _raises(lambda: stage0_rate(g, -0.1, mT, n)),
                "ValueError both ways"))

    # 3. Shapes.
    inf = [(2019, -300.0), (2020, -200.0), (2021, -100.0), (2022, -20.0), (2023, 50.0), (2024, 120.0)]
    out.append(("Shape: negative then positive, one crossing → inflection at FY2023",
                op_shape(inf)[0] == SHAPE_INFLECTION and crossing_year(inf) == 2023, op_shape(inf)[1]))
    allp = [(2016 + i, 100.0 + i) for i in range(10)]
    out.append(("Shape: positive throughout → sent to tool 1",
                op_shape(allp)[0] == SHAPE_ALL_POSITIVE, op_shape(allp)[1][:60]))
    ptl = [(2020, 300.0), (2021, 350.0), (2022, 100.0), (2023, -900.0), (2024, -400.0)]
    out.append(("Shape: profitable then losses (TTWO) → sent to tool 1",
                op_shape(ptl)[0] == SHAPE_PROFIT_THEN_LOSS, op_shape(ptl)[1][:60]))
    dip = [(2021, 500.0), (2022, 600.0), (2023, 700.0), (2024, 800.0), (2025, -80.0)]
    out.append(("Shape: a loss at the END of a profitable record is profitable-then-loss, not a dip",
                op_shape(dip)[0] == SHAPE_PROFIT_THEN_LOSS, op_shape(dip)[1][:60]))
    dip2 = [(2021, 500.0), (2022, -600.0), (2023, 700.0), (2024, 800.0)]
    out.append(("Shape: positive at both ends with a loss between (CROX) → sent to tool 1",
                op_shape(dip2)[0] == SHAPE_DIP, op_shape(dip2)[1][:60]))
    alln = [(2021, -4000.0), (2022, -6900.0), (2023, -5700.0), (2024, -4700.0), (2025, -3500.0)]
    out.append(("Shape: negative throughout (RIVN) → all-negative",
                op_shape(alln)[0] == SHAPE_ALL_NEGATIVE, op_shape(alln)[1][:60]))
    noisy = [(2020, -100.0), (2021, 50.0), (2022, -80.0), (2023, 60.0), (2024, 90.0)]
    out.append(("Shape: three sign changes → noisy",
                op_shape(noisy)[0] == SHAPE_NOISY, op_shape(noisy)[1][:60]))
    noisy2 = [(2020, -100.0), (2021, 50.0), (2022, -80.0)]
    out.append(("Shape: negative at both ends with a profit between → noisy, not all-negative",
                op_shape(noisy2)[0] == SHAPE_NOISY, op_shape(noisy2)[1][:60]))
    crox = [(2016, -6.0), (2017, 17.0), (2018, 63.0), (2019, 129.0), (2020, 214.0), (2021, 683.0),
            (2022, 851.0), (2023, 1037.0), (2024, 1022.0), (2025, 150.0)]
    _ck, _cs = op_shape(crox)
    out.append(("Shape: Crocs — a crossing nine years old with a profitable trend window → sent to tool 1, naming the window",
                _ck == SHAPE_STALE and "FY2017" in _cs and "FY2022–FY2025" in _cs, _cs[:90]))
    _uber_next = [(2019, -8596.0), (2020, -4863.0), (2021, -3834.0), (2022, -1832.0), (2023, 1110.0),
                  (2024, 2799.0), (2025, 5565.0), (2026, 7000.0)]
    out.append(("Shape: a crossing that is the second year of the window is still an inflection; one year older is stale",
                op_shape(_uber_next[:-1])[0] == SHAPE_INFLECTION and op_shape(_uber_next)[0] == SHAPE_STALE,
                "UBER FY2025 window: inflection; FY2026 window: stale"))
    out.append(("Shape: a single-year loss run reads 'in FY2016', not 'from FY2016 to FY2016'",
                "negative in FY2016 and" in op_shape([(2016, -6.0), (2017, 17.0), (2018, 63.0)])[1],
                op_shape([(2016, -6.0), (2017, 17.0), (2018, 63.0)])[1]))
    out.append(("Shape: a year with no operating income is skipped, not read as zero",
                op_shape([(2020, -10.0), (2021, None), (2022, 5.0)])[0] == SHAPE_INFLECTION,
                "FY2021 absent → still one crossing"))

    # 4. The trend rule.
    ok_m = [(2022, -0.057), (2023, 0.030), (2024, 0.064), (2025, 0.090)]
    out.append(("Trend: three improving steps pass", margin_gate(ok_m) == "", margin_trend_sentence(ok_m)))
    one_dip = [(2022, -0.20), (2023, -0.10), (2024, -0.12), (2025, 0.02)]
    out.append(("Trend: one dip in the middle is tolerated", margin_gate(one_dip) == "", "2 of 3 improving, end above start"))
    rev_ = [(2022, -0.10), (2023, 0.02), (2024, 0.08), (2025, 0.05)]
    out.append(("Trend: the latest year reversed → refused, naming both years",
                margin_gate(rev_).startswith("The latest year reversed") and "FY2024" in margin_gate(rev_)
                and "FY2025" in margin_gate(rev_), margin_gate(rev_)[:80]))
    one_yr = [(2022, -0.30), (2023, -0.32), (2024, -0.35), (2025, -0.10)]
    out.append(("Trend: improvement only in the latest step → 'one year is not a trend'",
                margin_gate(one_yr).startswith("One year is not a trend"), margin_gate(one_yr)[:80]))
    flat = [(2022, -0.30), (2023, -0.35), (2024, -0.33), (2025, -0.31)]
    out.append(("Trend: two improving steps but still below the start → flat or noisy",
                margin_gate(flat).startswith("Flat or noisy"), margin_gate(flat)[:80]))
    out.append(("Trend: fewer than four margins → refused", margin_gate(ok_m[1:]).startswith("Only 3"),
                margin_gate(ok_m[1:])))
    _soph = [TrendYear(2020 + i, None, -30.0 - i, None, "", None, None, 0, 0, None, "") for i in range(6)]
    out.append(("Coverage: operating income read for 6 years and revenue for none names the revenue line as the gap",
                coverage_gate(_soph).startswith("Operating income was read for 6 years but revenue for 0"),
                coverage_gate(_soph)[:70]))
    _full = [TrendYear(2022 + i, 1000.0 + i, 10.0 + i, None, "", None, None, 0, 0, None, "") for i in range(4)]
    out.append(("Coverage: silent when both lines cover four years, or neither does",
                coverage_gate(_full) == "" and coverage_gate(_soph[:3]) == "", ""))
    out.append(("Trend: only the last four years are read — an old collapse does not fail it",
                margin_gate([(2018, 0.50)] + ok_m) == "", "FY2018 at 50% ignored"))

    # 5. Revenue and start gates.
    out.append(("Revenue: compounding passes", revenue_gate([(2022, 100.0), (2023, 130.0), (2024, 160.0), (2025, 190.0)]) == "", ""))
    _rg = revenue_gate([(2022, 100.0), (2023, 120.0), (2024, 110.0), (2025, 105.0)])
    out.append(("Revenue: a fall in the latest year refuses, with the figures",
                _rg.startswith("Revenue is not compounding") and "105M" in _rg, _rg[:80]))
    out.append(("Start: a negative latest margin refuses with the year and figure",
                start_gate(2025, -0.60).startswith("No positive start") and "-60.0%" in start_gate(2025, -0.60),
                start_gate(2025, -0.60)[:70]))
    out.append(("Start: a positive latest margin passes", start_gate(2025, 0.09) == "", ""))

    # 6. ΔE from the profitable years only.
    mixed = [Year(fy=2021, N=-500, G=300, dS=40, price=20), Year(fy=2022, N=-100, G=350, dS=30, price=15),
             Year(fy=2023, N=200, G=400, T=0, dS=20, price=20), Year(fy=2024, N=500, G=450, T=100, dS=10, price=40)]
    _pp, _fys = profitable_pool(mixed)
    out.append(("ΔE pool takes FY2023–FY2024 only; loss years never enter it",
                _fys == [2023, 2024] and _pp.sum_N == 700, f"years {_fys}, ΣN {_pp.sum_N:,.0f}"))
    _pp_exp = pool(mixed[2:])
    out.append(("...and equals tool 1's pool() on those two rows", abs(_pp.dE - _pp_exp.dE) < 1e-12, f"{_pp.dE:.1%}"))
    mixed[3].excluded = "listing year"
    _pp2, _fys2 = profitable_pool(mixed)
    out.append(("...an excluded profitable year drops out", _fys2 == [2023] and _pp2.years == 1, f"years {_fys2}"))
    out.append(("...no profitable year → None, not a ratio", profitable_pool(mixed[:2]) == (None, []), "None"))
    gain_first = [Year(fy=2018, N=997, G=172, dS=0, price=0)] + mixed[:3]
    out.append(("...a profitable GAIN year before the crossing (Uber FY2018) stays out when since_fy is the crossing",
                profitable_pool(gain_first, since_fy=2023) == (pool([mixed[2]]), [2023]),
                f"years {profitable_pool(gain_first, since_fy=2023)[1]}"))
    _pl_rows = [TrendYear(2022, 1906.0, -161.0, None, "", None, None, 0, 0, None, ""),
                TrendYear(2023, 2225.0, 120.0, None, "", None, None, 0, 0, None, ""),
                TrendYear(2024, 2866.0, 310.0, None, "", None, None, 0, 0, None, ""),
                TrendYear(2025, 4476.0, 1414.0, None, "", None, None, 0, 0, None, "")]
    _lat, _c3 = revenue_rates(_pl_rows)
    out.append(("Revenue rates from the rows: Palantir 56.2% latest, 32.9% over three years",
                abs(_lat - 0.562) < 0.001 and abs(_c3 - 0.329) < 0.001, f"{_lat:.1%} / {_c3:.1%}"))
    _sd, _raw = stage0_growth_seed(_lat, _c3)
    out.append(("Stage 0 growth seeds from the LOWER filed rate, not tool 1's 25% cap",
                abs(_sd - 0.329) < 0.001 and _raw == _sd, f"{_sd:.1%}"))
    out.append(("...and caps at 50% with the filed rate kept for the caption",
                stage0_growth_seed(0.90, 0.70) == (0.50, 0.70) and stage0_growth_seed(None, None) == (0.08, None), ""))
    _n = ["Revenue is growing faster than it was — x", "Latest revenue growth is 56%, which is a launch rate",
          "FY2022 excluded — no share price, per Gate 2."]
    out.append(("Tool 1's three growth-seeding notes are dropped; every other note is kept",
                page_notes(_n) == _n[2:], f"{len(page_notes(_n))} of 3 kept"))
    out.append(("A refused cell is the dash as TEXT — None and NaN both — and a value keeps its format",
                cell(None, "{:+.1%}") == "—" and cell(float("nan"), "{:,.0f}") == "—" and cell(0.219, "{:+.1%}") == "+21.9%",
                ""))
    _lc = ladder_caption({8: 281.57, 15: 93.96, 20: float("nan")})
    out.append(("Ladder caption escapes every dollar sign and drops a NaN rung",
                _lc.count("\\$") == 2 and _lc.count("$") == 2 and "IV20" not in _lc, _lc))
    out.append(("Terminal seeded FROM the incremental margin is not 'above' it after rounding",
                not above_incremental(0.219, 0.21887) and above_incremental(0.225, 0.21887), ""))
    _bl = below_line_note([(2023, 1887.0, 1110.0), (2024, 9856.0, 2799.0)])
    out.append(("Below-the-line note is ONE note naming every year with its ratio",
                _bl.startswith("Net income exceeds operating income in 2 profitable years") and "FY2024" in _bl and "3.5x" in _bl
                and below_line_note([]) is None, _bl[:80]))
    out.append(("Stage 1 seed never sits above the Stage 0 rate",
                stage1_seed(0.15, 0.13) == 0.13 and stage1_seed(0.40, 0.50) == 0.25 and stage1_seed(0.10, 0.30) == 0.10,
                "13%, 25% cap, 10%"))
    # ΔE on the operating base. Uber-shaped: after-tax operating income
    # 7,484 over three years, GAAP SBC 5,500, true cost 9,707 → 43.8%. The
    # net-income pool on the same rows reads far higher because FY2024–25
    # carry ~14B of tax benefits and gains.
    _ub_y = [Year(fy=2022, N=-9141, G=1793, dS=90, price=30), Year(fy=2023, N=1887, G=1900, dS=0, price=45, T=1500),
             Year(fy=2024, N=9856, G=1800, dS=0, price=70, T=3000), Year(fy=2025, N=10053, G=1800, dS=0, price=80, T=3300)]
    _ub_r = [TrendYear(2022, 31877.0, -1832.0, None, "", None, None, -9141, 0, None, ""),
             TrendYear(2023, 37281.0, 1110.0, None, "", None, None, 1887, 0, None, ""),
             TrendYear(2024, 43978.0, 2799.0, None, "", None, None, 9856, 0, None, ""),
             TrendYear(2025, 52017.0, 5565.0, None, "", None, None, 10053, 0, None, "")]
    _op = operating_pool(_ub_y, _ub_r, 2023, 0.21)
    _exp_base = 0.79 * (1110 + 2799 + 5565)
    out.append(("Operating ΔE: base is Σ operating income × (1 − tax) over the post-crossing years only",
                _op.fys == [2023, 2024, 2025] and abs(_op.sum_base - _exp_base) < 1e-9, f"{_op.sum_base:,.0f}"))
    _exp_dE = (_exp_base + 5500 - 7800) / _exp_base
    out.append(("...ΔE = (base + ΣG − ΣΩ) / base, and the net-income pool on the same rows is far higher",
                abs(_op.dE - _exp_dE) < 1e-9 and profitable_pool(_ub_y, 2023)[0].dE > _op.dE + 0.2,
                f"operating {_op.dE:.1%} vs net-income {profitable_pool(_ub_y, 2023)[0].dE:.1%}"))
    _ub_r[3].oi = None
    out.append(("...a year without an operating line is out of the pool, not read as zero",
                operating_pool(_ub_y, _ub_r, 2023, 0.21).fys == [2023, 2024], ""))
    _ub_r[3].oi = 5565.0
    out.append(("...no operating-profit year since the crossing → None",
                operating_pool(_ub_y, _ub_r, 2026, 0.21) is None, ""))
    _cv_y = [Year(fy=2024, N=404, G=90, dS=0, price=150, Ce=900), Year(fy=2025, N=800, G=97, dS=0, price=300, Ce=850)]
    _cv_r = [TrendYear(2024, 13673.0, 990.0, None, "", None, None, 404, 0, None, ""),
             TrendYear(2025, 20322.0, 1881.0, None, "", None, None, 800, 0, None, "")]
    _cv = operating_pool(_cv_y, _cv_r, 2024, 0.21, shares_by_fy={})
    out.append(("Carvana-shaped: no share count in any year → the pool is flagged unmeasurable, not a 185% ΔE",
                _cv.missing_shares == [2024, 2025] and not _cv.measurable and _cv.dE > 1.25, f"raw {_cv.dE:.1%}, flagged"))
    _cv_msg = dE_gate(0.0, _cv, _cv.fys)[0]
    out.append(("...and the refusal names the missing years, not the 125% line",
                _cv_msg.startswith("ΔE cannot be measured: no year-end share count for FY2024, FY2025"), _cv_msg[:80]))
    out.append(("...a count for the year but not the one before still flags that year",
                operating_pool(_cv_y, _cv_r, 2024, 0.21, shares_by_fy={2024: 200.0, 2025: 210.0}).missing_shares == [2024]
                and operating_pool(_cv_y, _cv_r, 2024, 0.21, shares_by_fy={2023: 190.0, 2024: 200.0, 2025: 210.0}).measurable, ""))
    out.append(("IFRS names for the operating lines are in the reader (Grab reports in USD under IFRS)",
                CONCEPTS["OI"][1] == ["ProfitLossFromOperatingActivities"] and "CostOfSales" in CONCEPTS["COGS"][1]
                and CONCEPTS["CFO"][1] and CONCEPTS["CAPEX"][1], ""))
    out.append(("Financial sentence names lenders and brokers too, and where financials go instead",
                "lenders, brokers" in financial_sentence("Real Estate Agents", "6531")
                and "Financials Checker" in financial_sentence(None, "6141")
                and "indicatively" not in financial_sentence(None, "6141")
                and "insurer's revenue" not in financial_sentence(None, "6141"), ""))
    out.append(("Shares gate: a zero count refuses before anything per share is printed",
                shares_gate(0.0).startswith("No share count was read") and shares_gate(155.3) == "", ""))
    _gx = operating_pool([Year(fy=2025, N=447, G=50, dS=8, price=40)],
                         [TrendYear(2025, 616.0, 123.0, None, "", None, None, 447, 0, None, "")], 2025, 0.21)
    out.append(("...a tax-benefit year cannot flatter it: TGTX-shaped 447 net on 123 operating → ΔE on 97, not on 447",
                abs(_gx.sum_base - 123 * 0.79) < 1e-9 and _gx.dE < 0, f"{_gx.dE:.1%}"))
    _rg = dE_gate(_gx.dE, _gx, _gx.fys)[0]
    out.append(("...and the refusal sentence names the after-tax operating base",
                _rg.startswith("Owners' earnings have not inflected") and "after-tax operating income totalled 97M" in _rg, _rg[:90]))
    _one = dE_gate(_gx.dE, _gx, [2025])[0]
    out.append(("A one-year pool reads 'Over FY2025 (the profitable year since the crossing)', not FY2025–FY2025",
                "Over FY2025 (the profitable year since" in _one and _fy_range([2023, 2025]) == "FY2023–FY2025", _one[:70]))
    # PLTR-shaped: profits, but shares handed out at market dwarf them.
    pltr = [Year(fy=2023, N=210, G=476, dS=90, price=15), Year(fy=2024, N=462, G=692, dS=120, price=35)]
    _pl, _plf = profitable_pool(pltr)
    _ref, _app = dE_gate(_pl.dE, _pl, _plf)
    out.append(("ΔE gate: GAAP inflected, owners' earnings did not → refused, with the totals",
                _pl.dE < 0 and _ref.startswith("Owners' earnings have not inflected") and "FY2023–FY2024" in _ref
                and _app == 0.0, f"ΔE {_pl.dE:.1%}"))
    out.append(("ΔE gate: a positive box passes and is capped at 100% like tool 1",
                dE_gate(0.85, _pl, _plf) == ("", 0.85) and dE_gate(1.10, _pl, _plf) == ("", 1.0), "0.85 → 0.85, 1.10 → 1.00"))
    out.append(("ΔE gate: above 125% refused", dE_gate(1.30, _pl, _plf)[0].startswith("ΔE of 130.0% is above"), ""))
    _pos = pool([Year(fy=2024, N=500, G=100, dS=1, price=10)])
    out.append(("ΔE gate: a zero BOX against a positive measured pool names the box, not a failed inflection",
                dE_gate(0.0, _pos, [2024])[0].startswith("ΔE is set at 0.0%") and "118.0%" in dE_gate(0.0, _pos, [2024])[0],
                dE_gate(0.0, _pos, [2024])[0][:70]))
    out.append(("ΔE gate: no profitable year and box at zero → refused, asks for a hand-set figure",
                dE_gate(0.0, None, [])[0].startswith("No profitable year"), ""))

    # 7. Incremental margin cells and the window figure.
    a = TrendYear(2023, 1000.0, -50.0, None, "", None, None, 0, 0, None, "")
    b = TrendYear(2024, 1300.0, 40.0, None, "", None, None, 0, 0, None, "")
    c = TrendYear(2025, 1290.0, 60.0, None, "", None, None, 0, 0, None, "")
    e = TrendYear(2025, 1330.0, 60.0, None, "", None, None, 0, 0, None, "")
    out.append(("Incremental margin: (40 − −50) / 300 = 30.0%", abs(incremental_margin(a, b) - 0.30) < 1e-12,
                f"{incremental_margin(a, b):.1%}"))
    out.append(("Incremental margin: refused when revenue fell", incremental_margin(b, c) is None, "—"))
    out.append(("Incremental margin: refused when revenue moved under 5%", incremental_margin(b, e) is None, "+2.3%"))
    out.append(("Window incremental: first to last with both lines, 110/330 = 33.3%",
                abs(window_incremental([a, b, e]) - 110 / 330) < 1e-12, f"{window_incremental([a, b, e]):.1%}"))
    out.append(("Window incremental: refused when revenue did not grow over the window",
                window_incremental([b, c]) is None, "—"))
    tg = [TrendYear(2021, 7.0, -345.0, None, "", None, None, 0, 0, None, ""),
          TrendYear(2022, 3.0, -218.0, None, "", None, None, 0, 0, None, ""),
          TrendYear(2023, 234.0, 21.0, None, "", None, None, 0, 0, None, ""),
          TrendYear(2024, 329.0, 42.0, None, "", None, None, 0, 0, None, ""),
          TrendYear(2025, 616.0, 123.0, None, "", None, None, 0, 0, None, "")]
    out.append(("Post-crossing incremental: TG Therapeutics FY2023→25 keeps 26.7% of new revenue, against a 76.8% window figure",
                abs(post_crossing_incremental(tg, 2023) - 102 / 382) < 1e-12 and abs(window_incremental(tg) - 468 / 609) < 1e-12,
                f"{post_crossing_incremental(tg, 2023):.1%} vs {window_incremental(tg):.1%}"))
    out.append(("...refused with fewer than two years after the crossing, or no crossing",
                post_crossing_incremental(tg, 2025) is None and post_crossing_incremental(tg, None) is None, ""))

    # 8. Gross margin: tagged, derived, refused.
    out.append(("Gross profit: tagged wins", gross_profit(100.0, 60.0, 50.0) == (60.0, "GrossProfit"), ""))
    out.append(("Gross profit: derived from revenue less cost of revenue when not tagged",
                gross_profit(100.0, None, 45.0) == (55.0, "revenue − cost of revenue"), ""))
    out.append(("Gross profit: refused when neither is tagged", gross_profit(100.0, None, None) == (None, ""), ""))
    out.append(("Gross-margin ceiling: terminal above gross margin refused",
                gross_margin_gate(0.40, 0.35).startswith("Terminal operating margin of 40.0%")
                and gross_margin_gate(0.30, 0.35) == "" and gross_margin_gate(0.90, None) == "", ""))

    # 9. Terminal default: the lower of the two, capped, never below latest.
    _v5, _s5 = terminal_default(0.768, 0.20, 26.2, 5, 0.837, post_incr=0.267)
    out.append(("Terminal default: the post-crossing incremental bounds TGTX at 26.7%, not 76.8%",
                abs(_v5 - 0.267) < 1e-12 and _s5.startswith("the incremental margin since"), f"{_v5:.1%}"))
    out.append(("...and does not move Uber, whose post-crossing figure (30.2%) is above the window's (21.9%)",
                abs(terminal_default(0.219, 0.107, 0.055, 5, None, post_incr=0.302)[0] - 0.219) < 1e-12, ""))
    _v, _s = terminal_default(0.34, 0.09, 0.03, 5, 0.40)
    out.append(("Terminal default: pace path 9% + 3×5 = 24% beats a 34% window incremental",
                abs(_v - 0.24) < 1e-12 and _s.startswith("the trailing pace"), f"{_v:.1%} — {_s}"))
    _v2, _s2 = terminal_default(0.20, 0.09, 0.03, 5, 0.40)
    out.append(("...incremental wins when lower", abs(_v2 - 0.20) < 1e-12 and _s2.startswith("the window incremental"), f"{_v2:.1%}"))
    _v3, _s3 = terminal_default(0.34, 0.09, 0.03, 5, 0.18)
    out.append(("...gross margin caps both", abs(_v3 - 0.18) < 1e-12 and _s3.startswith("gross margin"), f"{_v3:.1%}"))
    out.append(("Pace path: a pace that runs past gross margin is described, not printed",
                pace_path_text(0.20, 26.2, 5, 0.837) == "above gross margin within 5y"
                and pace_path_text(0.20, 26.2, 5, None) == "above 100% within 5y"
                and pace_path_text(0.107, 0.055, 5, None) == "38.2% in 5y" and pace_path_text(0.1, None, 5, 0.5) == "—",
                pace_path_text(0.20, 26.2, 5, 0.837)))
    _v4, _s4 = terminal_default(None, 0.09, None, 5, None)
    out.append(("...no trend at all → the latest margin, and says so", _v4 == 0.09 and "no trend" in _s4, _s4))

    # 10. Runway.
    out.append(("Runway: 7,000 cash at a 2,500 burn = 2.8 years", runway_years(7000.0, -2000.0, 500.0) == (2.8, 2500.0), ""))
    out.append(("Runway: positive free cash flow → no runway to compute", runway_years(7000.0, 800.0, 300.0) == (None, 0.0), ""))
    out.append(("Runway: no cash-flow line → None, not zero", runway_years(7000.0, None, 300.0) == (None, 0.0), ""))
    out.append(("Runway: cash not read with a burn filed → no years figure, and the gate refuses on that ground",
                runway_years(0.0, -10.0, 8.0) == (None, 18.0)
                and runway_gate(5, None, 18.0, 0.0).startswith("Runway cannot be measured: a burn of 18M"),
                runway_gate(5, None, 18.0, 0.0)[:60]))
    _rw = runway_gate(5, 2.8, 2500.0, 7000.0)
    out.append(("Runway gate: 2.8 years against a 5-year path refuses with the figures",
                _rw.startswith("Runway shorter") and "2.8 years" in _rw and "2,500M" in _rw, _rw[:70]))
    out.append(("Runway gate: passes when the cash outlasts the path or there is no burn",
                runway_gate(2, 2.8, 2500.0, 7000.0) == "" and runway_gate(5, None, 0.0, 7000.0) == "", ""))

    # 11. Pace, below-the-line, sensitivity.
    out.append(("Pace: mean of the last three steps", abs(margin_pace([-0.5, -0.30, -0.20, -0.10, 0.02]) - 0.32 / 3) < 1e-12,
                f"{margin_pace([-0.5, -0.30, -0.20, -0.10, 0.02]):+.2%}"))
    uber = [TrendYear(2023, 37281.0, 1110.0, None, "", None, None, 1887.0, 0, None, ""),
            TrendYear(2024, 43978.0, 2799.0, None, "", None, None, 9856.0, 0, None, ""),
            TrendYear(2022, 31877.0, -1832.0, None, "", None, None, -9141.0, 0, None, "")]
    # Both profitable years flag: FY2023's 1,887 against 1,110 is a real
    # below-the-line gain (equity stakes), FY2024's 9,856 against 2,799 is
    # the tax benefit. The loss year cannot flag — there is no operating
    # profit to compare against.
    out.append(("Below the line: Uber FY2023 (1.7x) and FY2024 (3.5x) are flagged; the loss year is not",
                [f for f, _, _ in below_line_years(uber)] == [2023, 2024], str(below_line_years(uber))))
    base = IVParams(OE=1.0, shares=100.0, tier="Chapel", growth=0.15, net_cash=0.0, exit_multiple=14.5, blend=0.5)
    grid = sensitivity(base, 4000.0, 0.06, 0.21, 0.8, 0.25, [0.20, 0.30, 0.45], [3, 5, 7], 0.40)
    out.append(("Sensitivity: IV15 rises with the terminal margin in every column",
                all(grid[0][j] < grid[1][j] for j in range(2)), f"{grid[0][1]:.2f} < {grid[1][1]:.2f}"))
    out.append(("Sensitivity: a terminal margin above gross margin is a refused cell, not a number",
                grid[2] == [None, None, None], ""))
    _mid = IVParams(**{**base.__dict__, "OE": oe_seed(4000.0, 0.06, 0.21, 0.8), "stage0_years": 5,
                       "stage0_growth": stage0_rate(0.25, 0.06, 0.30, 5)})
    out.append(("Sensitivity: the centre cell is the page's own IV15, same engine call",
                abs(grid[1][1] - intrinsic_value(_mid, 15)) < 1e-9, f"{grid[1][1]:.2f}"))
    ggrid = growth_sensitivity(base, 4000.0, 0.06, 0.21, 0.8, [0.125, 0.1875, 0.25], [3, 5, 7], 0.30)
    out.append(("Growth grid: IV15 rises with Stage 0 growth in every column, and the seed row is the page's own IV15",
                all(ggrid[0][j] < ggrid[1][j] < ggrid[2][j] for j in range(3)) and abs(ggrid[2][1] - grid[1][1]) < 1e-9,
                f"{ggrid[0][1]:.2f} < {ggrid[1][1]:.2f} < {ggrid[2][1]:.2f}"))

    # 12. The shared seed helper still behaves as tool 1's does.
    out.append(("Shared seed helper: a loss on a profitable record still seeds from the median",
                seed_owners_earnings(-81.0, 1.009, True, 600.0) == (600.0, SEED_FROM_MEDIAN_LOSS), ""))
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
    out.append(("Sweep: SHAPE_DIP route sentence names the menu page",
                _route_ok(op_shape([(2021, 500.0), (2022, -600.0), (2023, 700.0), (2024, 800.0)])[1]),
                op_shape([(2021, 500.0), (2022, -600.0), (2023, 700.0), (2024, 800.0)])[1][-70:]))
    _swcx = [(2016, -6.0), (2017, 17.0), (2018, 63.0), (2019, 129.0), (2020, 214.0), (2021, 683.0),
             (2022, 851.0), (2023, 1037.0), (2024, 1022.0), (2025, 150.0)]
    out.append(("Sweep: SHAPE_STALE route sentence names the menu page",
                _route_ok(op_shape(_swcx)[1]), op_shape(_swcx)[1][-70:]))
    out.append(("Sweep: financial sentence names the menu page and routes to the Financials Checker",
                _route_ok(financial_sentence("Real Estate Agents", "6531"))
                and "Financials Checker" in financial_sentence("Real Estate Agents", "6531"),
                financial_sentence("Real Estate Agents", "6531")[:70]))
    out.append(("Sweep: ΔE-ceiling gate sentence names the menu page",
                _route_ok(dE_gate(1.30, None, [2023, 2024, 2025])[0]),
                dE_gate(1.30, None, [2023, 2024, 2025])[0][:70]))
    out.append(("Sweep: below-the-line note names the menu page",
                _route_ok(below_line_note([(2024, 500.0, 300.0)]) or ""),
                (below_line_note([(2024, 500.0, 300.0)]) or "")[-70:]))

    # ── Job 5b on this page (toolkit pass, 12 Sep 2026): the footer
    #    survives every refusal. Source-level: every st.stop() must be
    #    immediately preceded (blank lines aside) by a _page_footer() call,
    #    so the glossary, the checks and the disclaimer render on refusals.
    from pathlib import Path as _P
    _src = [l.strip() for l in _P(__file__).read_text(encoding="utf-8").split("\n")]
    _stops = [i for i, l in enumerate(_src) if l == "st.stop()"]
    def _footer_above(i):
        for j in range(i - 1, -1, -1):
            if _src[j]:
                return _src[j] == "_page_footer()"
        return False
    _bad = [i + 1 for i in _stops if not _footer_above(i)]
    out.append(("Footer survives refusal: every st.stop() is preceded by _page_footer()",
                bool(_stops) and not _bad,
                f"{len(_stops)} stop sites" + (f"; missing at source lines {_bad}" if _bad else "")))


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
    out.append(("The static switch note drops the buyback premise when no buyback was read",
                "buying stock back" in share_route_note("static", 56.3e6, 58.2e6,
                                                        "the 10-K cover page", 10, 10, 2025)
                and "buying stock back" not in share_route_note(
                    "static", 56.3e6, 58.2e6, "the 10-K cover page", 10, 10, 2025, any_T=False)
                and "not shares outstanding" in share_route_note(
                    "static", 56.3e6, 58.2e6, "the 10-K cover page", 10, 10, 2025, any_T=False),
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
    from pathlib import Path as _Pg2
    _sp = _Pg2(__file__).read_text(encoding="utf-8")
    out.append(("Gate 2: the note names the years and the old hedge is retired",
                "FY2022, FY2023 excluded — no share price, per Gate 2" in gate2_note([2022, 2023])
                and "that year" in gate2_note([2024])
                and ("their SBC cost is under" + "stated.") not in _sp,
                "the sentence is exact and the hedge is gone"))


    # ── B2: SHD input-seed fallback, 16 Sep 2026 ─────────────────
    _shd_s, _shd_n = shd_input_seed(0.0, {2023: 180.0e6, 2024: 202.1e6}, 1.0)
    out.append(("SHD fallback: an empty seed takes the latest weighted average, scaled, with the note",
                abs(_shd_s - 202.1) < 1e-9 and "202.1M, FY2024" in _shd_n
                and "need setting by hand" in _shd_n
                and abs(shd_input_seed(0.0, {2024: 100.0e6}, 10.0)[0] - 1000.0) < 1e-9,
                "the RDDT-era item: tool 2 seeded 202.1M while this cascade seeded zero"))
    out.append(("SHD fallback: a live seed and a read-nothing wavg both pass through untouched",
                shd_input_seed(190.9, {2024: 202.1e6}, 1.0) == (190.9, "")
                and shd_input_seed(0.0, {}, 1.0) == (0.0, ""),
                "GRAB stays refused: its IFRS-tagged average is invisible to this US-GAAP series"))

    # ══ THE DERIVED-EBIT PORT (19 Sep 2026): the block re-proved on ══
    # ══ this carrier (1-10, page 11's own synthetics), then the seam ══
    _rev = {2023: 3500.0, 2024: 3600.0, 2025: 3610.0}
    out.append(("Port: ladder — D1 fresh, D1 lagged, D4 with printed arithmetic, "
                "stale, none",
                mf_ebit_ladder({2025: 400.0}, _rev, {})[0:2] == ("D1", 2025)
                and mf_ebit_ladder({2023: 380.0}, _rev, {2025: 3197.0})[0:2]
                == ("D1", 2023)
                and mf_ebit_ladder({2013: 900.0}, _rev, {2025: 3197.0})[2][2025]
                == (413.0, "3,610 − 3,197 = 413")
                and mf_ebit_ladder({2013: 900.0}, _rev, {})[0] == "stale"
                and mf_ebit_ladder({}, _rev, {})[0] == "none",
                "five shapes"))
    _a2 = mf_arith(3944.6, 3037.4)
    _t2 = _a2.replace(",", "").split(" ")
    out.append(("Port: arithmetic formatter — integers plain, the HRB pair escalates "
                "and hand-checks at its own precision",
                mf_arith(3610.0, 3197.0) == "3,610 − 3,197 = 413" and ".6 − " in _a2
                and abs((float(_t2[0]) - float(_t2[2])) - float(_t2[4])) < 1e-9,
                _a2))
    out.append(("Port: balance ceiling — fresh silent, carried named, beyond the "
                "ceiling excluded at zero, absent noted",
                mf_balance_at({2025: 5.0}, 2025) == (5.0, "")
                and mf_balance_at({2023: 40.0}, 2025) == (40.0, "at FY2023, 2 behind")
                and mf_balance_at({2011: 1076.0}, 2025)[0] == 0.0
                and "treated as no longer filed" in mf_balance_at({2011: 1.0}, 2025)[1]
                and mf_balance_at({2026: 1.0}, 2025) == (0.0, "no year at or before"),
                "one ceiling, every line"))
    out.append(("Port: lag rule — ok at 0, note to the ceiling, refuse past it",
                mf_lag(2025, 2025) == (0, "ok") and mf_lag(2025, 2022) == (3, "note")
                and mf_lag(2025, 2021) == (4, "refuse"),
                "ceiling 3"))
    out.append(("Port: waterfall and class floors — kept capped, excess above the "
                "floor, 6324 zeroes excess, ordinary is the shared 2%",
                mf_cash_split(100.0, 300.0, 50.0) == (50.0, 250.0)
                and mf_cash_split(100.0, 300.0, 400.0) == (100.0, 0.0)
                and mf_class_floor("6324", 5000.0, 300.0, 0.02) == 300.0
                and mf_class_floor("5651", 5000.0, 300.0, 0.02) == 100.0,
                "waterfall + floors"))
    _kept, _ = mf_cash_split(100.0, 300.0, 50.0)
    _nwc = mf_nwc(800.0, 600.0, 40.0, 100.0, _kept)
    out.append(("Port: Greenblatt capital hand-check and the AZO floor — negative "
                "working capital collapses the base to net fixed assets",
                _nwc == 190.0 and mf_capital(_nwc, 500.0) == 690.0
                and mf_capital(-250.0, 500.0) == 500.0,
                f"nwc {_nwc}"))
    _y, _r, _yw, _rw = mf_legs(413.0, 5900.0, 690.0)
    _y2, _r2, _yw2, _ = mf_legs(413.0, -10.0, 690.0)
    _y3, _r3, _, _rw3 = mf_legs(-50.0, 5900.0, 0.0)
    out.append(("Port: legs exact, each denominator guard refuses alone, negative "
                "EBIT prints",
                abs(_y - 413.0 / 5900.0) < 1e-15 and abs(_r - 413.0 / 690.0) < 1e-15
                and _y2 is None and "cash pool" in _yw2 and _r2 is not None
                and _y3 is not None and _y3 < 0 and _r3 is None
                and "capital is zero" in _rw3,
                "legs + guards"))
    _g, _w = 120.0, 175.0
    _ya, _ra, _, _ = mf_legs(413.0 + (_g - _w), 5900.0, 690.0)
    out.append(("Port: the signature pins — yield gap exactly (G−Ω)/EV, capital "
                "identity exactly (G−Ω)/capital",
                abs((_ya - _y) - (_g - _w) / 5900.0) < 1e-12
                and abs((_ra - _r) - (_g - _w) / 690.0) < 1e-12,
                "both gaps"))
    out.append(("Port: disagreement guard dormant below two derived candidates, "
                "names both beyond tolerance",
                mf_rung_disagreement({"D4": 413.0}) == ""
                and mf_rung_disagreement({"D3": 500.0, "D4": 413.0})
                == "D3 500 vs D4 413",
                "guard"))
    out.append(("Port: interest note — tag named as the filing signs it, the net "
                "element carries its clause, absent states the limit",
                "InterestIncomeExpenseNet of -101.0M"
                in mf_interest_note(2025, -101.0, "InterestIncomeExpenseNet", 2025)
                and "a net figure" in mf_interest_note(2025, -101.0,
                                                       "InterestIncomeExpenseNet", 2025)
                and "cannot be quantified" in mf_interest_note(2026, None, "", 2015)
                and "last FY2015" in mf_interest_note(2026, None, "", 2015),
                "three variants"))
    # ── the seam and the guards this carrier adds (11-16) ──
    _msrc = _P(__file__).read_text(encoding="utf-8")
    _mk_a, _mk_b = ">>> MF-LEGS" + " BLOCK START", "<<< MF-LEGS" + " BLOCK END"
    out.append(("Port: both block markers present exactly once — the hash-audited "
                "region exists and is unique in this file",
                _msrc.count(_mk_a) == 1 and _msrc.count(_mk_b) == 1
                and _msrc.index(_mk_a) < _msrc.index(_mk_b),
                "one region"))
    _fb = ("MF_FALL" + "BACK_TRIGGERS", "_mf_fall" + "back_diluted",
           "MF RAW" + "-LEGS FALLBACK")
    out.append(("Port: the raw-legs fallback never arrived — page-11-local by "
                "decision of record, zero trace in this file's source",
                all(_msrc.count(p) == 0 for p in _fb),
                "do-not-port held"))
    _pt = {2024: {"rev": 100.0, "oi": None}, 2025: {"rev": 110.0, "oi": None}}
    _pd = {"rung": "D4", "cells": {2025: (22.0, "a"), 2024: (20.0, "b"), 2015: (1.0, "c")}}
    _pp = inf_apply_derived(_pt, _pd)
    _p1 = {2025: {"rev": 1.0, "oi": 5.0}}
    out.append(("Port: the trend patch — D4 fills window cells only, out-of-window "
                "years ignored, D1 and refusals pass through untouched",
                _pp[2024]["oi"] == 20.0 and _pp[2025]["oi"] == 22.0
                and 2015 not in _pp and len(_pp) == 2
                and inf_apply_derived(_p1, {"rung": "D1", "cells": {2025: (9.0, "")}})[2025]["oi"] == 5.0
                and inf_apply_derived(_p1, {"rung": "stale", "cells": {}})[2025]["oi"] == 5.0,
                "one write, rung-guarded"))
    _bq = inf_derived_banner({"rung": "D4", "fy": 2025, "oi_s": {},
                              "intexp_at": -101.5, "intexp_tag": "InterestIncomeExpenseNet",
                              "intexp_latest": 2025})
    _bu = inf_derived_banner({"rung": "D4", "fy": 2026, "oi_s": {2014: 5.0},
                              "intexp_at": None, "intexp_tag": "", "intexp_latest": 2015})
    out.append(("Port: the derived banner — OI state named per situation, the "
                "derivation and CostsAndExpenses stated, the between-EBIT-and-pretax "
                "clause present in both interest variants",
                "presents no operating-income subtotal" in _bq
                and "CostsAndExpenses" in _bq and "between EBIT and pretax" in _bq
                and "InterestIncomeExpenseNet" in _bq
                and "stopped at FY2014" in _bu and "no longer filed" in _bu
                and "cannot be quantified" in _bu and "between EBIT and pretax" in _bu,
                "both variants"))
    _rc = mf_recon_sentence(907.7, 853.9, 2026)
    out.append(("Port: the reconciliation line — residual named against filed pretax, "
                "the absent-pretax variant states the limit, the pretax tag pair is "
                "the two-element list",
                "derived EBIT" in _rc and "53.80" in _rc and "FY2026" in _rc
                and "cannot be bracketed" in mf_recon_sentence(907.7, None, 2026)
                and len(MF_PRETAX_TAGS[0]) == 2 and MF_PRETAX_TAGS[1] == [],
                "bracketed"))
    _c_d1 = inf_oi_caption("D1", [2024], 0)
    out.append(("Port: the caption by rung — D1 keeps the pre-port sentence to the "
                "byte, D4 names the derivation and unreached years, stale and none "
                "name the real cause",
                _c_d1 == "Operating income could not be read for FY2024. "
                and inf_oi_caption("D1", [], 0) == ""
                and "derived (see the banner above)" in inf_oi_caption("D4", [], 2026)
                and "could not be derived for FY2017" in inf_oi_caption("D4", [2017], 2026)
                and "neither an operating-income subtotal nor an all-in expense total"
                in inf_oi_caption("none", [2024], 0)
                and "stopped at FY2014" in inf_oi_caption("stale", [2024, 2025], 2014)
                and inf_oi_caption("stale", [], 2014) == "",
                "four rungs"))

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
                _src21.count("issuers filing in their home currency " + _tail21) == 1
                and _src21.count("currency are not " + "supported.\")") == 0
                and currency_facts(_fx212("6-K"), _n212) == {}
                and not _annual(_fx212("6-K"), CONCEPTS["N"][0], CONCEPTS["N"][1],
                                [], True, False, {})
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
                and _src21.count("first_fy=_route" + "_first))") == 1,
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
                and _src21.count('"buyback_fys": fact_years(series.get(' + '"T"))') == 1
                and buyback_cell(0.0, True, "{:,.1f}") == "0.0"
                and buyback_cell(0.0, False, "{:,.1f}") == "—"
                and buyback_cell(1234.5, True, "{:,.1f}") == "1,234.5"
                and BUYBACK_DASH_KEY == ("In Buybacks, a dash is a year with no buyback fact; "
                                         "a zero is a filed zero.")
                and _src21.count('"Buybacks": buyback_cell(y.T, y.fy in _bbf, ' + '_mfmt2),') == 1
                and _src21.count('"Buybacks": ' + 'y.T') == 0
                and _src21.count("hide_index=True)\n" + " " * 8
                                 + "st.caption(BUYBACK_DASH" + "_KEY)") == 1,
                "an added key; Year.T and every total untouched"))

    return out


def _raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


# ══════════════════════════════════════════════════════════════════════
#  UI
# ══════════════════════════════════════════════════════════════════════
#
# NOTE ON DOLLAR SIGNS: Streamlit markdown parses $...$ as LaTeX. Any literal
# dollar amount inside st.write/markdown/success/error/info/warning must be
# escaped as \$ or the text between two of them silently becomes an equation.
# st.metric, st.code and st.dataframe are unaffected.


def _fmt_pct(v):
    return "—" if v is None else f"{v:.1%}"



# Defined above the UI so the refusal paths can render it before st.stop().
def _page_footer() -> None:
    """The glossary, the self-test button and the disclaimer. A refused
    ticker st.stop()s before the bottom of the script, and these used to
    die with it (Chen, GRAB, 5 Sep 2026, on the Tragic Algebra Analyzer) —
    the reader on a refused page is exactly the reader who may want to run
    the checks. Called before every stop and once at the bottom. Ported in
    the toolkit pass, 12 Sep 2026."""
    st.divider()
    _r1, _r2 = st.columns(2)
    with _r1:
        with st.expander("What the numbers mean", expanded=False):
            st.markdown(
                "**Operating margin** — GAAP operating income over revenue. The line this page "
                "projects: one tag in nearly every 10-K, above interest, tax and one-offs. "
                "Where no subtotal is filed, the figure is derived as revenue minus the filed "
                "all-in expense total and labeled as such on every surface.\n\n"
                "**Incremental margin** — the share of each new revenue dollar that reached operating "
                "income. When it runs above the current margin, leverage is appearing.\n\n"
                "**Stage 0** — Burry's extra stage for inflecting hypergrowth: the margin projected "
                "geometrically to a terminal margin over stated years, then his normal stages. "
                "That path is a constant growth rate, so the Tragic Algebra Analyzer's engine carries it exactly.\n\n"
                "**ΔE** — the share of profit that reaches shareholders after the true cost of stock "
                "comp. Measured here over the profitable years only, never across the losses.\n\n"
                "**The refusals** — this app's. Wrong shape, a trend that reversed or is one year old, "
                "flat or noisy margins, no positive start, owners' earnings that never inflected, a "
                "terminal margin above gross margin, a runway shorter than the path.")

    with _r2:
        with st.expander("Verify the engine"):
            st.caption("Ported-engine checks against the Tragic Algebra Analyzer's figures, the Stage 0 "
                       "identity built by hand, "
                       "and every shape, gate and refusal on synthetic series. They do not use live filings.")
            if st.button("Run checks"):
                _results = self_test()
                _sev, _line = test_summary(_results)
                getattr(st, _sev)(_line)
                for name, ok, got in _results:
                    st.write(("✅ " if ok else "❌ ") + f"{name} — {got}")

    st.caption(
        "Research aid, not financial advice. Outputs depend on estimates you supply. The pricing "
        "follows Michael Burry's published writing; the trend evidence and the refusals are this "
        "project's own. Independent, not affiliated with or endorsed by him or Scion Asset Management.")

st.set_page_config(
    page_title="Inflection Checker — is the turn visible in the filings, and what is it worth at 15%",
    page_icon="🌱",
    layout="centered",
    initial_sidebar_state="collapsed",
)
st.title("🌱 Inflection Checker")
st.caption("For companies whose income statement looks terrible but whose trend tells a story. "
           "Is the turn actually in the filings — and if it continues, what is it worth at 15%?")

if not _sec_contact():
    st.warning(
        "**No SEC contact address set.** The SEC requires a real email in the request header "
        "and blocks generic user agents, so lookups will fail. Add `sec_contact = "
        "\"you@example.com\"` in Streamlit Settings → Secrets, or set a SEC_CONTACT "
        "environment variable locally.")

if "inf_years" not in st.session_state:
    st.info(
        "**Three parts, and which is whose.** The trend evidence — ten years of operating "
        "margin, incremental margin, costs against revenue, burn against cash, dilution — is "
        "this app's own tabulation, no published framework. The pricing is Burry's Stage 0: "
        "the margin projected geometrically from the company's own trend to a terminal margin "
        "you set, then his normal stages at 15%. The refusals are this app's, and they fire "
        "often. Annual filings only, so a turn that happened this year reaches this page with "
        "the next 10-K.\n\n"
        "Enter a US-listed ticker. Companies profitable throughout, or with a loss year on a "
        "profitable record, are sent to the Tragic Algebra Analyzer.")

with st.form("inf_lookup"):
    ticker = st.text_input("Stock ticker", placeholder="UBER · FRSH · PLTR — press Enter").upper().strip()
    submitted = st.form_submit_button("Evaluate", type="primary")

tier_name = st.selectbox("Moat tier", list(AICT), index=2,
                         format_func=lambda t: f"{t} — {TIER_BLURB[t]}",
                         help="Sets stage lengths after Stage 0, how far growth fades in stage 2, "
                              "the terminal cap and the exit multiple. The Tragic Algebra Analyzer's tiers, unchanged.")

if submitted:
    if not ticker:
        st.warning("Enter a ticker first.")
    else:
        try:
            with st.spinner(f"Reading {ticker} annual filings…"):
                yrs, notes, pre = load(ticker, 10)
                # The derived-EBIT seam (19 Sep 2026): same cached facts,
                # page 11's reads, the block's ladder. D1 patches nothing.
                drv = inf_derived(ticker)
                pre["trend"] = inf_apply_derived(pre.get("trend", {}), drv)
                pre["tags"] = list(pre.get("tags", [])) + inf_derived_tag_rows(drv)
            st.session_state.update(inf_years=yrs, inf_notes=notes, inf_pre=pre, inf_tk=ticker,
                                    inf_drv=drv)
        except ValueError as e:
            st.error(f"Could not load {ticker}: {e}")
        except Exception as e:
            st.error(
                f"Could not load {ticker} — {type(e).__name__}: {e}\n\n"
                "This is a gap in how the filings were read, not something you did. Filers with "
                "several share classes, recent listings and foreign issuers are the usual causes.")

years = st.session_state.get("inf_years", [])
if years and ticker and st.session_state.get("inf_tk") == ticker:
    notes, pre, tk = st.session_state["inf_notes"], st.session_state["inf_pre"], st.session_state["inf_tk"]
    drv = st.session_state.get("inf_drv", {})
    rows = build_trend(years, pre.get("trend", {}), pre.get("shares_by_fy", {}))
    alerts: list[tuple[str, str]] = [("info", n) for n in page_notes(notes)]

    # A financial filer is refused BEFORE the table. Oscar Health, 1 Sep
    # 2026: SIC 6324, and the table printed revenue of 21M and an operating
    # margin of +278% for a company with $9B of premiums — filed numbers,
    # but not an insurer's revenue. Every other refusal keeps the table,
    # because for every other filer the table is right.
    if pre.get("financial"):
        st.markdown("---")
        st.subheader("Is the turn in the filings?")
        st.error("**Not this page.** " + financial_sentence(pre.get("sic_desc"), pre.get("sic")))
        with st.expander("Notes and detail", expanded=False):
            for kind_, msg in alerts:
                getattr(st, kind_)(msg)
            st.write("**What was read from the filings** — every tag, found or missing")
            st.dataframe(pd.DataFrame(pre.get("tags", [])), width='stretch', hide_index=True)
        _page_footer()
        st.stop()

    # ══ trend evidence — always printed, before any refusal ══════════
    st.markdown("---")
    st.subheader(f"Trend evidence · {tk}")
    if drv.get("rung") == "D4":
        st.info(inf_derived_banner(drv))
    st.caption("Every column is a filed number or a named identity on two filed numbers. "
               "A blank cell is a refused cell, not zero. Years marked * are excluded from the "
               "stock-comp columns as capital events; their revenue and margins are still read.")

    _incr_cells = [None] + [incremental_margin(rows[i - 1], rows[i]) for i in range(1, len(rows))]
    _mfmt = money_fmt([v for r in rows for v in (r.rev, r.oi, r.gp, r.N, r.fcf, r.omega)])
    _oi_hdr = "Operating income (derived)" if drv.get("rung") == "D4" else "Operating income"
    st.dataframe(pd.DataFrame([{
        "FY": f"{r.fy}*" if r.excluded else str(r.fy),
        "Revenue": cell(r.rev, _mfmt),
        "Rev growth": cell(growth_pct(r.rev, rows[i - 1].rev) if i else None, "{:+.1%}"),
        "Gross margin": cell(r.gm, "{:.1%}"),
        _oi_hdr: cell(r.oi, _mfmt),
        "Op margin": cell(r.opm, "{:+.1%}"),
        "Costs growth": cell(growth_pct(r.costs, rows[i - 1].costs) if i else None, "{:+.1%}"),
        "Incremental margin": cell(_incr_cells[i], "{:+.1%}"),
        "Net margin": cell(r.nm, "{:+.1%}"),
        "FCF": cell(r.fcf, _mfmt),
        "True SBC cost / rev": cell(r.omega_pct, "{:.1%}"),
        "Shares (M)": cell(r.shares, "{:,.1f}"),
        "Share change": cell(growth_pct(r.shares, rows[i - 1].shares) if i else None, "{:+.1%}"),
    } for i, r in enumerate(rows)]), width='stretch', hide_index=True)

    _gp_src = {r.gp_source for r in rows if r.gp_source}
    _missing_gp = [r.fy for r in rows if r.gp is None]
    _missing_oi = [r.fy for r in rows if r.oi is None]
    _cap = (("Gross margin is " + (" / ".join(sorted(_gp_src)) if _gp_src else "not readable")
             + (f"; refused for FY{', FY'.join(str(f) for f in _missing_gp)}" if _missing_gp and _gp_src else "")
             + ". ") if (_gp_src or _missing_gp) else "")
    _cap += inf_oi_caption(drv.get("rung", "D1"), _missing_oi,
                           max(drv.get("oi_s") or [0]))
    _cap += ("Costs growth is total costs (revenue less operating income) year over year — when it runs "
             "below revenue growth, that is operating leverage. Incremental margin is the share of each "
             "new revenue dollar that reached operating income; refused where revenue fell or moved "
             "under 5%. FCF is cash from operations less capex.")
    st.caption(_cap)

    if drv.get("rung") == "D4":
        with st.expander("The derivation, year by year", expanded=False):
            st.caption("Revenue minus the filed all-in expense total, each subtraction "
                       "printed at a precision where it checks by hand.")
            _wfys = {r.fy for r in rows}
            for _dfy in sorted(set(drv["cells"]) & _wfys):
                st.markdown(f"**FY{_dfy}**: {drv['cells'][_dfy][1]}")
            st.caption(mf_recon_sentence(drv["cells"][drv["fy"]][0],
                                         drv.get("pretax_s", {}).get(drv["fy"]),
                                         drv["fy"]))

    # ── summaries ──
    _opm_pts = [(r.fy, r.opm) for r in rows if r.opm is not None]
    _oi_pts = [(r.fy, r.oi) for r in rows]
    _rev_pts = [(r.fy, r.rev) for r in rows]
    _w_incr = window_incremental(rows)
    _pace = margin_pace([m for _, m in _opm_pts])
    _first_both = next((r for r in rows if r.rev is not None and r.oi is not None), None)
    _last = rows[-1]
    _rw, _burn = runway_years(pre.get("cash", 0.0), _last.cfo, _last.capex)
    s1, s2, s3 = st.columns(3)
    s1.metric("Incremental margin, window", _fmt_pct(_w_incr),
              f"FY{_first_both.fy}→FY{_last.fy}" if _first_both else "not readable")
    s2.metric("Margin pace, last 3 steps", "—" if _pace is None else f"{_pace:+.1%}/yr",
              f"to {_fmt_pct(_last.opm)} in FY{_last.fy}")
    s3.metric("Runway", "no burn" if _burn == 0 and _last.cfo is not None else
              "—" if _rw is None else f"{_rw:.1f} years",
              f"burn {_burn:,.0f}M on {pre.get('cash', 0.0):,.0f}M cash" if _rw is not None else
              ("cash-flow line not read" if _last.cfo is None else
               f"burn {_burn:,.0f}M, cash not read" if _burn > 0 else f"FCF +{_last.fcf:,.0f}M, FY{_last.fy}"))

    # ══ refusals, in order ═══════════════════════════════════════════
    st.markdown("---")
    st.subheader("Is the turn in the filings?")
    kind, sentence = op_shape(_oi_pts)
    stop = ""
    if kind in SENT_TO_TOOL_1:
        stop = sentence + " Use the Tragic Algebra Analyzer."
    elif kind in (SHAPE_NOISY, SHAPE_TOO_FEW):
        stop = sentence
    if stop:
        st.error(f"**Not this page.** {stop}")
    else:
        st.write(sentence)
        _mg = coverage_gate(rows) or margin_gate(_opm_pts)
        _rg = revenue_gate(_rev_pts)
        _sg = start_gate(_last.fy, _last.opm)
        if _mg:
            st.error(f"**No inflection visible.** {_mg}")
            stop = _mg
        else:
            st.success("**Losses narrowing.** " + margin_trend_sentence(_opm_pts))
        if not stop and _rg:
            st.error(f"**Not compounding.** {_rg}")
            stop = _rg
        if not stop and _sg:
            _head, _rest = _sg.split(":", 1)
            st.error(f"**{_head}.** {_rest.strip()[:1].upper() + _rest.strip()[1:]}")
            stop = _sg
        if kind == SHAPE_ALL_NEGATIVE and _sg and _mg:
            # both told: what the trend says AND that there is nothing to price
            st.caption("Both apply: the trend rule fails and there is no positive margin either way.")

    if stop:
        with st.expander("Notes and detail", expanded=False):
            for kind_, msg in alerts:
                getattr(st, kind_)(msg)
            st.write("**What was read from the filings** — every tag, found or missing")
            st.dataframe(pd.DataFrame(pre.get("tags", [])), width='stretch', hide_index=True)
        _page_footer()
        st.stop()

    # ══ judgement inputs ═════════════════════════════════════════════
    st.markdown("---")
    st.subheader("Pricing — Burry's Stage 0, on the Tragic Algebra Analyzer's engine")
    st.caption("Filed numbers above; judgement in the boxes below, and the assumptions block says "
               "which is which. An inflection valuation is mostly the margin assumption — the "
               "grid under the verdict shows how much.")

    _cross_fy = crossing_year(_oi_pts)
    _post_incr = post_crossing_incremental(rows, _cross_fy)
    _gm_latest = _last.gm
    m0 = _last.opm
    rev0 = _last.rev

    j1, j2, j3 = st.columns(3)
    s0_years = j2.number_input("Years to terminal margin", min_value=1, max_value=10,
                               value=STAGE0_DEFAULT_YEARS, step=1,
                               help="The length of Stage 0. Five is a convention, not evidence; "
                                    "the pace beside the margin box says what the trend would do.")
    _t_default, _t_src = terminal_default(_w_incr, m0, _pace, int(s0_years), _gm_latest, _post_incr)
    terminal = j1.number_input("Terminal operating margin (%)", value=round(_t_default * 100, 1), step=1.0,
                               min_value=0.1, max_value=95.0,
                               help="The margin the business reaches at the end of Stage 0 — "
                                    "mature competitors' margins are your judgement; enter them. "
                                    "Seeded from " + _t_src + ".") / 100.0
    j1.caption(f"Seeded from {_t_src}. Window incremental {_fmt_pct(_w_incr)}; since the FY{_cross_fy} "
               f"crossing {_fmt_pct(_post_incr)}; trailing pace {pace_path_text(m0, _pace, int(s0_years), _gm_latest)}; "
               f"gross margin {_fmt_pct(_gm_latest)}. The lowest seeds the box.")

    _lat_g, _cagr3 = revenue_rates(rows)
    _g0_seed, _g0_raw = stage0_growth_seed(_lat_g, _cagr3)
    g_rev = j3.number_input("Revenue growth through Stage 0 (%)", value=round(_g0_seed * 100, 1), step=1.0,
                            min_value=-50.0, max_value=100.0,
                            help="Seeded from the lower of the latest year and the 3-year CAGR, capped "
                                 f"at {STAGE0_GROWTH_CAP:.0%}.") / 100.0
    j3.caption(f"Filed: latest year {_fmt_pct(_lat_g)}, 3-year CAGR {_fmt_pct(_cagr3)}; seeded from the lower"
               + (f", capped at {STAGE0_GROWTH_CAP:.0%}" if _g0_raw is not None and _g0_raw > STAGE0_GROWTH_CAP else "")
               + ". A launch rate does not compound for fifteen years — the years box bounds it.")
    g1 = j3.number_input("Growth after Stage 0 (%)", value=round(stage1_seed(pre.get("growth"), _g0_seed) * 100, 1),
                         step=0.5, min_value=-50.0, max_value=60.0,
                         help="Stage 1 growth once the margin path is done. The Tragic Algebra Analyzer's own "
                              "rule (latest "
                              "revenue growth capped at 25%), and never above the Stage 0 rate; it should "
                              "usually be lower still after years of hypergrowth.") / 100.0
    tax = j2.number_input("Tax rate (%)", value=TAX_DEFAULT * 100, step=1.0, min_value=0.0, max_value=60.0,
                          help="Normalised, not the filed rate. Burry normalises per company. Also the "
                               "rate ΔE below is measured at.") / 100.0

    _measured = operating_pool(years, rows, _cross_fy, tax, pre.get("shares_by_fy", {}))
    _prof_fys = _measured.fys if _measured is not None else []
    _dE_seed = _measured.dE if _measured is not None and _measured.measurable else 0.0
    dE_box = j2.number_input("ΔE (%)", value=round(_dE_seed * 100, 1), step=1.0,
                             help="Share of after-tax operating profit that reaches shareholders after the "
                                  "true cost of stock comp: (operating income × (1 − tax) + GAAP SBC − true "
                                  "SBC cost) ÷ operating income × (1 − tax), pooled over the profitable "
                                  "years since the crossing. Measured on the base this page projects, so "
                                  "no tax benefit or gain below the operating line can flatter it; the Tragic Algebra "
                                  "Analyzer's "
                                  "ΔE on net income will read differently. Held constant through Stage 0, "
                                  "the conservative side.") / 100.0
    _dE_set_by_hand = _measured is None or not _measured.measurable or abs(dE_box - _measured.dE) > 5e-4
    if _measured is not None and not _measured.measurable:
        j2.caption("Not measurable: no year-end share count for FY"
                   + ", FY".join(str(f) for f in _measured.missing_shares)
                   + " (or the year before), so the shares delivered priced at zero. Set it by hand.")
    elif _measured is not None:
        j2.caption(f"Measured {_measured.dE:.1%} on after-tax operating income over "
                   f"{_fy_range(_prof_fys)}"
                   + (" (one year)" if len(_prof_fys) == 1 else f" ({len(_prof_fys)} years)")
                   + f": base {_measured.sum_base:,.0f}M, GAAP SBC {_measured.sum_G:,.0f}M, true cost "
                   f"{_measured.sum_omega:,.0f}M.")
    else:
        j2.caption(f"No operating-profit year since the FY{_cross_fy} crossing to measure it on.")

    k1, k2, k3 = st.columns(3)
    price = k1.number_input("Price", value=float(current_price(pre.get("ticker", tk)) or 100.0), step=0.01)
    shares = k2.number_input("Diluted shares (M)", value=float(round(pre["shares"], 1)), step=1.0)
    cash = k3.number_input("Cash & investments ($M)", value=float(round(pre.get("cash", 0.0), 1)), step=10.0)
    debt = k3.number_input("Total debt ($M)", value=float(round(pre.get("debt", 0.0), 1)), step=10.0)
    net_cash = cash - debt
    _rw, _burn = runway_years(cash, _last.cfo, _last.capex)

    with st.expander("Model settings — the Tragic Algebra Analyzer's, unchanged"):
        m1, m2 = st.columns(2)
        exit_m = m1.number_input("Exit multiple", value=round(AICT[tier_name].default_exit_multiple, 2), step=0.5)
        m2_style = m1.radio("Exit-multiple leg", ["dcf", "hold"], horizontal=True,
                            format_func=lambda v: "Cash flows + exit" if v == "dcf" else "Buy and hold to year 15")
        blend = m2.slider("Long-horizon weight", 0.0, 1.0, 0.5, 0.05)
        t = AICT[tier_name]
        st.caption(f"{tier_name}: after Stage 0, stage 1 {t.stage1_years}y, stage 2 {t.stage2_years}y at "
                   f"{t.stage2_multiplier:.2f}x, terminal cap {t.terminal_growth_cap:.0%}.")

    # Up-C basis (§5.5 G, 15 Sep 2026 — supersedes the queue-G stop):
    # rendered with the live gates because that is where this page decides.
    # Verified consolidated income → the basis banner and the IV15 below it
    # on one basis; unverified → the surviving stop, "Refused." prefix as
    # before.
    _upcb = pre.get("up_c_basis")
    if any(e.up_c for e in XBRL_REGISTRY.get(tk, ())) and shares > 0:
        if _upcb and _upcb.get("ok"):
            st.info(up_c_basis_banner(tk, shares, _upcb))
        else:
            st.error("**Refused.** " + up_c_sentence(tk, shares))
            with st.expander("Notes and detail", expanded=False):
                for kind_, msg in alerts:
                    getattr(st, kind_)(msg)
                st.write("**What was read from the filings** — every tag, found or missing")
                st.dataframe(pd.DataFrame(pre.get("tags", [])), width='stretch', hide_index=True)
            _page_footer()
            st.stop()

    # ── live gates on the boxes ──
    _ref8b = shares_gate(shares)
    _ref9, applied_dE = dE_gate(dE_box, _measured, _prof_fys)
    _ref10 = gross_margin_gate(terminal, _gm_latest)
    _ref11 = runway_gate(int(s0_years), _rw, _burn, cash)
    for _r in (_ref8b, _ref9, _ref10, _ref11):
        if _r:
            st.error("**Refused.** " + _r)
    if _ref8b or _ref9 or _ref10 or _ref11:
        with st.expander("Notes and detail", expanded=False):
            for kind_, msg in alerts:
                getattr(st, kind_)(msg)
            st.write("**What was read from the filings** — every tag, found or missing")
            st.dataframe(pd.DataFrame(pre.get("tags", [])), width='stretch', hide_index=True)
        _page_footer()
        st.stop()

    if above_incremental(terminal, _w_incr):
        alerts.append(("warning",
                       f"Terminal margin of {terminal:.1%} is above the incremental margin of "
                       f"{_w_incr:.1%} the company achieved on each new revenue dollar over the window. "
                       "The path assumes leverage not yet demonstrated in the filings."))
    _bl_note = below_line_note(below_line_years(rows))
    if _bl_note:
        alerts.append(("warning", _bl_note))
    if _measured is not None and len(_prof_fys) == 1 and not _dE_set_by_hand:
        alerts.append(("warning", f"ΔE is measured on a single profitable year, FY{_prof_fys[0]}. One year "
                                  "of stock-comp cost against one year of profit is a reading, not a rate."))
    if dE_was_capped(dE_box):
        alerts.append(("warning", f"ΔE measured {dE_box:.1%}; projected at 100% — a company cannot keep "
                                  "more than every reported dollar. Same cap as the Tragic Algebra Analyzer."))

    OE0 = oe_seed(rev0, m0, tax, applied_dE)
    g0 = stage0_rate(g_rev, m0, terminal, int(s0_years))
    par = IVParams(OE=OE0, shares=shares, tier=tier_name, growth=g1, net_cash=net_cash,
                   exit_multiple=exit_m, blend=blend, m2_style=m2_style,
                   stage0_years=int(s0_years), stage0_growth=g0)
    iv15 = intrinsic_value(par, 15)

    # ══ verdict ══════════════════════════════════════════════════════
    st.markdown("---")
    st.subheader(f"Verdict · {tk}")
    if iv15 != iv15:
        st.error("Required return must exceed the tier's terminal growth cap.")
        _page_footer()
        st.stop()
    if iv15 < 0:
        st.error(f"**Not investible.** No share price — not even one cent — delivers 15% a year "
                 f"to a long-term shareholder in {tk} on these inputs.")
        _page_footer()
        st.stop()
    ratio = price / iv15
    er = expected_return(price, par)
    zn, zkind = zone(ratio)
    er_txt = "implausible" if er == float("inf") else f"{er:.1%}"
    _broken = er == float("inf") or (price > 0 and iv15 / price > 20)
    v1, v2, v3 = st.columns(3)
    v1.metric("IV15", f"${iv15:,.2f}", f"market ${price:,.2f}")
    v2.metric("Price / IV15", f"{ratio:.2f}x", "not usable" if _broken else zn)
    v3.metric("Expected return", er_txt, "no score — see below" if _broken else f"score {valuation_points(ratio)}/35")
    if _broken:
        st.error(f"**This result is not believable — an input is wrong.** IV15 of {d(iv15)} against a "
                 f"{d(price)} share price is a broken assumption, not a bargain. Check the terminal "
                 "margin, the growth through Stage 0 and the share count.")
    else:
        getattr(st, zkind)(f"**{zn}** at {ratio:.2f}x IV15 — implied {er_txt} a year.")
    _lad = ladder(par)
    st.caption(ladder_caption(_lad))
    st.caption(f"Stage 0: owners' earnings seeded at {OE0:,.0f}M (revenue {rev0:,.0f}M × margin {m0:.1%} × "
               f"(1 − {tax:.0%}) × ΔE {applied_dE:.1%}), growing {g0:.1%} a year for {int(s0_years)} years to "
               f"{rev0 * (1 + g_rev) ** int(s0_years) * terminal * (1 - tax) * applied_dE:,.0f}M "
               f"(revenue {rev0 * (1 + g_rev) ** int(s0_years):,.0f}M at {terminal:.1%}). Then {tier_name}'s stages at {g1:.1%}.\n\n"
               "This is not the Tragic Algebra Analyzer's IV15 for the same ticker, and should not be. "
               "That page seeds owners' "
               "earnings from forward net income × ΔE with no Stage 0; this page seeds from operating "
               "income — above interest, tax and one-offs — and projects the margin. Same filings, same "
               "year-by-year table, a different question.")

    # ── sensitivity ──
    st.write("**What the assumptions do to IV15** — terminal margin down the side, years across")
    _terms = [max(0.005, terminal - 0.05), terminal, terminal + 0.05]
    _yrs = list(dict.fromkeys([max(1, int(s0_years) - 2), int(s0_years), int(s0_years) + 2]))
    _grid = sensitivity(par, rev0, m0, tax, applied_dE, g_rev, _terms, _yrs, _gm_latest)
    st.dataframe(pd.DataFrame([{"Terminal margin": f"{mT:.1%}",
                                **{f"{n}y": cell(v, "${:,.2f}", "above gross margin") for n, v in zip(_yrs, _grid[i])}}
                               for i, mT in enumerate(_terms)]), width='stretch', hide_index=True)
    st.caption("Every cell is the same engine call with one input moved. Market price for reference: "
               f"{d(price)}.")
    st.write(f"**…and growth through Stage 0** — at the {terminal:.1%} terminal margin, years across")
    _gs = [g_rev * 0.5, g_rev * 0.75, g_rev]
    _ggrid = growth_sensitivity(par, rev0, m0, tax, applied_dE, _gs, _yrs, terminal)
    st.dataframe(pd.DataFrame([{"Stage 0 growth": f"{g:.1%}" + (" (box)" if i == 2 else ""),
                                **{f"{n}y": cell(v, "${:,.2f}") for n, v in zip(_yrs, _ggrid[i])}}
                               for i, g in enumerate(_gs)]), width='stretch', hide_index=True)
    st.caption("Rows run at half, three-quarters and the box's rate: a launch rate inflates this lever, "
               "so the risk is below the seed, not above it.")

    with st.expander("Notes and detail", expanded=False):
        for kind_, msg in alerts:
            getattr(st, kind_)(msg)

        st.write("**Owners' earnings, year by year** — identical to the Tragic Algebra Analyzer for the same ticker")
        _dE_text = lambda v: "n/a (base too small)" if v is None else f"{v:.1%}"
        _med_N = median_positive_N([y.N for y in years])
        _mfmt2 = money_fmt([v for y in years for v in (y.N, y.G, y.T, y.omega, y.OE)])
        # READER session (14 Dec 2026), R7: Buybacks is a text cell, the
        # same characters as before where a fact was read and a dash where
        # none was. See buyback_cell.
        _bbf = set(pre["buyback_fys"])
        st.dataframe(pd.DataFrame([{
            "FY": f"{y.fy}*" if y.excluded else str(y.fy),
            "Net income": y.N, "GAAP SBC": y.G,
            "Buybacks": buyback_cell(y.T, y.fy in _bbf, _mfmt2),
            "Share change": y.dS, "Avg price": y.price, "True SBC cost": y.omega,
            "Owners' earnings": y.OE,
            "ΔE": _dE_text(dE_cell(y.N, y.dE, _med_N))} for y in years]).style.format({
                "Net income": _mfmt2, "GAAP SBC": _mfmt2,
                "Share change": "{:+,.1f}", "Avg price": "${:,.2f}", "True SBC cost": _mfmt2,
                "Owners' earnings": _mfmt2}, na_rep="—"),
            width='stretch', hide_index=True)
        st.caption(BUYBACK_DASH_KEY)

        st.write("**What was read from the filings** — every tag, found or missing")
        st.dataframe(pd.DataFrame(pre.get("tags", [])), width='stretch', hide_index=True)
        st.caption("A zero in this app is either something the company did not do or a tag this reader "
                   "does not know. If a line you know exists reads fewer years than net income, that is "
                   "a bug worth reporting — the tag name is the whole fix.")

        st.write("**Assumptions used** — paste this if something looks wrong")
        st.code(
            f"{tk}   price {price:,.2f}   shares {shares:,.1f}M   mkt cap ${shares*price/1000:,.2f}B\n"
            f"FILED   revenue FY{_last.fy}        {rev0:,.0f}\n"
            f"FILED   operating margin       {m0:.1%}   (path: {' → '.join(_pct(m) for _, m in _opm_pts[-4:])})\n"
            f"FILED   incremental, window    {_fmt_pct(_w_incr)}   since crossing {_fmt_pct(_post_incr)}   pace {'—' if _pace is None else f'{_pace:+.1%}/yr'}\n"
            f"FILED   gross margin           {_fmt_pct(_gm_latest)}\n"
            f"FILED   runway                 {'no burn' if _rw is None else f'{_rw:.1f}y at {_burn:,.0f}M'}\n"
            f"JUDGE   terminal margin        {terminal:.1%}   (seed: {_t_src})\n"
            f"JUDGE   years to terminal      {int(s0_years)}\n"
            f"FILED   revenue growth         latest {_fmt_pct(_lat_g)}   3y CAGR {_fmt_pct(_cagr3)}\n"
            f"JUDGE   growth through stage 0 {g_rev:.1%}   after {g1:.1%}\n"
            f"JUDGE   tax                    {tax:.0%}\n"
            f"JUDGE   ΔE                     {applied_dE:.1%}   "
            + (f"set by hand (measured {_measured.dE:.1%}, {_fy_range(_prof_fys)})" if _dE_set_by_hand and _measured is not None and _measured.measurable
               else "set by hand (not measurable — share count missing)" if _dE_set_by_hand and _measured is not None
               else "set by hand (nothing to measure)" if _dE_set_by_hand
               else f"measured {_fy_range(_prof_fys)}" + (" (capped)" if dE_was_capped(dE_box) else ""))
            + ", operating basis\n"
            f"ENGINE  stage 0                {int(s0_years)}y at {g0:.2%}   OE seed {OE0:,.0f}\n"
            f"ENGINE  tier {tier_name}   exit {exit_m:g}x   blend {blend:g}   leg {m2_style}\n"
            f"ENGINE  net cash               {net_cash:,.0f}   ({net_cash/shares:,.2f}/share)\n"
            f"IV15                {iv15:,.2f}   P/IV15 {ratio:.2f}x", language="text")


# ══════════════════════════════════════════════════════════════════════
#  REFERENCE
# ══════════════════════════════════════════════════════════════════════

_page_footer()
