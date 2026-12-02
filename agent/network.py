"""公司代理与受信任证书；只影响 Zoe 发出的请求，不修改系统网络设置。"""
from __future__ import annotations

import os
import ssl
from pathlib import Path
from urllib.parse import urlsplit

import requests

SETTING_KEYS = ("ZOE_PROXY_URL", "ZOE_NO_PROXY", "ZOE_CA_BUNDLE", "ZOE_UPDATE_URL")


def validate_settings(values: dict) -> dict:
    result = {}
    for key in SETTING_KEYS:
        if key not in values:
            continue
        value = str(values[key]).strip()
        if any(c in value for c in ("\n", "\r", "\x00")):
            raise ValueError("网络设置不能包含换行或控制字符")
        if value and key in ("ZOE_PROXY_URL", "ZOE_UPDATE_URL"):
            parsed = urlsplit(value)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("代理和更新源地址必须以 http:// 或 https:// 开头")
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("请填写不含账户密码、查询参数或片段的服务地址")
        if value and key == "ZOE_CA_BUNDLE":
            cert = Path(value).expanduser()
            if not cert.is_file():
                raise ValueError("找不到公司证书文件，请选择 IT 提供的 PEM 证书包")
            try:
                ssl.create_default_context(cafile=str(cert))
            except (OSError, ssl.SSLError):
                raise ValueError("公司证书文件无法读取或不是有效的 PEM 证书包") from None
            value = str(cert)
        result[key] = value
    return result


def public_settings() -> dict:
    values = {key: os.getenv(key, "") for key in SETTING_KEYS}
    # 不把既有环境中可能含认证信息的代理 URL 返回界面。
    for key in ("ZOE_PROXY_URL", "ZOE_UPDATE_URL"):
        try:
            parsed = urlsplit(values[key])
            if parsed.username or parsed.password or parsed.query:
                values[key] = ""
        except ValueError:
            values[key] = ""
    return values


def _bypass(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    no_proxy = os.getenv("ZOE_NO_PROXY") or os.getenv("NO_PROXY") or os.getenv("no_proxy") or ""
    return requests.utils.should_bypass_proxies(url, no_proxy=no_proxy)


def options(url: str) -> dict:
    result = {}
    if _bypass(url):
        result["proxies"] = {"http": None, "https": None, "all": None}
    elif os.getenv("ZOE_PROXY_URL", "").strip():
        proxy = os.environ["ZOE_PROXY_URL"].strip()
        result["proxies"] = {"http": proxy, "https": proxy}
    ca = os.getenv("ZOE_CA_BUNDLE", "").strip()
    if ca:
        result["verify"] = str(Path(ca).expanduser())
    return result


def get(url: str, **kwargs):
    return requests.get(url, **{**options(url), **kwargs})


def post(url: str, **kwargs):
    return requests.post(url, **{**options(url), **kwargs})


def search_options() -> dict:
    url = "https://duckduckgo.com/"
    opts = options(url)
    proxy = opts.get("proxies", {}).get("https")
    if "proxies" not in opts:
        proxy = os.getenv("DDGS_PROXY") or requests.utils.get_environ_proxies(url).get("https")
    ca = opts.get("verify") or os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("CURL_CA_BUNDLE")
    return {"timeout": 6, "proxy": proxy, "verify": ca or True}


def explain_error(error: Exception) -> str:
    if isinstance(error, requests.exceptions.SSLError):
        return "证书校验失败，请配置 IT 提供的公司 PEM 证书包；未跳过校验。"
    if isinstance(error, requests.exceptions.ProxyError):
        return "公司代理连接失败，请核对代理地址、连接方式及是否需要代理认证。"
    if isinstance(error, requests.exceptions.Timeout):
        return "连接超时，请检查公司网络是否允许访问该服务。"
    if isinstance(error, requests.exceptions.ConnectionError):
        return "无法连接服务，请检查公司 DNS、代理、VPN 或域名访问权限。"
    return "连接失败，请检查网络设置及服务地址。"
