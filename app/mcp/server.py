from fastmcp import FastMCP

from app.mcp.tools import register_tools


def create_mcp(settings, store, auth, run):
    mcp = FastMCP(
        "Secure Database",
        auth=auth,
        mask_error_details=True,
        instructions="Read-only PostgreSQL access. Use connect_database for secure browser setup.",
    )
    register_tools(mcp, store, settings, run)
    return mcp
