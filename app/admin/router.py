"""admin: HTTP routes. Thin: they call the service."""
from fastapi import APIRouter

from app.admin import service

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/lines")
def lines():
    """Nights that can be updated, credits used, automatic saves and line movement. Costs nothing."""
    return service.lines()
