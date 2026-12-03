"""Compatibility entry point for the electronics pipeline CLI."""

from data_acquisition.main import main


if __name__ == "__main__":
    raise SystemExit(main())
