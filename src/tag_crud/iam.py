# IAM stub (S2-IAM integration point).
#
# The ticket depends on S2-IAM for identity, role and data scope. Until that
# ticket lands, identity comes from request headers and is trusted as-is:
#   X-User-Id:   UUID of the acting user
#   X-User-Role: role literal; this ticket recognizes exactly two write roles
#                from the order wording: "knowledge_admin" (知识管理员) and
#                "operations_supervisor" (运营主管). At integration time the
#                literals are whatever S2-IAM defines and only this stub changes.
from __future__ import annotations

import uuid

from fastapi import Depends, Header, HTTPException, status

WRITE_ROLES = ("knowledge_admin", "operations_supervisor")


def get_current_user(
    x_user_id: str = Header(...),
    x_user_role: str = Header(default="user"),
) -> dict:
    try:
        user_id = uuid.UUID(x_user_id)
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid X-User-Id header"
        )
    # Data scope is fixed in the stub and comes from S2-IAM at integration time.
    return {"user_id": user_id, "role": x_user_role, "org_id": uuid.UUID(int=1), "site_id": uuid.UUID(int=2)}


def require_write_role(user: dict = Depends(get_current_user)) -> dict:
    """Dependency for write endpoints: only the two order-named roles may write."""
    if user.get("role") not in WRITE_ROLES:
        raise HTTPException(
            status_code=403,
            detail="write access requires the knowledge administrator (知识管理员) "
            "or operations supervisor (运营主管) role",
        )
    return user
