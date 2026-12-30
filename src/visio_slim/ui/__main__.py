"""Allow launching GUI via `python -m visio_slim.ui`."""

from visio_slim.ui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
