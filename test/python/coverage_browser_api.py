"""Serve a sequence coverage project to isolated browser tests over pipes."""

from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from browser_api import serve_requests
from protein_coverage_fixtures import write_protein_project
from psm_fixtures import wait_for_project

from mzloupe.app import create_app


def main() -> None:
    """Prepare native test evidence with a protein database and never listen on a port."""
    with TemporaryDirectory(prefix="mzloupe-coverage-test-") as directory:
        root = Path(directory)
        manifest = write_protein_project(root / "data", extra_proteins=True)
        app = create_app(root / "cache", manifest, registry=root / "projects.sqlite")
        with TestClient(app) as client:
            wait_for_project(client)
            serve_requests(client)


if __name__ == "__main__":
    main()
