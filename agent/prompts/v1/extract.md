Extract the fields of this {kind} from the document text below.

Rules:
- Copy values exactly as written. Numbers without currency symbols or thousands separators (1250.00).
- Dates as YYYY-MM-DD.
- If a field is not in the document, use null. Never guess or calculate a value.
- One entry in "lines" per item row of the document.

Fields:
{fields}

DOCUMENT:
<<<
{document}
>>>

Return JSON only, one object with exactly the fields above.
Example (for a different document):
{"supplier": "Delta Trading Co.", "currency": "USD", "lines": [{"description": "Steel bolts M8", "sku": null, "quantity": 200, "unit_price": 0.35, "line_total": 70.00}], "total": 70.00}
