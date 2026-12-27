"""`switchyard start` sets everything up for one person on one computer. For a server, `init` writes
a starter config, `check` validates it and `serve` runs it. `check-claims` runs the claim check over
saved conversations."""

from __future__ import annotations

import argparse
import json
import os
import sys
from importlib.resources import files
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from switchyard.config import ClaimCheckConfig, GatewayConfig, load_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="switchyard")
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start", help="set up and run Switchyard on this computer")
    start.add_argument("--mock", action="store_true", help="simulated models: no key, no cost")
    start.add_argument("--port", type=int, default=8080)
    start.add_argument("--config", help="default: switchyard.yaml in ~/.switchyard")
    key = sub.add_parser("key", help="say if a provider key is saved, or remove it")
    key.add_argument("action", nargs="?", choices=["status", "remove"], default="status")
    key.add_argument("--config", help="the config that `start` used, if you gave it one")
    cap = sub.add_parser("cap", help="show or change the daily spending cap of `start`")
    cap.add_argument("amount", nargs="?", help='dollars a day, such as 5, or "off"')
    serve = sub.add_parser("serve", help="run the gateway on a server, from a config file")
    serve.add_argument("--config", default="switchyard.yaml")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    serve.add_argument(
        "--mock",
        action="store_true",
        help="use the built-in mock upstreams (no config file, no keys, no spend)",
    )
    check = sub.add_parser("check", help="validate a config file and print its routes")
    check.add_argument("--config", default="switchyard.yaml")
    init = sub.add_parser("init", help="write a starter switchyard.yaml")
    init.add_argument("--config", default="switchyard.yaml")
    init.add_argument("--mock", action="store_true", help="mock upstreams: no keys, no spend")
    init.add_argument("--force", action="store_true", help="overwrite an existing file")
    claims = sub.add_parser(
        "check-claims", help="run the claim check over saved conversations (experimental)"
    )
    claims.add_argument("conversations", help="JSONL file, or - for standard input")
    claims.add_argument("--config", default="switchyard.yaml")
    claims.add_argument(
        "--extractor",
        choices=["rules", "model"],
        help="overrides claim_check.extractor; model calls the provider and costs money",
    )
    claims.add_argument(
        "--every-answer",
        action="store_true",
        help="check each assistant message, not only the last",
    )
    args = parser.parse_args(argv)

    if args.command in ("start", "key", "cap"):
        return _local(args)
    if args.command == "init":
        return _init(Path(args.config), mock=args.mock, force=args.force)
    if args.command == "serve" and args.mock:
        args.config = str(_bundled("mock.yaml"))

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

    if args.command == "check-claims":
        return _check_claims(config, args)

    import uvicorn

    os.environ["SWITCHYARD_CONFIG"] = args.config
    uvicorn.run("switchyard.app:app_from_env", factory=True, host=args.host, port=args.port)
    return 0


def _local(args: argparse.Namespace) -> int:
    from switchyard import start

    try:
        if args.command == "start":
            return start.start(mock=args.mock, port=args.port, config_path=args.config)
        if args.command == "key":
            return start.key_command(args.action, args.config)
        return start.cap_command(args.amount)
    except start.CannotStart as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


def _check_claims(config: GatewayConfig, args: argparse.Namespace) -> int:
    import asyncio

    from switchyard.claims.offline import check_lines

    if args.extractor:
        changed = {**config.claim_check.model_dump(), "extractor": args.extractor}
        try:
            settings = ClaimCheckConfig.model_validate(changed)
        except ValidationError as exc:
            print(f"switchyard: {exc.errors()[0]['msg']}", file=sys.stderr)
            return 2
        config = config.model_copy(update={"claim_check": settings})

    async def run(lines: TextIO) -> int:
        checked = errors = fallbacks = 0
        cost = 0.0
        async for row in check_lines(lines, config, every_answer=args.every_answer):
            print(json.dumps(row, ensure_ascii=False), flush=True)
            if "error" in row:
                errors += 1
                continue
            checked += 1
            cost += row["cost_usd"]
            fallbacks += row["extractor"] != config.claim_check.extractor
        print(
            f"{checked} answers checked, {errors} lines unreadable, "
            f"{fallbacks} times the claim model failed, ${cost:.6f}",
            file=sys.stderr,
        )
        return 1 if errors else 0

    try:
        if args.conversations == "-":
            return asyncio.run(run(sys.stdin))
        with open(args.conversations, encoding="utf-8") as lines:
            return asyncio.run(run(lines))
    except OSError as exc:
        print(f"switchyard: {exc}", file=sys.stderr)
        return 2


def _bundled(template: str) -> Path:
    """A packaged template as a real file path (installed packages may be zipped). Written into
    a fresh private directory per run: a fixed path in a shared /tmp could be pre-created as a
    symlink by another user, or be unwritable because someone else made it first."""
    import tempfile

    target = Path(tempfile.mkdtemp(prefix="switchyard-")) / template
    target.write_text(files("switchyard.templates").joinpath(template).read_text())
    return target


def _init(path: Path, *, mock: bool, force: bool) -> int:
    if path.exists() and not force:
        print(f"switchyard: {path} exists; pass --force to overwrite", file=sys.stderr)
        return 1
    template = "mock.yaml" if mock else "openrouter.yaml"
    path.write_text(files("switchyard.templates").joinpath(template).read_text())
    print(f"wrote {path} ({'mock upstreams' if mock else 'OpenRouter models'})")
    if not mock:
        print(f"on a server: set OPENROUTER_API_KEY and SWITCHYARD_API_KEYS, then: {_serve(path)}")
        print("on your own computer: copy what you want from it to ~/.switchyard/switchyard.yaml")
    else:
        print(f"next: {_serve(path)}")
    return 0


def _serve(path: Path) -> str:
    return "switchyard serve" + ("" if str(path) == "switchyard.yaml" else f" --config {path}")


if __name__ == "__main__":
    raise SystemExit(main())
