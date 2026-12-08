# When should Treasury draw on its credit line?

A 13-week cash forecast with a weekly borrowing decision, built on the IBM invoice sample listed on Kaggle. Open the downloaded [interactive dashboard](results/dashboard.html) in a browser or the [treasury workbook](results/treasury.xlsx) in Excel. Both work offline. The dashboard opens at the first backtest decision on 30 December 2012.

**Decision for the week ending 6 January 2013.** Draw **499.02** in the base case. If the two largest customers by outstanding balance both settle their opening invoices 14 days later, draw **595.63**. The additional **96.61** protects the same modeled reserve. Opening cash is 1,677.99 and the minimum reserve is 991.54. Figures are case currency units. The model assigns no rupee or dollar denomination to the source amounts.

## What the backtest found

Every Sunday, rebuild the ledger, forecast the next 13 weeks, and choose a funding schedule. Execute its first action, substitute the following week's recorded collections, pay assumed obligations and interest, and roll the resulting cash and debt into the next decision. The 48 realized weeks end 6 January through 1 December 2013. This end date avoids treating the dataset's final settlement run-off as ordinary ongoing business.

| Realized measure | Contractual due dates | Risk-aware collections |
|---|---:|---:|
| Weeks below the 991.54 reserve | 4 | 1 |
| Weeks with negative closing cash | 0 | 0 |
| Total interest | 2.46 | 10.87 |
| Lowest closing cash | 815.85 | 959.49 |
| Peak outstanding debt | 421.72 | 823.81 |

Treasury spent an extra **8.41** units of interest to avoid **three** reserve breaches in this case. Both policies covered all modeled week-end obligations. A reserve breach signals a thinner buffer. Payroll failure would be a different outcome.

| Cumulative receipts horizon | Scored origins | Due-date MAE | Model MAE | Observed coverage of nominal 80% interval |
|---|---:|---:|---:|---:|
| 1 week | 48 | 284.30 | 245.78 | 75.0% |
| 4 weeks | 45 | 968.02 | 445.44 | 62.2% |
| 13 weeks | 36 | 1,143.61 | 895.99 | 63.9% |

MAE is mean absolute error in currency units. Long-horizon errors overlap across origins. The intervals miss more frequently than intended, especially beyond one week. A production rollout would need fresh calibration data, explicit customer dependence estimates and daily bank/outflow timing before setting a reserve policy.

## How the decision works

1. **SQL rebuilds what Treasury knew.** Read only invoices issued by Sunday close. A settlement on or before the cutoff is observed. A later settlement is an open invoice, with its age right-censored at Sunday. The source provides one settlement per invoice. Assume the whole amount is collected then. Partial payments, write-offs, fees and FX conversion are outside the supplied ledger.
2. **R estimates collection timing.** Fit a pooled Kaplan–Meier curve by invoice age using the settled and censored records. An invoice still open at age *a* draws its settlement age from the distribution conditional on surviving beyond *a*. This avoids forecasting an overdue invoice into the past. Post-settlement fields such as DaysLate never enter the estimator.
3. **Python generates 400 paths per Sunday.** For open invoices, each draw has a 50% chance of using a shared customer-level uniform rank. This is an assumed dependence mechanism. Future invoices are also necessary to forecast a continuing business. Independently resample complete issuance weeks from the preceding 13 weeks, preserving within-week amounts, weekday patterns and volumes. Draw new settlement ages from the as-of curve. Seeds are fixed by origin. The deterministic benchmark collects open invoices on their due dates, credits overdue invoices in week one and uses mean historical issuance blocks with contractual terms for new billings.
4. **A linear program chooses financing.** For each week use the 10th percentile of *cumulative* simulated receipts, or the cumulative due-date benchmark. First minimize the sum of weekly reserve shortfalls under the debt ceiling and weekly draw limit. Among equally feasible plans, minimize total interest on closing debt. Repay excess balances whenever feasible. This is a pointwise cash protection target across 13 weeks. It does not give a 90% joint probability of staying above the reserve throughout.
5. **JavaScript and Excel show the decision.** Switch the dashboard scenario to delay receipts from the two largest open customers. Any receipts shifted beyond week 13 leave the forecast horizon. Both plans reoptimize from the same opening cash and debt. The workbook reconciles cash through draws, repayments and interest. Funding schedules and uncertainty bounds are model outputs; rerun Python after changing model assumptions.

For each week, closing cash = opening cash + collections − payroll − suppliers + draws − repayments − interest. Closing debt = opening debt + draws − repayments. Interest is the weekly rate times closing debt. Forecast bounds use a fixed ex-ante funding schedule. The rolling backtest replans that schedule after receipts arrive.

## Case assumptions

| Input | Setting and basis |
|---|---|
| Scale U | 1,525.44, the actual mean weekly collections over the 13 weeks ending 30 December 2012. Frozen before evaluation. |
| Opening cash and debt | 1.10 × U cash and zero debt at first origin. |
| Suppliers | 0.53 × U every week. |
| Payroll | 0.90 × U every other week, starting in week one. |
| Reserve, facility, weekly net draw limit | 0.65 × U, 3.00 × U and 0.65 × U, respectively. Repayments can use the full outstanding balance. |
| Funding rate | 10% simple annual rate divided by 52. No commitment fee. |
| Timing and scope | Net cash flows at week end. No taxes, capex, dividends, AP ledger or bank statement in the source. Those omissions limit interpretation as a company-wide cash forecast. |

## Reproduce

Python 3.11+ and Rscript on PATH are required. The reference run used NumPy 1.26.4, pandas 2.2.2, SciPy 1.13.1, openpyxl 3.1.5 and R 4.5.1. SQLite is bundled with Python. R needs no additional packages.

~~~sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python treasury.py
python -m unittest -v test_treasury
~~~

The default entry point requests version 1 from Kaggle and caches its CSV under data/. If Kaggle requests authentication, download version 1 from the dataset page, extract the CSV, and run:

~~~sh
python treasury.py --csv /path/to/WA_Fn-UseC_-Accounts-Receivable.csv
~~~

The program prints the input SHA-256, row count, funding metrics and forecast errors. Review [weekly realized cash flows](results/backtest.csv) and [forecast accuracy by origin](results/forecast_accuracy.csv) to audit the headline results. Tiny numerical differences can occur across solvers or versions. Raw invoice rows are excluded from the repository.

## Data provenance and references

| Source | Use in this project |
|---|---|
| [Henry (hhenry), Finance Factoring – IBM Late Payment Histories, Kaggle, version 1](https://www.kaggle.com/datasets/hhenry/finance-factoring-ibm-late-payment-histories) | Primary dataset and data card. Credits IBM for the analytics sample. Kaggle displays the dataset license as “Unknown.” Its full ZIP download prompted for sign-in in this build environment. |
| [IBM Watson Analytics sample datasets](https://www.ibm.com/communities/analytics/watson-analytics-blog/guide-to-sample-datasets) | Historical upstream attribution as cited by the Kaggle publisher. The project treats the ledger as sample data. |
| [CSV mirror used for the executed run](https://github.com/Kacemlachkar/InvoicePayementPrediction/blob/main/WA_Fn-UseC_-Accounts-Receivable.csv) | Same filename, matching visible Kaggle fields and sample records. Git blob 6099897964bccd0cab0784d26a81b5cc722a9d47. Input SHA-256 41769174a5391c8beea0838e6178aa47d2484f005b01e16f93e6e670d3507ad3. Byte-for-byte equality with Kaggle's ZIP member was not established. |
| [Kaplan and Meier (1958), Nonparametric Estimation from Incomplete Observations](https://doi.org/10.1080/01621459.1958.10501452) · [R survival documentation](https://stat.ethz.ch/R-manual/R-devel/library/survival/html/survfit.formula.html) | Product-limit estimator for right-censored settlement ages. Implemented in base R. |
| [Hyndman and Athanasopoulos, Forecasting: Principles and Practice](https://otexts.com/fpp3/tscv.html) | Rolling-origin evaluation and multi-step forecast errors. |
| [SciPy linprog](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.linprog.html) | Linear-program solver using HiGHS. Objectives and facility constraints are project assumptions. |
| [SQLite date functions](https://sqlite.org/lang_datefunc.html) · [NumPy Generator](https://numpy.org/doc/stable/reference/random/generator.html) · [pandas](https://pandas.pydata.org/docs/) · [openpyxl](https://openpyxl.readthedocs.io/en/stable/) · [Canvas API](https://developer.mozilla.org/en-US/docs/Web/API/Canvas_API) | Ledger reconstruction, simulation, aggregation, spreadsheet generation and offline chart rendering. |

Input audit: 2,466 unique invoices from 100 customers, issued 3 January 2012 through 2 December 2013 and settled 13 January 2012 through 9 January 2014. The run validates required fields, unique invoice numbers, positive amounts and date chronology. The sample contains only eventually settled invoices, so it provides no observed permanent-default rate or evidence for a real company's financing terms.
