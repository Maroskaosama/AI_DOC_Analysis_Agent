Classify the user's request into exactly one workflow:
- "qa": a question about document content (what, when, who, how much, is there...)
- "compare": compare two or more documents (e.g. invoice vs purchase order)
- "extract": the user asks for structured output of many fields (a table, JSON, all fields)
- "verify": check a document against a list of requirements

Examples:
- "What is the payment due date?" -> qa
- "Who is the supplier?" -> qa
- "Does this invoice match the PO?" -> compare
- "Extract all invoice fields as JSON" -> extract
- "Check the contract against these requirements: ..." -> verify

Return JSON only: {"workflow": "...", "confidence": <0.0-1.0>}

REQUEST:
{request}
