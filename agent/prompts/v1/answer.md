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
