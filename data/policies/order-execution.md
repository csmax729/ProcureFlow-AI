# Simulated purchase order execution

Create a simulated purchase order after compliance checks and an authorized approval. The order record includes a purchase request identifier, an order identifier, and the approval evidence. The synthetic service records execution within the project and does not interact with a real supplier.

Retrying an identical submission or decision should return the current record. Reject changed input under an existing request identifier as a conflict. A valid approval replay returns the same order. Use an idempotent order reference so the workflow cannot debit the department budget twice for one purchase.
