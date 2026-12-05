"""Load the pure modules without Home Assistant or aiohttp installed.

The package __init__ imports Home Assistant, so the modules under test are
loaded into a synthetic package that skips it. Minimal stand-ins are provided
for the two Home Assistant names energy.py needs when HA is not installed.
"""

import importlib
import sys
import types
from pathlib import Path

PKG_DIR = Path(__file__).parent.parent / "custom_components" / "swegon_casa"
PKG = "swegon_pure"

if PKG not in sys.modules:
    package = types.ModuleType(PKG)
    package.__path__ = [str(PKG_DIR)]
    sys.modules[PKG] = package

try:  # pragma: no cover - depends on the environment
    import homeassistant.helpers.storage  # noqa: F401
except ImportError:
    ha = types.ModuleType("homeassistant")
    core = types.ModuleType("homeassistant.core")
    helpers = types.ModuleType("homeassistant.helpers")
    storage = types.ModuleType("homeassistant.helpers.storage")
    core.HomeAssistant = object

    class Store:  # replaced by tests that need persistence
        def __init__(self, *args, **kwargs):
            pass

    storage.Store = Store
    for name, module in {
        "homeassistant": ha,
        "homeassistant.core": core,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.storage": storage,
    }.items():
        sys.modules.setdefault(name, module)


def load(name: str):
    return importlib.import_module(f"{PKG}.{name}")


try:  # pragma: no cover
    import pytest_asyncio  # noqa: F401
except ImportError:
    import asyncio
    import inspect

    import pytest

    @pytest.hookimpl(tryfirst=True)
    def pytest_pyfunc_call(pyfuncitem):
        """Run async tests without pytest-asyncio."""
        if inspect.iscoroutinefunction(pyfuncitem.obj):
            args = {
                name: pyfuncitem.funcargs[name]
                for name in pyfuncitem._fixtureinfo.argnames
            }
            asyncio.run(pyfuncitem.obj(**args))
            return True
        return None
