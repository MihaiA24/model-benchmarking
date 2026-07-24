from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import Self
from urllib.parse import urlsplit

from model_benchmark.declarations.provider_routes import (
    ProviderProtocol,
    provider_protocol_spec,
)

DRY_LAUNCH_ENV = "MODEL_BENCHMARK_DRY_LAUNCH"
DRY_LAUNCH_TOOL_SMOKE_ENV = "MODEL_BENCHMARK_DRY_LAUNCH_TOOL_SMOKE"
DRY_LAUNCH_API_KEY = "functional-v1-dry-launch-local-provider"
DRY_LAUNCH_RESPONSE = (
    "Dry-launch lifecycle qualification only. Finish now without modifying files."
)
HERMES_TOOL_SMOKE_MARKER = "model-benchmark tool smoke"
HERMES_TOOL_SMOKE_COMMAND = (
    "cd /workspace/repository && test -r sales_by_genre.py && "
    "echo '# model-benchmark tool smoke' >> sales_by_genre.py && "
    "python3 -c 'compile(open(\"sales_by_genre.py\").read(), "
    "\"sales_by_genre.py\", \"exec\")'"
)


class DryLaunchProviderError(ValueError):
    """The deterministic local provider could not be configured safely."""


class DryLaunchProvider:
    """Loopback-only provider-protocol responder for no-spend qualification."""

    def __init__(
        self,
        *,
        model: str,
        route_prefix: str,
        protocol: ProviderProtocol = ProviderProtocol.OPENAI_CHAT_COMPLETIONS,
        tool_smoke: bool = False,
    ) -> None:
        if not model or any(ord(character) < 32 for character in model):
            raise DryLaunchProviderError("model must be non-empty control-free text")
        if route_prefix in {"", "/"}:
            route_prefix = ""
        elif not route_prefix.startswith("/") or route_prefix.endswith("/"):
            raise DryLaunchProviderError(
                "route prefix must be absolute without a trailing slash"
            )
        self.model = model
        self.protocol = protocol
        self.protocol_spec = provider_protocol_spec(protocol)
        self.route_prefix = route_prefix
        self.tool_smoke = tool_smoke
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise DryLaunchProviderError("local provider has not started")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}{self.route_prefix}"

    def __enter__(self) -> Self:
        if self._server is not None:
            raise DryLaunchProviderError("local provider is already running")
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format: str, *_arguments: object) -> None:
                return

            def do_POST(self) -> None:
                spec = provider.protocol_spec
                expected_path = provider.route_prefix + spec.endpoint_path
                if urlsplit(self.path).path != expected_path:
                    self._error(404, "undeclared-provider-path")
                    return
                expected_credential = spec.credential_prefix + DRY_LAUNCH_API_KEY
                if self.headers.get(spec.credential_header) != expected_credential:
                    self._error(401, "provider-authentication-failed")
                    return
                if any(
                    self.headers.get(name) != value
                    for name, value in spec.required_headers.items()
                ):
                    self._error(400, "provider-header-mismatch")
                    return
                try:
                    length = int(self.headers.get("Content-Length", ""))
                    request = json.loads(self.rfile.read(length).decode("utf-8"))
                except (UnicodeError, ValueError, json.JSONDecodeError):
                    self._error(400, "invalid-request-json")
                    return
                if (
                    not isinstance(request, dict)
                    or request.get("model") != provider.model
                ):
                    self._error(400, "model-mismatch")
                    return
                anthropic = provider.protocol is ProviderProtocol.ANTHROPIC_MESSAGES
                response_content = (
                    _raw_api_response_content(request) or DRY_LAUNCH_RESPONSE
                )
                tool_smoke_action = (
                    _hermes_tool_smoke_action(request)
                    if provider.tool_smoke
                    else None
                )
                if request.get("stream") is True:
                    content_type = "text/event-stream"
                    if tool_smoke_action == "invoke":
                        body = (
                            _anthropic_tool_stream_response(provider.model)
                            if anthropic
                            else _tool_stream_response(provider.model)
                        )
                    else:
                        body = (
                            _anthropic_stream_response(provider.model)
                            if anthropic
                            else _stream_response(provider.model)
                        )
                else:
                    content_type = "application/json"
                    if tool_smoke_action == "invoke":
                        body = (
                            _anthropic_tool_json_response(provider.model)
                            if anthropic
                            else _tool_json_response(provider.model)
                        )
                    else:
                        body = (
                            _anthropic_json_response(
                                provider.model, content=response_content
                            )
                            if anthropic
                            else _json_response(
                                provider.model, content=response_content
                            )
                        )
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

            def _error(self, status: int, code: str) -> None:
                body = json.dumps(
                    {
                        "error": {
                            "code": code,
                            "message": code,
                            "type": "invalid_request_error",
                        }
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="functional-v1-dry-launch-provider",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(timeout=5)


def _usage() -> dict[str, int]:
    return {"completion_tokens": 1, "prompt_tokens": 1, "total_tokens": 2}


def _anthropic_usage(*, output_tokens: int) -> dict[str, int]:
    return {
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "input_tokens": 1,
        "output_tokens": output_tokens,
    }


def _raw_api_response_content(request: dict[str, object]) -> str | None:
    messages = request.get("messages")
    if not isinstance(messages, list) or not messages:
        return None
    system = request.get("system")
    if not isinstance(system, str):
        first = messages[0]
        system = (
            first.get("content")
            if isinstance(first, dict) and first.get("role") == "system"
            else None
        )
    if not isinstance(system, str) or not system.startswith(
        "The final user message contains the exact current target file"
    ):
        return None
    final = messages[-1]
    if (
        not isinstance(final, dict)
        or final.get("role") != "user"
        or not isinstance(final.get("content"), str)
    ):
        return None
    try:
        target = json.loads(final["content"])
    except json.JSONDecodeError:
        return None
    if (
        not isinstance(target, dict)
        or set(target) != {"content", "path"}
        or not isinstance(target["content"], str)
        or not isinstance(target["path"], str)
    ):
        return None
    return json.dumps(
        {"content": target["content"] + "\n", "path": target["path"]},
        sort_keys=True,
        separators=(",", ":"),
    )


def _hermes_tool_smoke_action(request: dict[str, object]) -> str | None:
    tools = request.get("tools")
    if not isinstance(tools, list) or not any(
        isinstance(tool, dict)
        and (
            tool.get("name") == "terminal"
            or (
                isinstance(tool.get("function"), dict)
                and tool["function"].get("name") == "terminal"
            )
        )
        for tool in tools
    ):
        return None
    messages = request.get("messages")
    if not isinstance(messages, list):
        return None
    for message in messages:
        if not isinstance(message, dict):
            continue
        if message.get("role") == "tool":
            return "finish"
        content = message.get("content")
        if isinstance(content, list) and any(
            isinstance(block, dict) and block.get("type") == "tool_result"
            for block in content
        ):
            return "finish"
    return "invoke"


def _tool_json_response(model: str) -> bytes:
    value = {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "index": 0,
                "message": {
                    "content": None,
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "function": {
                                "arguments": json.dumps(
                                    {"command": HERMES_TOOL_SMOKE_COMMAND},
                                    sort_keys=True,
                                    separators=(",", ":"),
                                ),
                                "name": "terminal",
                            },
                            "id": "call_functional_v1_smoke",
                            "type": "function",
                        }
                    ],
                },
            }
        ],
        "created": 0,
        "id": "functional-v1-tool-smoke",
        "model": model,
        "object": "chat.completion",
        "usage": _usage(),
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _tool_stream_response(model: str) -> bytes:
    first = {
        "choices": [
            {
                "delta": {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "function": {
                                "arguments": json.dumps(
                                    {"command": HERMES_TOOL_SMOKE_COMMAND},
                                    sort_keys=True,
                                    separators=(",", ":"),
                                ),
                                "name": "terminal",
                            },
                            "id": "call_functional_v1_smoke",
                            "index": 0,
                            "type": "function",
                        }
                    ],
                },
                "finish_reason": None,
                "index": 0,
            }
        ],
        "created": 0,
        "id": "functional-v1-tool-smoke",
        "model": model,
        "object": "chat.completion.chunk",
    }
    final = {
        "choices": [{"delta": {}, "finish_reason": "tool_calls", "index": 0}],
        "created": 0,
        "id": "functional-v1-tool-smoke",
        "model": model,
        "object": "chat.completion.chunk",
        "usage": _usage(),
    }
    events = [
        "data: " + json.dumps(first, sort_keys=True, separators=(",", ":")),
        "data: " + json.dumps(final, sort_keys=True, separators=(",", ":")),
        "data: [DONE]",
    ]
    return ("\n\n".join(events) + "\n\n").encode("utf-8")

def _anthropic_tool_json_response(model: str) -> bytes:
    value = {
        "content": [
            {
                "id": "toolu_functional_v1_smoke",
                "input": {"command": HERMES_TOOL_SMOKE_COMMAND},
                "name": "terminal",
                "type": "tool_use",
            }
        ],
        "id": "msg_functional_v1_tool_smoke",
        "model": model,
        "role": "assistant",
        "stop_reason": "tool_use",
        "stop_sequence": None,
        "type": "message",
        "usage": _anthropic_usage(output_tokens=1),
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _anthropic_tool_stream_response(model: str) -> bytes:
    arguments = json.dumps(
        {"command": HERMES_TOOL_SMOKE_COMMAND},
        sort_keys=True,
        separators=(",", ":"),
    )
    events: list[tuple[str, dict[str, object]]] = [
        (
            "message_start",
            {
                "message": {
                    "content": [],
                    "id": "msg_functional_v1_tool_smoke",
                    "model": model,
                    "role": "assistant",
                    "stop_reason": None,
                    "stop_sequence": None,
                    "type": "message",
                    "usage": _anthropic_usage(output_tokens=0),
                },
                "type": "message_start",
            },
        ),
        (
            "content_block_start",
            {
                "content_block": {
                    "id": "toolu_functional_v1_smoke",
                    "input": {},
                    "name": "terminal",
                    "type": "tool_use",
                },
                "index": 0,
                "type": "content_block_start",
            },
        ),
        (
            "content_block_delta",
            {
                "delta": {
                    "partial_json": arguments,
                    "type": "input_json_delta",
                },
                "index": 0,
                "type": "content_block_delta",
            },
        ),
        (
            "content_block_stop",
            {"index": 0, "type": "content_block_stop"},
        ),
        (
            "message_delta",
            {
                "delta": {"stop_reason": "tool_use", "stop_sequence": None},
                "type": "message_delta",
                "usage": {"output_tokens": 1},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    payloads = [
        f"event: {event}\ndata: "
        + json.dumps(value, sort_keys=True, separators=(",", ":"))
        for event, value in events
    ]
    return ("\n\n".join(payloads) + "\n\n").encode("utf-8")


def _anthropic_json_response(
    model: str, *, content: str = DRY_LAUNCH_RESPONSE
) -> bytes:
    value = {
        "content": [{"text": content, "type": "text"}],
        "id": "msg_functional_v1_dry_launch",
        "model": model,
        "role": "assistant",
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "type": "message",
        "usage": _anthropic_usage(output_tokens=1),
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _anthropic_stream_response(model: str) -> bytes:
    events: list[tuple[str, dict[str, object]]] = [
        (
            "message_start",
            {
                "message": {
                    "content": [],
                    "id": "msg_functional_v1_dry_launch",
                    "model": model,
                    "role": "assistant",
                    "stop_reason": None,
                    "stop_sequence": None,
                    "type": "message",
                    "usage": _anthropic_usage(output_tokens=0),
                },
                "type": "message_start",
            },
        ),
        (
            "content_block_start",
            {
                "content_block": {"text": "", "type": "text"},
                "index": 0,
                "type": "content_block_start",
            },
        ),
        (
            "content_block_delta",
            {
                "delta": {"text": DRY_LAUNCH_RESPONSE, "type": "text_delta"},
                "index": 0,
                "type": "content_block_delta",
            },
        ),
        (
            "content_block_stop",
            {"index": 0, "type": "content_block_stop"},
        ),
        (
            "message_delta",
            {
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "type": "message_delta",
                "usage": {"output_tokens": 1},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    payloads = [
        f"event: {event}\ndata: "
        + json.dumps(value, sort_keys=True, separators=(",", ":"))
        for event, value in events
    ]
    return ("\n\n".join(payloads) + "\n\n").encode("utf-8")


def _json_response(model: str, *, content: str = DRY_LAUNCH_RESPONSE) -> bytes:
    value = {
        "choices": [
            {
                "finish_reason": "stop",
                "index": 0,
                "message": {"content": content, "role": "assistant"},
            }
        ],
        "created": 0,
        "id": "functional-v1-dry-launch",
        "model": model,
        "object": "chat.completion",
        "usage": _usage(),
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _stream_response(model: str) -> bytes:
    first = {
        "choices": [
            {
                "delta": {"content": DRY_LAUNCH_RESPONSE, "role": "assistant"},
                "finish_reason": None,
                "index": 0,
            }
        ],
        "created": 0,
        "id": "functional-v1-dry-launch",
        "model": model,
        "object": "chat.completion.chunk",
    }
    final = {
        "choices": [{"delta": {}, "finish_reason": "stop", "index": 0}],
        "created": 0,
        "id": "functional-v1-dry-launch",
        "model": model,
        "object": "chat.completion.chunk",
        "usage": _usage(),
    }
    events = [
        "data: " + json.dumps(first, sort_keys=True, separators=(",", ":")),
        "data: " + json.dumps(final, sort_keys=True, separators=(",", ":")),
        "data: [DONE]",
    ]
    return ("\n\n".join(events) + "\n\n").encode("utf-8")
