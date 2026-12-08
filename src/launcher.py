"""Compatibility import for src.interface.launcher."""

import sys
from src.interface import launcher as _implementation

if __name__ == "__main__":
    _implementation.main()
else:
    sys.modules[__name__] = _implementation
