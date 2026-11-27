"""Top-level entrypoint for PyInstaller standalone Windows build."""
import sys

from kzreg.cli import main

if __name__ == "__main__":
    sys.exit(main())
