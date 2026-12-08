"""Run the CLI and local API from the repository root."""

import argparse
import asyncio
import json
from uuid import uuid4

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
    intake = commands.add_parser("agent-intake", help="run LLM intake against a synthetic request")
    intake.add_argument("message", help="natural-language purchase request")
    intake.add_argument("--provider", choices=("openai", "ollama", "llamacpp"), default="ollama")
    intake.add_argument("--model", help="provider model ID")
    intake.add_argument("--ollama-url", help="Ollama service URL")
    intake.add_argument("--llamacpp-url", help="llama.cpp OpenAI-compatible API URL")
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

    if args.command == "agent-intake":
        from .agent import AgentRunner, build_model

        model = build_model(
            args.provider,
            model_name=args.model,
            ollama_base_url=args.ollama_url,
            llamacpp_base_url=args.llamacpp_url,
        )
        runner = AgentRunner(model, ProcureFlow())
        result = asyncio.run(runner.begin(uuid4().hex, "employee-demo", args.message))
        print(json.dumps(result, indent=2))
        return int(result["status"] == "blocked")

    with build_server(ProcureFlow(), port=args.port) as server:
        print(f"ProcureFlow AI demo API at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
