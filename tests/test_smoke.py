"""Check that the installed package starts."""

import subprocess
import sys

from medsurance import __version__


def test_module_reports_its_version() -> None:
    """The module starts and prints the package version."""
    result = subprocess.run(
        [sys.executable, "-m", "medsurance", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == f"medsurance {__version__}"
