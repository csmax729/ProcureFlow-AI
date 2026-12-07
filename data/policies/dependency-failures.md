# Tool failure handling

Treat a transient timeout on a read-only supplier or finance lookup as a dependency failure. Retry within a bounded deadline and escalate when the lookup remains unavailable. Record the tool name, failure type, and attempt count in the workflow evidence.

Apply access-denied and malformed-result handling separately from transient lookup errors. Reject an invalid tool response and block any order when the underlying compliance evidence is unavailable. Use an idempotent request reference when retrying a tool that writes an order.
