from typing import Any
import httpx
from fastapi import HTTPException
from .config import settings


class NcvavClient:
    """NCVAV Santral REST API (capi.ncvav.com) asenkron istemcisi.
    Tüm uç noktalar POST + token header ile çalışır.
    """

    def __init__(self) -> None:
        self._cached_token: str | None = settings.NCVAV_TOKEN or None

    async def get_token(self, force_refresh: bool = False) -> str:
        if not force_refresh and self._cached_token:
            return self._cached_token
        if not force_refresh and settings.NCVAV_TOKEN:
            self._cached_token = settings.NCVAV_TOKEN
            return self._cached_token

        if not settings.NCVAV_USERNAME or not settings.NCVAV_PASSWORD:
            raise HTTPException(
                status_code=503,
                detail="NCVAV kimlik bilgileri eksik (.env içine NCVAV_TOKEN ekleyin).",
            )

        url = f"{settings.NCVAV_API_URL}/gettoken/gettoken"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                headers={
                    "Content-Type": "application/json",
                    "username": settings.NCVAV_USERNAME,
                    "password": settings.NCVAV_PASSWORD,
                },
                content="",
            )

        if resp.status_code >= 400:
            raise HTTPException(
                status_code=resp.status_code,
                detail=f"NCVAV gettoken hatası: {resp.text}",
            )

        data = self._parse(resp.text)
        token = ""
        if isinstance(data, str):
            token = data.strip()
        elif isinstance(data, dict):
            token = str(
                data.get("token") or data.get("TOKENKEY") or data.get("tokenkey") or ""
            ).strip()

        if not token or token == "-1":
            raise HTTPException(status_code=401, detail="NCVAV geçerli token döndürmedi.")

        self._cached_token = token
        return token

    async def post(self, endpoint: str, payload: dict[str, Any] | None = None) -> Any:
        token = await self.get_token()
        clean = endpoint.lstrip("/")
        url = f"{settings.NCVAV_API_URL}/{clean}"

        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                url,
                headers={"Content-Type": "application/json", "token": token},
                json=payload if payload is not None else None,
            )

        if resp.status_code >= 400:
            raise HTTPException(
                status_code=resp.status_code,
                detail=f"NCVAV API hatası ({clean}): {resp.text}",
            )

        parsed = self._parse(resp.text)
        if parsed == -1 or parsed == "-1":
            raise HTTPException(
                status_code=400, detail=f"NCVAV işlem hatası (-1): {clean}"
            )
        return parsed

    @staticmethod
    def _parse(raw: str) -> Any:
        text = raw.strip()
        if not text:
            return None
        try:
            import json

            return json.loads(text)
        except Exception:
            return text


ncvav_client = NcvavClient()
