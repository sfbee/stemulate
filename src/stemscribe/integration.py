"""Generic explicit MCP bridge; actual Ableton tool schema is discovered live."""
import json
import os

async def mcp_request(config_path, tool=None, arguments=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    config = json.loads(config_path.read_text())
    argv = config.get("argv")
    if not isinstance(argv, list) or not argv or any(not isinstance(a, str) for a in argv):
        raise ValueError("MCP configuration needs a trusted local argv array.")
    params = StdioServerParameters(command=argv[0], args=argv[1:], env=os.environ.copy())
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.list_tools()
            if not tool:
                return result.model_dump_json(indent=2)
            if tool not in {t.name for t in result.tools}:
                raise ValueError("Tool not advertised by server.")
            if not isinstance(arguments, dict):
                raise ValueError("Tool arguments must be a JSON object.")
            response = await session.call_tool(tool, arguments=arguments)
            if getattr(response, "isError", False):
                raise RuntimeError(response.model_dump_json(indent=2))
            return response.model_dump_json(indent=2)
