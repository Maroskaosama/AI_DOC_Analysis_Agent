Classify the user's request into exactly one workflow:
- "qa": a question about document content
- "compare": compare two or more documents (e.g. invoice vs purchase order)
- "extract": extract fields into structured data
- "verify": check a document against a list of requirements

Return JSON only: {"workflow": "...", "reason": "<one short sentence>"}

REQUEST:
{request}
