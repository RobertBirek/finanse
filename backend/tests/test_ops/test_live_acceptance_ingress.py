"""Protect the live-mode synthetic drill's frontend startup contract."""

from pathlib import Path

import yaml


def test_acceptance_frontend_can_resolve_its_required_proxy() -> None:
    root = Path(__file__).resolve().parents[3]
    document = yaml.safe_load((root / "ops/live-production/acceptance.compose.yaml").read_text())
    services = document["services"]
    frontend = services["frontend"]
    caddy = services["caddy"]
    assert "caddy" in frontend["depends_on"]
    frontend_networks = set(frontend.get("networks", ["default"]))
    caddy_networks = set(caddy.get("networks", ["default"]))
    assert frontend_networks & caddy_networks
