"""Run the CLI and local API from the repository root."""

import argparse
import json

from .api import build_server
from .evaluation import SAMPLE_REQUEST, evaluate
from .workflow import ProcureFlow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run a sample request and approve its simulated order")
    commands.add_parser("evaluate", help="run the included deterministic evaluation cases")
    serve = commands.add_parser("serve", help="serve the local demo API on loopback")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.command == "demo":
        workflow = ProcureFlow()
        submitted = workflow.submit(SAMPLE_REQUEST)
        decision = workflow.decide(submitted["request_id"], submitted["approver"], True)
        print(json.dumps({"submitted": submitted, "decision": decision}, indent=2))
        return 0

    if args.command == "evaluate":
        report = evaluate()
        print(json.dumps(report, indent=2))
        return int(report["passed"] != report["cases"])

    with build_server(ProcureFlow(), port=args.port) as server:
        print(f"ProcureFlow AI demo API at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
