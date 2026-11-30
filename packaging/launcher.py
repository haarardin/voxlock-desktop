"""Frozen application entry point.

Import from the installed package rather than executing app.py directly:
the latter uses package-relative imports.
"""
from voxlock_desktop.app import main

if __name__ == "__main__":
    main()
