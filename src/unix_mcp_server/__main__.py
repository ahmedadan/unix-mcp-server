"""Main entry point for the Unix MCP Server."""

import logging
import sys

from unix_mcp_server import __version__
from unix_mcp_server.config import CONFIG
from unix_mcp_server.logging_config import setup_logging
from unix_mcp_server.server import main


def cli():
    """Console script entry point for the Unix MCP Server."""

    if CONFIG.version:
        print(__version__)  # noqa: T201
        sys.exit(0)

    setup_logging()

    logger = logging.getLogger("unix-mcp-server")
    logger.info(f"Running Unix MCP Server {__version__}. Press Ctrl+C, Enter to stop the server.")

    try:
        # FastMCP.run() creates its own event loop, don't use asyncio.run()
        main()
    except KeyboardInterrupt:
        logger.info("Unix MCP Server stopped by user")
        sys.exit(0)
    except Exception as e:
        logger.critical(f"Fatal error in Unix MCP Server: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    cli()
