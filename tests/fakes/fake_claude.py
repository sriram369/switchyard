"""Signs its thinking like the newer Claude models, and refuses thinking that comes back in another
conversation. See ADR 0008 and
https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks.md"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from aiohttp import web

FORMAT = "anthropic-claude-v1"


def said(content: str | None = None, *calls: dict[str, Any], thoughts: int = 1) -> dict[str, Any]:
    return {"content": content, "calls": list(calls), "thoughts": thoughts}


def call(name: str, call_id: str, **args: Any) -> dict[str, Any]:
    function = {"name": name, "arguments": json.dumps(args)}
    return {"id": call_id, "type": "function", "function": function}


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _bare(value: Any) -> Any:
    """Cache marks and the thinking itself are not part of what a signature covers."""
    if isinstance(value, dict):
        skip = ("cache_control", "reasoning", "reasoning_details")
        return {k: _bare(v) for k, v in value.items() if k not in skip and v is not None}
    return [_bare(v) for v in value] if isinstance(value, list) else value


class FakeClaude:
    def __init__(self) -> None:
        self.answers: list[dict[str, Any] | int] = []  # An int is an HTTP error.
        self.requests: list[dict[str, Any]] = []
        self.refused = 0
        self.url = ""

    def script(self, *answers: dict[str, Any] | int) -> None:
        self.answers.extend(answers)

    def usage(self, body: dict[str, Any]) -> dict[str, Any]:
        return {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}

    def format(self, model: str) -> str:
        return FORMAT

    def thought_size(self, model: str) -> int:
        """How many bytes of encrypted thinking come with a block."""
        return 0

    @staticmethod
    def _signature(
        body: dict[str, Any], before: int, message: dict[str, Any], number: int, previous: str
    ) -> str:
        """Covers the tools, every earlier message and the thinking block before it. A second block
        in one message was written after that message's first text or call."""
        prefix = _bare([body.get("tools"), body["messages"][:before]])
        if number:
            own = _bare(message)
            prefix.append([own.get("content"), (own.get("tool_calls") or [])[:number]])
        return f"{body['model']}/{_hash(prefix)}/{_hash(previous)}"

    def _is_valid(self, body: dict[str, Any]) -> bool:
        previous: str | None = None
        for position, message in enumerate(body["messages"]):
            for number, block in enumerate(message.get("reasoning_details") or []):
                if block.get("format") != FORMAT:
                    continue
                model, prefix, link = block["signature"].rsplit("/", 2)
                right = self._signature(body, position, message, number, previous or "")
                # Another model's block is dropped without an error.
                if model == body["model"]:
                    _, right_prefix, right_link = right.rsplit("/", 2)
                    # The oldest blocks may be left out, so the first one has nothing before it.
                    if prefix != right_prefix or (previous is not None and link != right_link):
                        return False
                previous = block["signature"]
        return True

    async def handle(self, request: web.Request) -> web.StreamResponse:
        body = await request.json()
        self.requests.append(body)
        if not self._is_valid(body):
            self.refused += 1
            message = "messages: The block is bound to a different conversation."
            return web.json_response({"error": {"message": message, "code": 400}}, status=400)
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            return web.json_response({"error": {"message": "no"}}, status=answer)
        message = {"role": "assistant", "content": answer["content"]}
        if answer["calls"]:
            message["tool_calls"] = answer["calls"]
        sent = [
            d["signature"]
            for m in body["messages"]
            for d in m.get("reasoning_details") or []
            if d.get("format") == FORMAT
        ]
        previous = sent[-1] if sent else ""
        blocks = []
        for number in range(answer["thoughts"]):
            place = len(body["messages"])
            previous = self._signature(body, place, message, number, previous)
            text = f"Thought {len(self.requests)}.{number}"
            block = {"type": "reasoning.text", "text": text, "signature": previous}
            block |= {"data": "x" * self.thought_size(body["model"])}
            blocks.append({**block, "format": self.format(body["model"]), "index": number})
        if blocks:
            message["reasoning"] = "".join(b["text"] for b in blocks)
            message["reasoning_details"] = blocks
        ending = "tool_calls" if answer["calls"] else "stop"
        choice = {"index": 0, "message": message, "finish_reason": ending}
        usage = self.usage(body)
        about = {"id": f"gen-{len(self.requests)}", "model": body["model"]}
        if not body.get("stream"):
            whole = {**about, "object": "chat.completion", "choices": [choice], "usage": usage}
            return web.json_response(whole)
        return await self._stream(request, about, message, ending, usage)

    @staticmethod
    async def _stream(
        request: web.Request,
        about: dict[str, Any],
        message: dict[str, Any],
        ending: str,
        usage: dict[str, Any],
    ) -> web.StreamResponse:
        response = web.StreamResponse(headers={"content-type": "text/event-stream"})
        await response.prepare(request)

        async def send(delta: dict[str, Any], finish: str | None = None, **more: Any) -> None:
            choices = [{"index": 0, "delta": delta, "finish_reason": finish}]
            chunk = {**about, "object": "chat.completion.chunk", "choices": choices, **more}
            await response.write(f"data: {json.dumps(chunk)}\n\n".encode())

        for block in message.get("reasoning_details") or []:
            same = {k: block[k] for k in ("type", "format", "index")}
            words = block["text"].partition(" ")
            for text in (words[0], words[1] + words[2]):
                await send({"reasoning": text, "reasoning_details": [{**same, "text": text}]})
            await send({"reasoning_details": [{**same, "signature": block["signature"]}]})
        if message["content"] is not None:
            half = len(message["content"]) // 2
            for piece in (message["content"][:half], message["content"][half:]):
                await send({"content": piece})
        for number, made in enumerate(message.get("tool_calls") or []):
            await send({"tool_calls": [{"index": number, **made}]})
        await send({}, ending)
        await send({}, choices=[], usage=usage)
        await response.write(b"data: [DONE]\n\n")
        return response
