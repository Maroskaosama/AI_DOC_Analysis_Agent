# C1 baseline timing study: invoice checks by hand

Measures how long a person takes to check an invoice by hand, and how much they catch. The results go into
section 2 of [`use_case.md`](use_case.md). Run it with 3–5 people. They do not need accounting
experience. Write down each person's background, for example "student" or "works in finance".

## Materials
Sample files are in the project's `test_docs/` folder, next to the repo (not committed).

- Task A: `1_invoice_INV-2041.pdf` and `2_purchase_order_PO-0815.pdf`
- Task B: `1_invoice_INV-2041.pdf` and `5_delivery_receipt_GRN-5531.xlsx`
- A stopwatch (a phone is fine) and one copy of the answer form per person
- Open the files on screen the way the tester normally would. **No calculator rule:** let them use one if they ask, and write down that they did.

## Script (read this to each tester)
> "You work in accounts payable. Before an invoice is paid, you check it against another document.
> Find every difference that would matter for payment: items, quantities, unit prices, amounts, totals.
> Write each difference on the form. Say 'done' when you are finished. There is no time limit, but
> work as you normally would."

## Procedure (per tester)
1. Do not show the answer key. Do not show the AI Doc app before or during the test.
2. Task A: start the stopwatch when the files are open. Stop it when the tester says "done". Record the time to the nearest 10 s.
3. Task B: same procedure.
4. Score each task with the answer key below. A difference counts as found only if the tester names the item and the two values, or clearly what is wrong.
5. Count a **false alarm** for each reported "difference" that is not real.

## Answer key (do not show to testers)

**Task A, invoice INV-2041 vs PO-0815: 3 differences, all caused by one wrong price**

1. A4 paper boxes unit price: invoice 12.50, PO 12.00
2. A4 paper boxes amount: invoice 125.00, PO 120.00 (or, equivalently, subtotal 225.00 vs 220.00)
3. Total: invoice 256.50, PO 250.80 (VAT 31.50 vs 30.80 follows from it; accept it as part of this item)

Everything else matches: supplier, PO reference, staplers 2 × 30.00 and ink 5 × 8.00.

**Task B, invoice INV-2041 vs delivery receipt GRN-5531: 2 differences**

1. Stapler heavy duty quantity: invoiced 2, received 1 (amount 60.00 vs 30.00). The supplier billed for an item that was not delivered.
2. A4 paper boxes unit price: invoice 12.50, receipt 12.00

Not scored: the receipt has no VAT line, so its total (190.00) is naturally lower than the invoice total. A tester who points this out and explains the VAT is correct. A tester who reports "total differs" with no explanation is not counted as finding a difference, and it is not a false alarm either.

## Answer form (one per tester)

Tester code: ________  Background: ______________________  Calculator used?  Y / N

| Task | Start time | Stop time | Time taken (min:s) |
|---|---|---|---|
| A (invoice vs PO) | | | |
| B (invoice vs receipt) | | | |

**Task A: differences you found** (item, value on the invoice, value on the PO)

| Difference |
|---|
| 1. |
| 2. |
| 3. |
| 4. |
| 5. |

**Task B: differences you found** (item, value on the invoice, value on the receipt)

| Difference |
|---|
| 1. |
| 2. |
| 3. |
| 4. |

**Facilitator only:** Task A found ____ / 3  ·  Task B found ____ / 2  ·  False alarms ____

## After the study

- Copy each tester's row into the table in `use_case.md` section 2, using codes T1–T5 and no names.
- Compute the medians for time and items found.
- Keep the paper forms or photos as evidence, but do not commit any personal details.
- Note anything surprising, for example "everyone missed the stapler quantity". It is useful for the eval cases and the RCA write-ups.
