"""INV-2 (static): network topology of the rendered compose config (ADR 004)."""

from typing import Any

Rendered = tuple[dict[str, Any], dict[str, str]]

EXPECTED = {
    "webui": {"internal", "edge"},
    "core": {"internal", "llm"},
    "anonymizer": {"internal"},
    "ollama": {"internal"},
    "litellm": {"llm", "egress"},
}


def test_internal_networks_are_internal(rendered: Rendered) -> None:
    nets = rendered[0]["networks"]
    assert nets["internal"].get("internal") is True
    assert nets["llm"].get("internal") is True
    # compose omits networks no service uses: `edge` appears once webui exists.
    assert not nets.get("edge", {}).get("internal")
    assert not nets["egress"].get("internal")
    assert set(nets) <= {"internal", "llm", "edge", "egress"}


def test_service_network_membership_is_exact(rendered: Rendered) -> None:
    services = rendered[0]["services"]
    for name, svc in services.items():
        assert set(svc["networks"]) == EXPECTED[name], name


def test_isolation_properties(rendered: Rendered) -> None:
    services = rendered[0]["services"]
    if "webui" in services:
        assert "llm" not in services["webui"]["networks"]
    assert "internal" not in services["litellm"]["networks"]
    egress_users = {n for n, s in services.items() if "egress" in s["networks"]}
    edge_users = {n for n, s in services.items() if "edge" in s["networks"]}
    assert egress_users == {"litellm"}
    assert edge_users <= {"webui"}


def test_only_webui_publishes_ports(rendered: Rendered) -> None:
    services = rendered[0]["services"]
    published = {n for n, s in services.items() if s.get("ports")}
    assert published <= {"webui"}
