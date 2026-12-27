"""The four tools that read the documents, for the agent and for the MCP server. None of them changes anything."""
from typing import Any, Dict, List, NamedTuple, Optional

SEARCH_RESULTS = 5
_QUERY = {"type": "string", "minLength": 3, "maxLength": 300, "description": "What to look for, as a question or in key words"}


class Tool(NamedTuple):
    description: str
    properties: Dict[str, Any]  # JSON Schema of the arguments, all of them required


TOOLS: Dict[str, Tool] = {
    "search_guidelines": Tool("Search USPSTF and CDC guidelines by meaning and words. Returns passages.", {"query": _QUERY}),
    "search_coverage": Tool("Search Medicare's National Coverage Determinations (NCDs) by meaning and words. Returns passages.", {"query": _QUERY}),
    "find_document": Tool(
        "Find documents by number (such as 240.4) or by words of the title. Returns their ids and section headings with positions.",
        {"text": {"type": "string", "minLength": 1, "maxLength": 200}}),
    "read_section": Tool(
        "Read a whole section of a document, for conditions and exceptions that a passage cuts off.",
        {"document": {"type": "string", "minLength": 1, "maxLength": 130, "description": "A document's id"},
         "position": {"type": "integer", "minimum": 0, "maximum": 999, "description": "The section's position, from 0"}}),
}


def schema(name: str) -> Dict[str, Any]:
    properties = TOOLS[name].properties
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _valid(value: Any, rule: Dict[str, Any]) -> bool:
    if rule["type"] == "integer":
        return type(value) is int and rule["minimum"] <= value <= rule["maximum"]
    return isinstance(value, str) and rule["minLength"] <= len(value.strip()) and len(value) <= rule["maxLength"] and "\x00" not in value


def valid(name: str, arguments: Any) -> bool:
    """Is this a tool, with exactly its arguments, each as declared? Nothing else gets to the database."""
    tool = TOOLS.get(name)
    return (tool is not None and isinstance(arguments, dict) and set(arguments) == set(tool.properties)
            and all(_valid(arguments[key], rule) for key, rule in tool.properties.items()))


async def run(store: Any, name: str, arguments: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Passages for the two searches and read_section, documents for find_document. The arguments must have passed `valid`."""
    if name in ("search_guidelines", "search_coverage"):
        collection = "guideline" if name == "search_guidelines" else "coverage"
        return await store.search(arguments["query"], collection, SEARCH_RESULTS)
    if name == "find_document":
        return await store.find_document(arguments["text"])
    section: Optional[Dict[str, Any]] = await store.section(arguments["document"], arguments["position"])
    return [section] if section else []
