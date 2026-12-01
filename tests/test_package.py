import importlib
import pkgutil
import tomllib
from pathlib import Path

import ydtb.plugins
from ydtb.bot import PLUGINS

PYPROJECT = Path(__file__).parent.parent / "pyproject.toml"
# docs/product.md G-3: at most 4 direct runtime dependencies
MAX_RUNTIME_DEPENDENCIES = 4


def handler_modules() -> set[str]:
    """Names of the plugin modules that define at least one Kurigram handler."""
    found = set()
    for info in pkgutil.iter_modules(ydtb.plugins.__path__):
        module = importlib.import_module(f"ydtb.plugins.{info.name}")
        # Kurigram's decorators keep the registered handlers in a `handlers` list on the function
        if any(isinstance(getattr(value, "handlers", None), list) for value in vars(module).values()):
            found.add(info.name)
    return found


def test_every_handler_module_is_loaded() -> None:
    # Kurigram loads only the modules listed in `include`; a module missing there is skipped silently
    assert set(PLUGINS["include"]) == handler_modules()


def test_runtime_dependencies_stay_few() -> None:
    dependencies = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["dependencies"]
    assert len(dependencies) <= MAX_RUNTIME_DEPENDENCIES, dependencies
