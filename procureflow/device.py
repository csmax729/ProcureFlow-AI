"""Get a short-lived user access token via the OAuth device authorization grant."""

import argparse
import sys
import time

import httpx


DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


def get_token(issuer: str, client_id: str, scopes: str) -> str:
    discovery = issuer.rstrip("/") + "/.well-known/openid-configuration"
    with httpx.Client(timeout=8) as client:
        metadata = client.get(discovery).raise_for_status().json()
        if metadata["issuer"].rstrip("/") != issuer.rstrip("/"):
            raise ValueError("The discovery issuer differs from the requested issuer.")
        response = client.post(
            metadata["device_authorization_endpoint"], data={"client_id": client_id, "scope": scopes},
        )
        response.raise_for_status()
        grant = response.json()
        print(f"Open {grant['verification_uri']} and enter code {grant['user_code']}.", file=sys.stderr, flush=True)
        expires_at = time.monotonic() + int(grant["expires_in"])
        interval = max(1, int(grant.get("interval", 5)))
        while time.monotonic() + interval < expires_at:
            time.sleep(interval)
            response = client.post(
                metadata["token_endpoint"],
                data={"grant_type": DEVICE_GRANT, "client_id": client_id, "device_code": grant["device_code"]},
            )
            if response.is_success:
                return response.json()["access_token"]
            payload = response.json()
            if payload.get("error") == "slow_down":
                interval += 5
            elif payload.get("error") != "authorization_pending":
                raise ValueError("The authorization server declined this device request.")
    raise ValueError("The device authorization request expired.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issuer", default="http://localhost:8080/realms/procureflow")
    parser.add_argument("--client-id", default="procureflow-ui")
    parser.add_argument("--scope", default="openid profile requests:read requests:submit requests:approve")
    args = parser.parse_args()
    try:
        token = get_token(args.issuer, args.client_id, args.scope)
    except (ValueError, KeyError, httpx.HTTPError):
        print("Could not complete OAuth device authorization. Check the realm URL and client settings.", file=sys.stderr)
        return 1
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
