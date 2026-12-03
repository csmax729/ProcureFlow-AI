# ProcureFlow AI

ProcureFlow AI is a portfolio project for procurement and compliance automation. The first release runs a synthetic purchase request through supplier eligibility, department budget checks, human approval, and simulated purchase order creation. Every request carries an audit trail and references the rules applied to it.

## Run locally

Use Python 3.11 or later. The demo uses the Python standard library and synthetic data. Run these commands from the repository root.

```powershell
python -m procureflow demo
python -m procureflow evaluate
python -m unittest discover -s tests -v
```

The demo submits a request for 20 laptops at ₹75,000 per unit, then records a sample approval and prints both states. The ₹15,00,000 total fits the Engineering budget and requires the finance director's approval.

## Try the API

Start the local server in one terminal.

```powershell
python -m procureflow serve
```

In another PowerShell terminal, submit the sample request and review the pending decision.

```powershell
$base = 'http://127.0.0.1:8000'
$request = @{
    request_id = 'laptop-demo-001'
    requester = 'engineer-01'
    department = 'engineering'
    supplier = 'dell'
    item = 'Laptops'
    quantity = 20
    unit_price_inr = 75000
} | ConvertTo-Json

Invoke-RestMethod "$base/requests" -Method Post -ContentType 'application/json' -Body $request
```

Record the demo approver's decision and retrieve the updated audit trail.

```powershell
$decision = @{
    actor = 'finance-director'
    approved = $true
} | ConvertTo-Json

Invoke-RestMethod "$base/requests/laptop-demo-001/decision" -Method Post -ContentType 'application/json' -Body $decision
Invoke-RestMethod "$base/requests/laptop-demo-001"
```

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Check that the service is running |
| `GET /requests` | List requests |
| `POST /requests` | Submit a request for policy checks |
| `GET /requests/{id}` | Read the outcome, policy references, and audit trail |
| `POST /requests/{id}/decision` | Approve or reject as the assigned demo approver |

## What the demo checks

- `dell` and `lenovo` are approved suppliers in the fixture. Other supplier IDs route to escalation.
- Engineering starts with ₹20,00,000 and Operations with ₹7,50,000. The workflow checks funds when a request is submitted and again when an approver accepts it.
- Purchases of ₹5,00,000 or more route to `finance-director`. Smaller purchases route to `engineering-manager` or `operations-manager` according to department. The requester cannot approve their own purchase.
- Resubmitting the same request returns its current record. Reusing the request ID with conflicting details is rejected. Retrying an approval returns the same simulated order and charges the budget only once.

The API uses caller-supplied demo actor labels and stores data in memory until the process exits. Run it locally with synthetic requests.

## Evaluation and roadmap

`python -m procureflow evaluate` runs the repository's deterministic scenarios and prints the measured outcomes. The proposed dashboard thresholds and target dataset size are recorded in the architecture document. [Architecture and evaluation plan](docs/architecture.md)
