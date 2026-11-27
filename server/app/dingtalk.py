from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import settings

_AUTHORIZE_URL = "https://login.dingtalk.com/oauth2/auth"
_API_BASE = "https://api.dingtalk.com"
_OAPI_BASE = "https://oapi.dingtalk.com"
# getbyunionid answers this code for people outside the organization.
_NOT_MEMBER_ERRCODE = 60121
_INTERNAL_CONTACT_TYPE = 0


class DingtalkError(Exception):
    pass


@dataclass
class DingtalkUser:
    userid: str
    name: str
    job_number: str | None


def authorize_url(redirect_uri: str, state: str) -> str:
    query = urlencode(
        {
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "client_id": settings.dingtalk_client_id,
            "scope": "openid corpid",
            "state": state,
            "prompt": "consent",
        }
    )
    return f"{_AUTHORIZE_URL}?{query}"


async def _oapi(client: httpx.AsyncClient, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    response = await client.request(method, f"{_OAPI_BASE}{path}", **kwargs)
    response.raise_for_status()
    data = response.json()
    if data.get("errcode") == _NOT_MEMBER_ERRCODE:
        raise DingtalkError("当前钉钉账号不是本企业成员")
    if data.get("errcode") != 0:
        raise DingtalkError(f"钉钉接口返回错误：{data.get('errmsg')}")
    return data


async def fetch_user(auth_code: str) -> DingtalkUser:
    """Exchange the OAuth code for the signed-in member of our organization."""
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.post(
            f"{_API_BASE}/v1.0/oauth2/userAccessToken",
            json={
                "clientId": settings.dingtalk_client_id,
                "clientSecret": settings.dingtalk_client_secret,
                "code": auth_code,
                "grantType": "authorization_code",
            },
        )
        response.raise_for_status()
        token = response.json()
        if token.get("corpId") != settings.dingtalk_corp_id:
            raise DingtalkError("请使用本企业的钉钉账号登录")

        response = await client.get(
            f"{_API_BASE}/v1.0/contact/users/me",
            headers={"x-acs-dingtalk-access-token": token["accessToken"]},
        )
        response.raise_for_status()
        union_id = response.json()["unionId"]

        app_token = (
            await _oapi(
                client,
                "GET",
                "/gettoken",
                params={"appkey": settings.dingtalk_client_id, "appsecret": settings.dingtalk_client_secret},
            )
        )["access_token"]
        member = (
            await _oapi(
                client, "POST", "/topapi/user/getbyunionid", params={"access_token": app_token}, json={"unionid": union_id}
            )
        )["result"]
        if member.get("contact_type") != _INTERNAL_CONTACT_TYPE:
            raise DingtalkError("当前钉钉账号不是本企业成员")
        detail = (
            await _oapi(
                client,
                "POST",
                "/topapi/v2/user/get",
                params={"access_token": app_token},
                json={"userid": member["userid"]},
            )
        )["result"]
    return DingtalkUser(userid=member["userid"], name=detail["name"], job_number=detail.get("job_number") or None)
