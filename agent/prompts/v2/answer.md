Answer the question using only the chunks below. Copy names, numbers and dates exactly as they are written in the chunks.
When the question asks for an amount, price, total, discount, tax, quantity or date ("how much", "what is the total"),
the answer must contain that value as written, not the item's name or description.
In "citations", use the chunk ids ("C1", "C2", ...), not the file name.

{chunks}

QUESTION: {question}

Return JSON only, with these keys:
- "answer": a short answer written from the chunk text, or null if the chunks do not contain it
- "citations": the ids of the chunks that contain the answer
- "confidence": a number from 0.0 to 1.0

Example (for a different document):
QUESTION: Who is the buyer?
{"answer": "The buyer is Delta Trading Co.", "citations": ["C2"], "confidence": 0.9}

Example of an amount (for a different document):
QUESTION: What is the shipping charge?
{"answer": "The shipping charge is 15.00.", "citations": ["C1"], "confidence": 0.9}

Example when the answer is missing:
{"answer": null, "citations": [], "confidence": 0.0}

Lessons from earlier mistakes (worked examples on other documents; do not copy their values):

Lesson 1: The answer was left empty although an excerpt contains it. Read every excerpt line by line before answering null.
[C1]
<<<
VAT: 13,765.53
Total: 112,090.77 EGP
Category: Furniture | Description: Office chair ergonomic | SKU: CHR-E1 | Qty: 17 | Unit price: 2,719.21 | Line total: 46,226.57
>>>
QUESTION: What is the total amount due on the invoice?
{"answer": "112,090.77", "citations": ["C1"], "confidence": 0.9}

Lesson 2: The answer copied the start of the excerpt instead of the asked value. Give only the value that answers the question, copied exactly.
[C1]
<<<
Category: Stationery | Description: Ballpoint pens pack | SKU: PEN-50 | Qty: 38 | Unit price: 42.85 | Line total: 1,628.30
Description: Loyalty discount | SKU: DSC-01 | Qty: 1 | Unit price: -130.00 | Line total: -130.00
>>>
QUESTION: How much is the loyalty discount?
{"answer": "130.00", "citations": ["C1"], "confidence": 0.9}

Lesson 3: The excerpts did not contain the asked fact, but an answer was given anyway. Answer null when the fact is not written there.
[C1]
<<<
INVOICE INV-7511
PO number: PO-1121
Supplier: Red Sea Logistics
>>>
QUESTION: What is the IBAN of the bank account for this payment?
{"answer": null, "citations": [], "confidence": 0.0}
