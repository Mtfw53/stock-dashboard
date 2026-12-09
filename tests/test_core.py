"""Offline checks for the radar and debate logic. Run: venv\\Scripts\\python -m unittest"""

import unittest
from datetime import date
from unittest import mock

import pandas as pd

import api
import debate
import edgar
import radar

FORM4 = """<ownershipDocument>
  <documentType>4</documentType>
  <issuer><issuerCik>0000320193</issuerCik><issuerTradingSymbol>aapl</issuerTradingSymbol></issuer>
  <reportingOwner>
    <reportingOwnerId><rptOwnerName>Cook, Timothy D.</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle></reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-01-05</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts><transactionShares><value>100</value></transactionShares>
        <transactionPricePerShare><value>200.5</value></transactionPricePerShare></transactionAmounts>
    </nonDerivativeTransaction>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-01-05</value></transactionDate>
      <transactionCoding><transactionCode>A</transactionCode></transactionCoding>
      <transactionAmounts><transactionShares><value>5000</value></transactionShares>
        <transactionPricePerShare><value>0</value></transactionPricePerShare></transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>"""


def trade(insider, day, value=100_000, cik=1, role="Director", accession=None):
    return {"accession": accession or f"{insider}-{day}", "cik": cik, "ticker": "XYZ",
            "insider": edgar.normalize_name(insider), "role": role, "code": "P",
            "shares": value / 10, "price": 10.0, "value": value,
            "trade_date": day, "filed_at": day}


class Form4(unittest.TestCase):
    def test_keeps_only_open_market_purchases(self):
        trades = edgar.parse_form4(FORM4, "acc-1", "2026-01-06")
        self.assertEqual(len(trades), 1)
        t = trades[0]
        self.assertEqual((t["ticker"], t["cik"], t["insider"], t["role"]),
                         ("AAPL", 320193, "COOK TIMOTHY D", "CEO"))
        self.assertAlmostEqual(t["value"], 20050)


class Sections(unittest.TestCase):
    def test_skips_table_of_contents_and_cross_references(self):
        text = ("Item 1A. Risk Factors 12\nItem 1B. Unresolved 20\n"
                "Item 1\nBusiness. See Item 1A. Risk Factors for more.\n"
                "Item 1A. Risk Factors\nReal risk one.\nReal risk two, see Item 2 below.\n"
                "Item 1B. Unresolved Staff Comments\nNone.")
        got = edgar.section(text, edgar.RISK_START, edgar.RISK_END)
        self.assertTrue(got.startswith("Item 1A. Risk Factors\nReal risk one"))
        self.assertTrue(got.endswith("see Item 2 below."))


class FactCheck(unittest.TestCase):
    def test_rounded_figures_pass_and_invented_ones_fail(self):
        numbers = {"usd": [391_035_000_000, 136_000_000], "pct": [27.6]}
        checks = debate.fact_check(
            "Revenue of $391B, net margin 27.6%, FCF $0.14 billion, margin to 45%, "
            "cash $12.3 billion, founded 1976.", numbers)
        self.assertEqual({c["text"]: c["verified"] for c in checks},
                         {"$391B": True, "27.6%": True, "$0.14 billion": True,
                          "45%": False, "$12.3 billion": False})

    def test_table_figures_in_millions_count_as_evidence(self):
        numbers = debate._numbers_in("Net sales (in millions) 391,035")
        self.assertTrue(debate.fact_check("$391.0 billion", numbers)[0]["verified"])


class Clusters(unittest.TestCase):
    def setUp(self):
        self.con = radar.connect(":memory:")

    def test_three_insiders_within_window(self):
        radar.save(self.con, [trade("A", "2026-01-01"), trade("B", "2026-01-05"),
                              trade("C", "2026-01-14", role="Chief Financial Officer")])
        found = radar.clusters(self.con)
        self.assertEqual(len(found), 1)
        row = found.iloc[0]
        self.assertEqual((row["insiders"], row["total_value"], bool(row["ceo_cfo"])),
                         (3, 300_000, True))

    def test_amendment_and_spelling_variants_do_not_double_count(self):
        radar.save(self.con, [trade("Smith, John", "2026-01-01"),
                              trade("SMITH JOHN", "2026-01-01", accession="amended-4A"),
                              trade("B", "2026-01-02"), trade("C", "2026-01-03")])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 3)
        self.assertEqual(radar.clusters(self.con).iloc[0]["insiders"], 3)

    def test_outside_window_or_too_small_is_not_a_cluster(self):
        radar.save(self.con, [trade("A", "2026-01-01"), trade("B", "2026-01-05"),
                              trade("C", "2026-01-20")])
        self.assertTrue(radar.clusters(self.con).empty)
        self.assertTrue(radar.clusters(self.con, window_days=30, min_value=1_000_000).empty)

    def test_pure_ten_percent_holders_are_excluded_by_default(self):
        radar.save(self.con, [trade("A", "2026-01-01"), trade("B", "2026-01-02"),
                              trade("Fund LP", "2026-01-03", role="TenPercentOwner"),
                              trade("Fund GP", "2026-01-03", role="Director,TenPercentOwner")])
        self.assertEqual(radar.clusters(self.con).iloc[0]["insiders"], 3)
        self.assertEqual(radar.clusters(self.con, include_funds=True).iloc[0]["insiders"], 4)


class Backtest(unittest.TestCase):
    def test_excess_return_from_next_close(self):
        days = pd.bdate_range("2026-01-01", periods=300)
        prices = pd.DataFrame({"XYZ": [10.0] * 300, "SPY": [100.0] * 300}, index=days)
        prices.loc[days[1]:, "XYZ"] = 20.0   # stock doubles the day after the signal...
        prices.loc[days[1]:, "SPY"] = 100.0
        prices.loc[days[30]:, "SPY"] = 110.0  # ...and SPY gains 10% later
        found = pd.DataFrame({"ticker": ["XYZ"], "signal_date": [days[0].strftime("%Y-%m-%d")]})
        out = radar.forward_returns(found, prices).iloc[0]
        # Entry is the close AFTER the signal (20), so the jump itself isn't captured.
        self.assertAlmostEqual(out["ret_90d"], 0.0)
        self.assertAlmostEqual(out["excess_90d"], -10.0)


class Prices(unittest.TestCase):
    def test_crypto_detection(self):
        self.assertTrue(api.is_crypto("BTC-USD"))
        self.assertTrue(api.is_crypto("ETH-USDT"))
        self.assertFalse(api.is_crypto("AAPL"))
        self.assertFalse(api.is_crypto("BRK-B"))

    def fake_get(self, body):
        response = mock.Mock(ok=True)
        response.json.return_value = body
        return mock.patch.object(api._session, "get", return_value=response)

    def test_tiingo_stock(self):
        rows = [{"date": "2026-12-07T00:00:00.000Z", "open": 1, "high": 2, "low": 0.5,
                 "close": 1.5, "volume": 100, "adjClose": 1.4}]
        with self.fake_get(rows) as get:
            frame = api.get_prices_tiingo("BRK.B", date(2026, 12, 1), date(2026, 12, 8), "t")
        self.assertIn("/daily/BRK-B/prices", get.call_args.args[0])
        self.assertEqual(list(frame.columns), ["open", "high", "low", "close", "volume"])
        self.assertEqual(frame.index[0], pd.Timestamp("2026-12-07"))

    def test_tiingo_crypto(self):
        body = [{"ticker": "btcusd", "priceData": [
            {"date": "2026-12-07T00:00:00+00:00", "open": 46400, "high": 48700,
             "low": 45800, "close": 47400, "volume": 12.5}]}]
        with self.fake_get(body) as get:
            frame = api.get_prices_tiingo("BTC-USD", date(2026, 12, 1), date(2026, 12, 8), "t")
        self.assertEqual(get.call_args.kwargs["params"]["tickers"], "btcusd")
        self.assertEqual(frame["close"].iloc[0], 47400)

    def test_tiingo_failure_is_empty(self):
        with mock.patch.object(api._session, "get", side_effect=api.requests.ConnectionError):
            self.assertTrue(api.get_prices_tiingo("AAPL", date(2026, 1, 1), date(2026, 2, 1), "t").empty)


if __name__ == "__main__":
    unittest.main()
