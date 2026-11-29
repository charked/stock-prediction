"""Entry point for basic environment and package verification."""

import sys
from stock_intel import __version__


def get_system_summary() -> dict[str, str]:
    """Return basic runtime metadata for the project."""
    return {
        "project": "stock_intel",
        "version": __version__,
        "python_version": sys.version.split()[0],
    }


def main() -> None:
    """Print a short startup summary to verify the environment."""
    summary = get_system_summary()
    print(f"Project: {summary['project']} v{summary['version']}")
    print(f"Python:  {summary['python_version']}")


if __name__ == "__main__":
    main()
