"""`switchyard serve` runs the gateway; `switchyard check` validates a config file."""

from __future__ import annotations

import argparse
import os
import sys

from pydantic import ValidationError

from switchyard.config import load_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="switchyard")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the gateway")
    serve.add_argument("--config", default="switchyard.yaml")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    check = sub.add_parser("check", help="validate a config file and print its routes")
    check.add_argument("--config", default="switchyard.yaml")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except (OSError, ValidationError) as exc:
        print(f"switchyard: invalid config {args.config}: {exc}", file=sys.stderr)
        return 2

    if args.command == "check":
        for name, route in sorted(config.routes.items()):
            chain = " -> ".join(t.key for t in route.targets)
            print(f"{name}: {chain}")
        if config.auto:
            print(f"auto: {config.auto.simple} | {config.auto.complex} at {config.auto.threshold}")
        return 0

    import uvicorn

    os.environ["SWITCHYARD_CONFIG"] = args.config
    uvicorn.run("switchyard.app:app_from_env", factory=True, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
