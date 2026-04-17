"""PyInstaller entry point for the AiNotes CLI bundle."""
import sys
import os

# Ensure the python/ dir is on PYTHONPATH when running as frozen exe
if getattr(sys, "frozen", False):
    # Running as PyInstaller bundle — __file__ is inside _MEIPASS
    bundle_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, bundle_dir)

from ainotes.cli import cli

if __name__ == "__main__":
    cli()
