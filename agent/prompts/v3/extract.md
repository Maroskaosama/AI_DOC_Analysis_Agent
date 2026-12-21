Extract the fields of this {kind} from the document text below.

Rules:
- Copy values exactly as written. Numbers without currency symbols or thousands separators (1250.00).
- Dates as YYYY-MM-DD.
- If a field is not in the document, use null. Never guess or calculate a value.
- One entry in "lines" per item row of the document. A discount or credit row is a line with a negative
  unit_price and line_total (-100.00). "discount" is only for a discount printed below the subtotal and not as a row
  (a positive number); if the discount is a row, leave "discount" null so it is not counted twice.
- "supplier" is the company that issued the document and is paid (the seller: letterhead, "From", "Vendor").
  "buyer" is the party it is addressed to ("Bill to", "Customer", "Ship to", the name and address block it is sent to).
  If the document does not name the seller, "supplier" is null: never put the customer's name in "supplier".

Fields:
{fields}

DOCUMENT:
<<<
{document}
>>>

Return JSON only, one object with exactly the fields above.
Example (for a different document):
{"supplier": "Delta Trading Co.", "currency": "USD", "lines": [{"description": "Steel bolts M8", "sku": null, "quantity": 200, "unit_price": 0.35, "line_total": 70.00}], "total": 70.00}
