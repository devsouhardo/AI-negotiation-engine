from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["system"])


class VersionResponse(BaseModel):
    version: str


def _api_version() -> str:
    try:
        return package_version("apron-api")
    except PackageNotFoundError:
        return "0.1.0"


@router.get("/version", response_model=VersionResponse)
async def version() -> VersionResponse:
    return VersionResponse(version=_api_version())
