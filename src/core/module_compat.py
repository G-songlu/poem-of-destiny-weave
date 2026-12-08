"""Expose the original namespace when one historic module has several successors."""

import sys
from types import ModuleType


class _LegacyModule(ModuleType):
    """Assignments at the former import path also update split modules' globals."""

    def __setattr__(self, name, value):
        for part in self.__dict__.get("_legacy_bindings", {}).get(name, ()):
            setattr(part, name, value)
        super().__setattr__(name, value)

    def __delattr__(self, name):
        for part in self.__dict__.get("_legacy_bindings", {}).get(name, ()):
            delattr(part, name)
        super().__delattr__(name)


def bind_legacy_module(name: str, *parts: ModuleType, exports=None) -> None:
    """Re-export historic names and forward writes, including unittest.mock.patch.

    Supply only the successor modules of this single former module. Functions
    can import collaborators directly in the new implementation. A patch of the
    former path then reaches each of those imported bindings and restores them
    when the patch ends. An explicit exports list preserves a historic __all__.
    """
    module = sys.modules[name]
    bindings = {}
    for part in parts:
        for key, value in vars(part).items():
            if key.startswith("__"):
                continue
            bindings.setdefault(key, []).append(part)
            vars(module)[key] = value
    module._legacy_bindings = bindings
    if exports is not None:
        module.__all__ = exports
    module.__class__ = _LegacyModule
