from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

from llw_core.auth import require_internal_key
from llw_core.main import create_app
from llw_core.settings import Settings

OPEN_PATHS = {"/health", "/ready"}


def _depends_on_key(dependant: Dependant) -> bool:
    for dep in dependant.dependencies:
        if dep.call is require_internal_key or _depends_on_key(dep):
            return True
    return False


def test_every_route_requires_the_internal_key(settings: Settings) -> None:
    app = create_app(settings)
    # FastAPI >= 0.16x includes routers lazily: iterate the effective routes (with the
    # dependencies inherited from the router they were included from).
    routes = [c for c in iter_route_contexts(app.routes) if isinstance(c.original_route, APIRoute)]
    assert {r.path for r in routes} >= OPEN_PATHS
    for route in routes:
        if route.path in OPEN_PATHS:
            continue
        assert _depends_on_key(route.dependant), route.path


def test_no_public_docs(settings: Settings) -> None:
    paths = {c.path for c in iter_route_contexts(create_app(settings).routes)}
    assert not paths & {"/docs", "/redoc", "/openapi.json"}


def test_checker_detects_an_unprotected_route(settings: Settings) -> None:
    app = create_app(settings)

    def open_route() -> None:
        return None

    app.add_api_route("/unprotected", open_route)
    contexts = {c.path: c for c in iter_route_contexts(app.routes)}
    assert not _depends_on_key(contexts["/unprotected"].dependant)
