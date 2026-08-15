import argparse
import os
import sys

from Xlib.error import DisplayConnectionError

from . import __version__
from .app import GreeterApp, GreeterClient
from .client import LightDMError
from .config import SpacerConfig
from .ui.xscreen import XScreen


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="spacer-greeter",
        description="Spacer - a LightDM greeter written in pure Xlib",
    )
    parser.add_argument("--config", metavar="FILE",
                        help="path to a spacer configuration file")
    parser.add_argument("--smoke", action="store_true",
                        help="run the user interface without a LightDM daemon")
    parser.add_argument("--version", action="version", version="spacer %s" % __version__)
    args = parser.parse_args(argv)

    config = SpacerConfig([args.config] if args.config else None)

    try:
        screen = XScreen(config)
    except DisplayConnectionError as exc:
        if os.environ.get("XAUTHORITY"):
            saved = os.environ.pop("XAUTHORITY", None)
            try:
                screen = XScreen(config)
            except DisplayConnectionError:
                os.environ["XAUTHORITY"] = saved
                print("spacer: cannot connect to X server: %s" % exc, file=sys.stderr)
                return 2
            if saved is not None:
                os.environ["XAUTHORITY"] = saved
        else:
            print("spacer: cannot connect to X server: %s" % exc, file=sys.stderr)
            return 2
    screen.install_error_handler()

    app = GreeterApp(screen, config)

    if not args.smoke:
        try:
            client = GreeterClient(app)
        except LightDMError as exc:
            screen.close()
            print("spacer: %s" % exc, file=sys.stderr)
            return 1
        app.attach_client(client)

    return app.start()


if __name__ == "__main__":
    sys.exit(main())