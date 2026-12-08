"""Compatibility import for src.interface.mcp_server."""

import sys
from src.interface import mcp_server as _implementation

if __name__ == "__main__":
    _implementation.main()
else:
    sys.modules[__name__] = _implementation
