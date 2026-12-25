from fastapi import APIRouter, Depends

from app.core.security import get_current_user

router = APIRouter(
    prefix="/messenger",
    tags=["messenger"],
    dependencies=[Depends(get_current_user)],
)
