# GST Invoice Reader as a product

## Who pays and why

| Customer | Pain | What they get |
| --- | --- | --- |
| Small and mid-size businesses | Staff type bills by hand; ITC lost to mistakes and missing supplier filings | Hours saved each month and ITC at risk shown in rupees |
| CA firms | Monthly GST work for many clients, done in spreadsheets | Faster reconciliation and fewer errors across all clients |
| Accounting software makers | Customers ask for bill scanning | An API they can plug in |

## The pitch in one line

"Upload this month's bills and GSTR-2B, and in two minutes see which bills have mistakes and
how much input tax credit is at risk."

## Competition

GST software suites and accounting packages already offer GSTR-2B reconciliation, and some
offer bill scanning. This product competes on being simple, focused on purchase bills, explaining
every flag in plain language, and running on the customer's own Azure account if they want.
Check current competitors and prices before pitching.

## Pricing ideas to test

| Plan | For | Idea |
| --- | --- | --- |
| Free | Trying it | Up to 25 bills a month |
| Business | One GSTIN | Monthly fee by number of bills |
| CA firm | Many clients | Per client per month |
| Self-hosted | Larger companies | Yearly licence and support |

## Running cost

Text PDFs cost nothing to read. Scans use Azure Document Intelligence and the language model
is used only for fields still missing, so cost grows with the number of scanned or messy bills.
Check current Azure prices for your region.

## Next steps to validate

1. Show the sample demo to 5 CA firms and 5 small business accountants.
2. Ask how many bills they handle a month, how long checking takes, and what they would pay.
3. Ask 2 of them for 20 anonymised real bills and measure accuracy honestly.
