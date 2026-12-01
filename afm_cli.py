"""CLI entry point; no USB communication occurs during import or --help."""
from pathlib import Path
import sys


def main():
    """Resolve the repository backend, then run its explicit CLI command dispatcher."""
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'backend'))
    from afm.cli import main as run
    return run()


if __name__ == '__main__':
    raise SystemExit(main())
