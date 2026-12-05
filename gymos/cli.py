"""python -m gymos.cli <command>   (see `--help`)."""
from __future__ import annotations

import argparse
import importlib
import pkgutil


def main(argv=None):
    from . import commands
    parser = argparse.ArgumentParser(prog="gymos", description="GYM OS command line")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for m in sorted(pkgutil.iter_modules(commands.__path__), key=lambda m: m.name):
        mod = importlib.import_module(f"{commands.__name__}.{m.name}")
        if hasattr(mod, "register"):
            mod.register(sub)
    args = parser.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
