"""Entry point for the Spacer greeter (customtkinter UI)."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .app import GreeterApp, GreeterClient
from .client import LightDMError
from .config import SpacerConfig


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="spacer-greeter",
        description="Spacer - a LightDM greeter with customtkinter",
    )
    parser.add_argument("--config", metavar="FILE",
                        help="path to a spacer configuration file")
    parser.add_argument("--smoke", action="store_true",
                        help="run the user interface without a LightDM daemon")
    parser.add_argument("--version", action="version",
                        version="spacer %s" % __version__)
    args = parser.parse_args(argv)

    config = SpacerConfig([args.config] if args.config else None)

    app = GreeterApp(config)

    if not args.smoke:
        try:
            client = GreeterClient(app)
        except LightDMError as exc:
            print("spacer: %s" % exc, file=sys.stderr)
            return 1
        app.attach_client(client)

    return app.start()


if __name__ == "__main__":
    sys.exit(main())
