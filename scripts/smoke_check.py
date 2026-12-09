"""Interactive smoke check for a deployed authenticated MCP endpoint."""

import asyncio
import sys

from fastmcp import Client


async def main():
    async with Client(sys.argv[1], auth="oauth") as client:
        tools = await client.list_tools()
        assert {"connect_database", "execute_read_query"} <= {tool.name for tool in tools}
        result = await client.call_tool("connection_status", {})
        print(result.data)


if __name__ == "__main__":
    asyncio.run(main())
