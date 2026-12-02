"""分项连接检查；不上传业务材料，不调用模型生成或收费搜索查询。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from . import network


def _probe(label, url, headers=None):
    try:
        r = network.get(url, headers=headers or {}, timeout=(4, 6), allow_redirects=False)
        status = r.status_code
        if status in (401, 403):
            message = "服务已响应，但认证或访问权限未通过，请核对 Key、网关和公司访问策略。"
            state = "failed"
        elif status == 407:
            message, state = "公司代理要求认证，请联系 IT 配置代理登录。", "failed"
        elif 300 <= status < 400:
            message, state = "服务要求跳转，可能需要公司网络登录；尚未验证 API 可用。", "warning"
        elif status >= 500:
            message, state = "服务或公司网关暂时异常，请稍后重试。", "failed"
        else:
            message, state = "服务入口可连接；尚未验证实际查询或模型调用权限。", "reachable"
        return {"name": label, "status": state, "http_status": status,
                "host": urlsplit(url).hostname, "message": message}
    except Exception as error:
        return {"name": label, "status": "failed", "message": network.explain_error(error)}


def check_connections(cfg):
    def model():
        l = cfg["llm"]
        if l["provider"] == "mock":
            return {"name": "模型网关", "status": "demo", "message": "当前为离线演练模式，未检查真实模型。"}
        if not l.get("api_key"):
            return {"name": "模型网关", "status": "not_configured", "message": "尚未配置模型 Key，请在本机设置中填写。"}
        if l["provider"] == "anthropic":
            url = (l.get("base_url") or "https://api.anthropic.com").rstrip("/") + "/v1/models"
            headers = {"x-api-key": l["api_key"], "anthropic-version": "2023-06-01"}
        else:
            base = (l.get("base_url") or "https://api.openai.com/v1").rstrip("/")
            url = base + ("/models" if base.endswith("/v1") else "/v1/models")
            headers = {"Authorization": "Bearer " + l["api_key"]}
        return _probe("模型网关", url, headers)

    def search():
        provider = cfg["search"]["provider"]
        urls = {"ddg": "https://duckduckgo.com/", "tavily": "https://api.tavily.com/search",
                "serper": "https://google.serper.dev/search", "brave": "https://api.search.brave.com/res/v1/web/search"}
        if provider == "claude":
            return {"name": "搜索服务", "status": "warning", "message": "当前使用模型内置搜索，请先确认模型网关支持联网搜索。"}
        if provider not in urls:
            return {"name": "搜索服务", "status": "not_configured", "message": "搜索源未识别，请检查搜索设置。"}
        # GET 只检查入口，不发送搜索词、凭据或付费查询。
        row = _probe("搜索服务", urls[provider])
        if provider != "ddg" and row.get("http_status") in (400, 401, 403, 404, 405, 422):
            row.update(status="warning", message="搜索 API 已响应；本次未发送搜索 Key 或付费查询，搜索权限仍需实际检索验证。")
        return row

    def update():
        from .updater import _fetch_remote_manifest
        base, manifest, error = _fetch_remote_manifest(timeout=5)
        if not manifest:
            return {"name": "软件更新", "status": "failed", "message": error + "；可使用离线更新包。"}
        return {"name": "软件更新", "status": "reachable", "host": urlsplit(base).hostname,
                "message": f"更新清单可访问，版本 v{manifest['version']}；下载仍需通过完整性检查。"}

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(fn) for fn in (model, search, update)]
        results = [f.result() for f in futures]
    return {"ok": True, "checks": results,
            "note": "本次只检测服务入口，未上传业务资料、调用模型生成或执行付费搜索。"}
