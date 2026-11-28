import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import settings

_AUTHORIZE_URL = "https://login.dingtalk.com/oauth2/auth"
_API_BASE = "https://api.dingtalk.com"
_OAPI_BASE = "https://oapi.dingtalk.com"
# Answered for userids or unionids that are not members of the organization.
_NOT_MEMBER_ERRCODE = 60121
_INTERNAL_CONTACT_TYPE = 0
_EMPLOYEE_USERID = re.compile(r"\d{4,8}")
# Upper bound of one page; far more than people sharing a name.
_SEARCH_SIZE = 100

_app_token: str | None = None
_app_token_refresh_at = 0.0


class DingtalkError(Exception):
    def __init__(self, message: str, errcode: int | None = None) -> None:
        super().__init__(message)
        self.errcode = errcode


@dataclass
class DingtalkUser:
    userid: str
    name: str
    # Employee number, see employee_number().
    job_number: str | None


def employee_number(userid: str, job_number: str | None) -> str | None:
    """job_number wins; a numeric userid only stands in when it is empty, so a mismatch never picks someone else."""
    if job_number:
        return job_number
    return userid if _EMPLOYEE_USERID.fullmatch(userid) else None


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
        raise DingtalkError("当前钉钉账号不是本企业成员", _NOT_MEMBER_ERRCODE)
    if data.get("errcode") != 0:
        raise DingtalkError(f"钉钉接口返回错误：{data.get('errmsg')}", data.get("errcode"))
    return data


async def _get_app_token(client: httpx.AsyncClient) -> str:
    global _app_token, _app_token_refresh_at
    if _app_token is None or time.monotonic() >= _app_token_refresh_at:
        data = await _oapi(
            client,
            "GET",
            "/gettoken",
            params={"appkey": settings.dingtalk_client_id, "appsecret": settings.dingtalk_client_secret},
        )
        _app_token = data["access_token"]
        _app_token_refresh_at = time.monotonic() + data["expires_in"] * 0.8
    return _app_token


async def _get_member(client: httpx.AsyncClient, userid: str) -> DingtalkUser:
    detail = (
        await _oapi(
            client,
            "POST",
            "/topapi/v2/user/get",
            params={"access_token": await _get_app_token(client)},
            json={"userid": userid},
        )
    )["result"]
    return DingtalkUser(
        userid=userid, name=detail["name"], job_number=employee_number(userid, detail.get("job_number"))
    )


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

        member = (
            await _oapi(
                client,
                "POST",
                "/topapi/user/getbyunionid",
                params={"access_token": await _get_app_token(client)},
                json={"unionid": union_id},
            )
        )["result"]
        if member.get("contact_type") != _INTERNAL_CONTACT_TYPE:
            raise DingtalkError("当前钉钉账号不是本企业成员")
        return await _get_member(client, member["userid"])


async def fetch_user_by_auth_code(code: str) -> DingtalkUser:
    """Exchange a JSAPI free-login code; the app token only resolves members of our organization."""
    async with httpx.AsyncClient(timeout=10) as client:
        info = (
            await _oapi(
                client,
                "POST",
                "/topapi/v2/user/getuserinfo",
                params={"access_token": await _get_app_token(client)},
                json={"code": code},
            )
        )["result"]
        return await _get_member(client, info["userid"])


async def search_members(name: str) -> list[DingtalkUser]:
    """Members whose name is exactly the given one; namesakes are told apart by job_number."""
    async with httpx.AsyncClient(timeout=10) as client:
        token = await _get_app_token(client)
        response = await client.post(
            f"{_API_BASE}/v1.0/contact/users/search",
            headers={"x-acs-dingtalk-access-token": token},
            json={"queryWord": name, "offset": 0, "size": _SEARCH_SIZE, "fullMatchField": 1},
        )
        response.raise_for_status()
        return [await _get_member(client, userid) for userid in response.json()["list"]]


async def send_work_notification(userids: list[str], msg: dict[str, Any]) -> None:
    """Send one message to at most 100 members in the app's work notification conversation."""
    async with httpx.AsyncClient(timeout=10) as client:
        await _oapi(
            client,
            "POST",
            "/topapi/message/corpconversation/asyncsend_v2",
            params={"access_token": await _get_app_token(client)},
            json={"agent_id": settings.dingtalk_agent_id, "userid_list": ",".join(userids), "msg": msg},
        )
