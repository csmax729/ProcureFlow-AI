# Identity and application access

An authenticated principal carries an identity, role, and scopes in the deployed workflow. Validate the token signature, issuer, audience, and expiration before accepting a protected request. Read access and decision access are distinct permissions.

The verified token supplies the principal. A body field supplied by the client cannot prove who issued an approval. A valid approver scope still needs a match with the workflow's assigned approver. Deny expired tokens and route the caller to reauthenticate.
