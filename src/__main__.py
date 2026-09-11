"""Allows `python -m src` to invoke the CLI (or `python -m src --serve`)."""
import sys

from src.main import main

main(sys.argv[1:])