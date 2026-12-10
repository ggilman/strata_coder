#!/usr/bin/env python3
"""status.py - the live Strata status panel entry.

The panel itself - the GUI window, the console panel and the polling - lives
in localcode_lib.status_ui, shared by every project. This file is the project
seam: strata-coder.py -Status loads it and hands it the entry module; running
it directly bootstraps the entry the same way setup.py does (its import
configures the brand, the paths and the adapter).

    python status.py [port] [-NoGui]

The port defaults to the one saved in setup.json (or 8080).
"""

import os
import sys

import sc_data

HERE = os.path.dirname(os.path.abspath(__file__))
CLI_PATH = os.path.join(HERE, "strata-coder.py")


def _load_entry():
    import importlib.util

    if not os.path.isfile(CLI_PATH):
        raise SystemExit("strata-coder.py must sit next to this script: %s" % HERE)

    spec = importlib.util.spec_from_file_location("strata_coder_cli", CLI_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit("could not load strata-coder.py from: %s" % CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise SystemExit("strata-coder.py could not load (%s)" % exc)
    return module


def run_status(entry, port, no_gui=False):
    """Entry used by strata-coder.py -Status."""
    from localcode_lib import status_ui

    status_ui.run_status(entry, port, no_gui)


def main():
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")

    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    import argparse

    parser = argparse.ArgumentParser(description="Strata speed status panel")
    parser.add_argument("port", nargs="?", type=int,
                        help="server port (default: from setup.json)")
    parser.add_argument("-NoGui", "--no-gui", dest="no_gui", action="store_true",
                        help="force the console panel instead of the GUI window")
    args = parser.parse_args()

    entry = _load_entry()

    from localcode_lib import status_ui, util

    port = args.port if args.port is not None else util.saved_setup_port(None, sc_data.DEFAULT_PORT)
    status_ui.run_status(entry, port, args.no_gui)


if __name__ == "__main__":
    main()
