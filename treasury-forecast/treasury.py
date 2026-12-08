"""Reproduce the forecast, rolling policy comparison and standalone dashboard."""
import argparse
import hashlib
import io
import json
import sqlite3
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linprog
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results"
SLUG = "hhenry/finance-factoring-ibm-late-payment-histories"
FILE = "WA_Fn-UseC_-Accounts-Receivable.csv"
HORIZON, PATHS = 13, 400
W = np.arange(HORIZON)
START = pd.Timestamp("2012-12-30")
END = pd.Timestamp("2013-11-24")
SHOW = START
RATE = .10 / 52
SQL = (ROOT / "snapshot.sql").read_text()


def load(path):
    if path is None:
        path = ROOT / "data" / FILE
        if not path.exists():
            url = f"https://api.kaggle.com/api/v1/datasets/download/{SLUG}?datasetVersionNumber=1"
            with urllib.request.urlopen(url, timeout=60) as response:
                archive = zipfile.ZipFile(io.BytesIO(response.read()))
            raw = archive.read(FILE)
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(raw)
    data = pd.read_csv(path)
    dates = ["InvoiceDate", "DueDate", "SettledDate"]
    cols = ["invoiceNumber", "customerID", "InvoiceAmount", *dates]
    data = data[cols].copy()
    assert not data.isna().any().any() and data.invoiceNumber.is_unique
    for col in dates:
        data[col] = pd.to_datetime(data[col], format="%m/%d/%Y")
    assert (data.InvoiceAmount > 0).all() and (data.SettledDate >= data.InvoiceDate).all()
    assert (data.DueDate >= data.InvoiceDate).all()
    return data, hashlib.sha256(path.read_bytes()).hexdigest()


def sample_receipts(book, cdf, origin):
    """Re-use historical issuance weeks; simulate payment timing conditional on age."""
    rng = np.random.default_rng(2026 + origin.toordinal())
    base = np.zeros((PATHS, HORIZON))
    top = np.zeros_like(base)
    contractual = np.zeros(HORIZON)
    opened = book[book.settled == 0]
    leaders = set(opened.groupby("customer").amount.sum().nlargest(2).index)
    path = np.arange(PATHS)
    def settle(amount, customer, prob, age, issued_in, draws, is_open):
        # Residual survival mass beyond the observed curve remains outside the horizon.
        target = prob + (1-prob) * np.maximum(draws, 1e-12)
        payment_age = np.searchsorted(cdf, target)
        day = np.where(payment_age == len(cdf), 100000, payment_age-age+issued_in)
        week = (day-1)//7
        keep = (week >= 0) & (week < HORIZON)
        np.add.at(base, (path[keep], week[keep]), amount[keep])
        if is_open and customer in leaders:
            np.add.at(top, (path[keep], week[keep]), amount[keep])

    # Customer-level shared ranks induce co-movement among a customer's open invoices.
    ranks = {c: rng.random(PATHS) for c in sorted(opened.customer.unique())}
    for row in opened.itertuples():
        u = np.where(rng.random(PATHS)<.5, ranks[row.customer], rng.random(PATHS))
        settle(np.full(PATHS,row.amount), row.customer, cdf[row.age], row.age, 0, u, True)
        w = max(row.until_due-1,0)//7
        if w < HORIZON:
            contractual[w] += row.amount

    # Resample 13 complete past issuance weeks, including quiet weeks, as whole blocks.
    weeks = [book[(book.age >= j*7) & (book.age < (j+1)*7)] for j in range(13)]
    for w in W:
        chosen = rng.integers(0,13,PATHS)
        for j, block in enumerate(weeks):
            ids = path[chosen == j]
            for row in block.itertuples():
                issue_day = 7*w + 7 - row.age%7
                term = row.until_due + row.age
                due_week = (issue_day+term-1)//7
                if due_week < HORIZON:
                    contractual[due_week] += row.amount/13
                durations = np.searchsorted(cdf, rng.random(len(ids)))
                pay_week = (issue_day+durations-1)//7
                keep = (durations<len(cdf)) & (pay_week<HORIZON)
                np.add.at(base,(ids[keep],pay_week[keep]),row.amount)
    stressed = base-top
    stressed[:,2:] += top[:,:-2]
    return base, stressed, contractual, leaders


def plan(cash, debt, receipts_cumulative, costs, floor, cap, draw_limit):
    """LP on ending debt and weekly floor slacks. First minimize shortfall, then interest."""
    n = len(costs)
    eye = np.eye(n)
    cumulative = np.tril(np.ones((n,n)))
    changes = eye - np.eye(n,k=-1)
    initial = np.zeros(n)
    initial[0] = debt
    # Closing cash = initial cash + cum net flows + change from initial debt - cum interest.
    A = np.block([[RATE*cumulative-eye, -eye], [changes, np.zeros((n,n))]])
    b = np.r_[cash-debt+receipts_cumulative-np.cumsum(costs)-floor, draw_limit+initial]
    bounds = [(0,cap)]*n + [(0,None)]*n
    slack = np.r_[np.zeros(n),np.ones(n)]
    first = linprog(slack,A_ub=A,b_ub=b,bounds=bounds,method="highs")
    if not first.success:
        raise RuntimeError(first.message)
    second = linprog(np.r_[np.ones(n),np.zeros(n)],A_ub=np.vstack([A,slack]),
                     b_ub=np.r_[b,first.fun+1e-7],bounds=bounds,method="highs")
    if not second.success:
        raise RuntimeError(second.message)
    return second.x[:n]


def amounts(data,origin):
    return np.array([data.loc[(data.SettledDate>origin+pd.Timedelta(weeks=int(i))) &
                              (data.SettledDate<=origin+pd.Timedelta(weeks=int(i+1))),
                              "InvoiceAmount"].sum() for i in W])


def run(path):
    data, digest = load(path)
    OUT.mkdir(exist_ok=True)
    db = sqlite3.connect(":memory:")
    sql_data = data.copy()
    for c in ["InvoiceDate","SettledDate","DueDate"]:
        sql_data[c] = sql_data[c].dt.strftime("%Y-%m-%d")
    sql_data.to_sql("invoices",db,index=False)
    history = data[(data.SettledDate<=START)&(data.SettledDate>START-pd.Timedelta(weeks=13))]
    unit = history.InvoiceAmount.sum()/13
    floor,cap,limit = .65*unit, 3*unit, .65*unit
    states = {p:(1.1*unit,0.) for p in ["Due dates","Risk-aware"]}
    logs, scores = [], []
    with tempfile.TemporaryDirectory() as temp:
        bookfile, curvefile = Path(temp)/"book.csv",Path(temp)/"curve.csv"
        for t,origin in enumerate(pd.date_range(START,END,freq="7D")):
            book = pd.read_sql_query(SQL,db,params={"origin":origin.date().isoformat()})
            book.to_csv(bookfile,index=False)
            subprocess.run(["Rscript","--vanilla",str(ROOT/"survival.R"),str(bookfile),str(curvefile)],check=True)
            cdf = pd.read_csv(curvefile).cdf.to_numpy()
            base,stress,due,leaders = sample_receipts(book,cdf,origin)
            payroll = np.where((t+W)%2 == 0,.90*unit,0.)
            suppliers = np.full(HORIZON,.53*unit)
            costs = suppliers+payroll
            actual = amounts(data,origin)
            cum = base.cumsum(axis=1)
            low,high = np.quantile(cum,[.1,.9],axis=0)
            if origin == SHOW:
                snapshot = {"origin":str(origin.date()),"scenarios":{}, "floor":floor,"cap":cap,
                            "limit":limit,"rate":RATE,"paths":PATHS,"leaders":sorted(leaders)}
            for name,receipts in [("Due dates",due.cumsum()),("Risk-aware",low)]:
                cash,debt = states[name]
                schedule = plan(cash,debt,receipts,costs,floor,cap,limit)
                closing = cash+actual[0]-costs[0]+schedule[0]-debt-RATE*schedule[0]
                assert -1e-7<=schedule[0]<=cap+1e-7 and schedule[0]-debt<=limit+1e-6
                logs.append(dict(origin=str(origin.date()),policy=name,opening=cash,receipts=actual[0],
                                 payroll=payroll[0],suppliers=suppliers[0],net_draw=schedule[0]-debt,
                                 interest=RATE*schedule[0],debt=schedule[0],closing=closing,
                                 reserve_gap=max(0.,floor-closing),unfunded=max(0.,-closing)))
                if origin==SHOW and name=="Risk-aware":
                    snapshot.update(opening=cash,debt=debt,payroll=payroll.tolist(),suppliers=suppliers.tolist())
                    for label,paths in [("Base",base),("Two-week delay",stress)]:
                        cumul=paths.cumsum(axis=1)
                        guard=np.quantile(cumul,.10,axis=0)
                        balance=plan(cash,debt,guard,costs,floor,cap,limit)
                        finance=balance-debt-np.cumsum(costs+RATE*balance)+cash
                        snapshot["scenarios"][label]=dict(receipts=paths.mean(axis=0).tolist(),
                            debt=balance.tolist(),expected=(cumul.mean(axis=0)+finance).tolist(),
                            lower=(guard+finance).tolist(),upper=(np.quantile(cumul,.90,axis=0)+finance).tolist())
                states[name] = closing,schedule[0]
            for k in [1,4,13]:
                if origin+pd.Timedelta(weeks=k)<=END+pd.Timedelta(weeks=1):
                    scores.append(dict(origin=str(origin.date()),weeks=k,actual=sum(actual[:k]),
                        model=cum[:,k-1].mean(),baseline=due[:k].sum(),low=low[k-1],high=high[k-1]))
    db.close()
    logs=pd.DataFrame(logs)
    scores=pd.DataFrame(scores)
    logs.to_csv(OUT/"backtest.csv",index=False)
    scores.to_csv(OUT/"forecast_accuracy.csv",index=False)
    metrics=[]
    for policy,g in logs.groupby("policy"):
        metrics.append(dict(policy=policy,weeks=len(g),breaches=int((g.reserve_gap>.01).sum()),
            negative=int((g.closing<-.01).sum()),interest=g.interest.sum(),minimum=g.closing.min(),peak_debt=g.debt.max()))
    snapshot["metrics"]=metrics
    snapshot["unit"]=unit
    html=(ROOT/"dashboard.template.html").read_text().replace("__FORECAST_DATA__",json.dumps(snapshot))
    (OUT/"dashboard.html").write_text(html)
    workbook(snapshot,logs,scores)
    print(json.dumps(dict(rows=len(data),sha256=digest,scale=unit,metrics=metrics),indent=2))
    for k,g in scores.groupby("weeks"):
        print(k,len(g),"MAE model / baseline, coverage",*(round(x,3) for x in
            [(g.model-g.actual).abs().mean(),(g.baseline-g.actual).abs().mean(),g.actual.between(g.low,g.high).mean()]))


def workbook(s,logs,scores):
    wb=Workbook()
    assumptions=wb.active
    assumptions.title="Inputs"
    for key in ["origin","opening","debt","floor","cap","limit","rate","unit"]:
        assumptions.append([key,s[key]])
    for label,sc in s["scenarios"].items():
        ws=wb.create_sheet(label)
        ws.append(["Week ending","Opening","Collections (mean)","Payroll","Suppliers","Opening debt","Closing debt",
                   "Draw","Repayment","Interest","Closing cash","Reserve headroom","P10 cash","P90 cash"])
        for i in range(HORIZON):
            r=i+2
            ws.append([(pd.Timestamp(s["origin"])+pd.Timedelta(weeks=i+1)).date(),
                "=Inputs!B2" if i==0 else f"=K{r-1}",sc["receipts"][i],s["payroll"][i],s["suppliers"][i],
                "=Inputs!B3" if i==0 else f"=G{r-1}",sc["debt"][i],f"=MAX(0,G{r}-F{r})",f"=MAX(0,F{r}-G{r})",
                f"=G{r}*Inputs!$B$7",f"=B{r}+C{r}-D{r}-E{r}+H{r}-I{r}-J{r}",f"=K{r}-Inputs!$B$4",
                sc["lower"][i],sc["upper"][i]])
    for title,df in [("Backtest",logs),("Accuracy",scores)]:
        ws=wb.create_sheet(title)
        ws.append(list(df))
        for row in df.itertuples(index=False,name=None):
            ws.append(row)
    for ws in wb:
        ws.freeze_panes="B2"
        for cell in ws[1]:
            cell.font=Font(color="FFFFFF",bold=True)
            cell.fill=PatternFill("solid",fgColor="193B3A")
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width=max(17,len(str(col[0].value))+3)
            for cell in col[1:]:
                if cell.data_type in ("n","f"):
                    cell.number_format='#,##0.00;[Red](#,##0.00);–'
    assumptions["B7"].number_format="0.0000%"
    wb.save(OUT/"treasury.xlsx")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv",type=Path,help="Local Kaggle CSV; default downloads dataset version 1")
    run(parser.parse_args().csv)
