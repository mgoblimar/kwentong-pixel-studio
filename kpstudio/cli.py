"""Command line entry point. Commands are added phase by phase."""

import argparse

from kpstudio import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kpstudio", description="Kwentong Pixel Studio")
    parser.add_argument("--version", action="version", version=f"kpstudio {__version__}")
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
