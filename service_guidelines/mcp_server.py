"""
The MCP server at /mcp: the four read-only tools and ask_guidelines, over streamable HTTP without sessions.

The app checks the personal key before the SDK sees a request, and leaves the key's visitor in the request. Limits are counted per visitor.
"""
import json
import logging
from typing import Any, Dict
from urllib.parse import urlsplit

from fastapi import HTTPException
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

from service_guidelines import tools
from service_guidelines.model import ModelError

logger = logging.getLogger(__name__)
VISITOR = "guide_visitor"  # The key in the request's scope
MAX_BODY = 100_000  # Bytes of a request

ASK = ("ask_guidelines", "Ask a question in plain English. Returns a short answer in which every sentence names the passages it rests on, with "
       "their source, version, date and url, or says that the documents don't answer it. Not medical advice.",
       {"type": "object", "properties": {"question": {"type": "string", "minLength": 3, "maxLength": 500}}, "required": ["question"],
        "additionalProperties": False})
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


def _result(data: Dict[str, Any], error: bool = False) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))], is_error=error,
                          structured_content=data)


def build_server(service: Any) -> Server:
    listed = [*((name, tool.description, tools.schema(name)) for name, tool in tools.TOOLS.items()), ASK]

    async def on_list_tools(context, params) -> ListToolsResult:
        return ListToolsResult(tools=[Tool(name=name, description=description, input_schema=schema, annotations=READ_ONLY)
                                      for name, description, schema in listed])

    async def on_call_tool(context, params) -> CallToolResult:
        name, arguments = params.name, params.arguments or {}
        visitor = context.request.scope[VISITOR]
        try:
            if name == ASK[0]:
                question = arguments.get("question")
                if set(arguments) != {"question"} or not isinstance(question, str) or not 3 <= len(question.strip()) <= 500:
                    return _result({"error": "Give one argument, question: 3 to 500 characters."}, True)
                return _result(await service.ask(question, visitor))
            if not tools.valid(name, arguments):
                return _result({"error": "There is no such tool, or its arguments don't fit its schema."}, True)
            found = await service.tool(name, arguments, visitor)
            return _result({"documents" if name == "find_document" else "passages": found})
        except HTTPException as error:  # A limit
            return _result({"error": error.detail}, True)
        except ModelError as error:
            return _result({"error": str(error)}, True)
        except Exception as error:  # Only the kind: its words may hold the question
            logger.error("The tool %s failed: %s", name if name in tools.TOOLS or name == ASK[0] else "?", type(error).__name__)
            return _result({"error": "The documents can't be read right now."}, True)

    return Server("carepath-guidelines", version="1", on_list_tools=on_list_tools, on_call_tool=on_call_tool,
                  instructions="Public USPSTF and CDC guidelines and Medicare coverage decisions. A demo, not medical advice.")


def manager(service: Any, public_url: str) -> StreamableHTTPSessionManager:
    """Only the public host and this computer may be named as the host, which stops DNS rebinding."""
    public = urlsplit(public_url)
    local = ["localhost", "127.0.0.1", "[::1]"]
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[public.netloc, f"{public.netloc}:443", *local, *(f"{host}:*" for host in local)],
        allowed_origins=[f"{public.scheme}://{public.netloc}", *(f"http://{host}" for host in local), *(f"http://{host}:*" for host in local)],
    )
    return StreamableHTTPSessionManager(app=build_server(service), json_response=True, stateless=True, security_settings=security,
                                        max_request_body_size=MAX_BODY)
