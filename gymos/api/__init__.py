"""API blueprints. Every module in this package that defines a Flask Blueprint named `bp`
is registered automatically (see register_all) - agents add files, nobody edits a shared list."""
from __future__ import annotations

import importlib
import pkgutil


def register_all(app) -> list[str]:
    names = []
    for m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        mod = importlib.import_module(f"{__name__}.{m.name}")
        bp = getattr(mod, "bp", None)
        if bp is not None:
            app.register_blueprint(bp)
            names.append(m.name)
    return names
