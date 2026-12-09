"""Access pre-filter of the retrieval (plan 008, step 12; INV-8, ADR 009).

The predicate is applied inside the index query (``prefilter=True``), never afterwards. In the
MVP every authenticated user sees the whole archive: ``AllowAllFilter`` is the only filter, but
it is still invoked on every search so that F-48 (permissions per case) only needs a new filter.
"""

from typing import Protocol

from llw_core.auth import UserContext

# A LanceDB (SQL) predicate over the index columns, e.g. ``"true"`` or ``"fascicolo IN ('A')"``.
AccessPredicate = str


class AccessFilter(Protocol):
    def predicate(self, user: UserContext | None) -> AccessPredicate: ...


class AllowAllFilter:
    """MVP filter (ADR 009): no partition by case or by user."""

    def predicate(self, user: UserContext | None) -> AccessPredicate:
        return "true"
