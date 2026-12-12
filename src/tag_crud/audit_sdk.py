# Audit SDK stub (S2-AUDIT integration point).
#
# Every tag mutation goes through this module — it writes the append-only
# taxonomy_tag_history row inside the caller's transaction. At integration
# time the shared audit SDK replaces the body of `record` and fans the event
# out to the central audit log; call sites do not change.
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from .models import TaxonomyTagHistory


def record(
    session: Session,
    *,
    tag_id: uuid.UUID,
    change_type: str,
    old_state: dict | None,
    new_state: dict | None,
    user_id: uuid.UUID | None,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
) -> None:
    """Record one audit/history row for a tag mutation (append-only)."""
    session.add(
        TaxonomyTagHistory(
            tag_id=tag_id,
            change_type=change_type,
            old_state=old_state,
            new_state=new_state,
            org_id=org_id,
            site_id=site_id,
            created_by=user_id,
        )
    )
