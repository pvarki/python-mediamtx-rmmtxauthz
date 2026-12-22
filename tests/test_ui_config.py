"""Check the browser settings without running container initialization."""

import base64
import hashlib
import json
from pathlib import Path
import subprocess

import httpx
import pytest
from pytest_docker.plugin import Services


def test_publisher_integrity(docker_ip: str, docker_services: Services) -> None:
    """Catch MediaMTX upgrades that would make browsers block the WHIP helper."""
    port = docker_services.port_for("mediamtx", 9889)
    helper = httpx.get(f"http://{docker_ip}:{port}/publisher.js")
    helper.raise_for_status()
    digest = base64.b64encode(hashlib.sha384(helper.content).digest()).decode()
    source = (Path(__file__).parents[1] / "ui/src/lib/whip.ts").read_text()
    assert f"sha384-{digest}" in source


@pytest.mark.parametrize(
    "base",
    [
        "https://mirror.example:8443/files/",
        "https://mirror.example/files?rev=2",
        "https://mirror.example/files#top",
        "https:///files",
    ],
)
def test_mirror_config(tmp_path: Path, base: str) -> None:
    """Only a usable base URL may reach the browser."""
    script = (Path(__file__).parents[1] / "docker/entrypoint.sh").read_text()
    script = script.split(". /container-init.sh\n", 1)[1].replace("/ui_", "./ui_")
    result = subprocess.run(
        ["/bin/bash", "-ec", script, "entrypoint", "true"],
        cwd=tmp_path,
        env={"RMMTX_DOCS_BASE_URL": base},
        check=False,
    )
    output = tmp_path / "ui_files/mtx/config.json"
    if base == "https://mirror.example:8443/files/":
        assert result.returncode == 0
        assert json.loads(output.read_text())["docsBaseUrl"] == base.rstrip("/")
    else:
        assert result.returncode != 0
        assert not output.exists()
