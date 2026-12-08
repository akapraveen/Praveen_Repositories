import sqlite3
import unittest

import numpy as np
import pandas as pd

from treasury import OUT, RATE, SQL, plan


class TreasuryChecks(unittest.TestCase):
    def test_future_information_is_masked(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE invoices(customerID,InvoiceAmount,InvoiceDate,DueDate,SettledDate,invoiceNumber)")
        db.executemany("INSERT INTO invoices VALUES (?,?,?,?,?,?)", [
            ("A", 60, "2013-01-06", "2013-02-05", "2013-02-01", 1),
            ("B", 80, "2013-01-15", "2013-02-14", "2013-03-15", 2)])
        params = {"origin": "2013-01-13"}
        first = db.execute(SQL, params).fetchall()
        db.execute("UPDATE invoices SET SettledDate='2013-04-01' WHERE invoiceNumber=1")
        self.assertEqual(first, db.execute(SQL, params).fetchall())
        self.assertEqual(first, [("A",60,7,23,7,0)])
        db.close()

    def test_future_payroll_requires_early_draw(self):
        debt = plan(0.,0.,np.zeros(2),np.array([0.,150.]),0.,200.,100.)
        self.assertGreater(debt[0],50.)
        self.assertAlmostEqual(debt[1]-debt[0],100.,places=5)
        self.assertAlmostEqual(debt[-1]-RATE*sum(debt)-150.,0.,places=5)

    def test_infeasible_payroll_respects_facility(self):
        debt = plan(0.,0.,np.zeros(1),np.array([500.]),10.,80.,100.)
        self.assertAlmostEqual(debt[0],80.,places=5)

    def test_reconcile_backtest(self):
        df = pd.read_csv(OUT / "backtest.csv")
        for _,g in df.groupby("policy"):
            np.testing.assert_allclose(g.closing, g.opening+g.receipts-g.payroll-g.suppliers+g.net_draw-g.interest)
            np.testing.assert_allclose(g.opening.iloc[1:],g.closing.iloc[:-1])
            np.testing.assert_allclose(g.debt, np.cumsum(g.net_draw),atol=1e-8)
            self.assertEqual(len(g),48)
