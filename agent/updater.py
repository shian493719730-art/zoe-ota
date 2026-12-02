"""Zoe 轻量 OTA 热更新引擎
支持从 jsDelivr CDN / GitHub / Gitee / 自定义内网更新源拉取代码差量补丁，
严密保护本地 .env（密钥）、events/（展会数据）、history/（会话历史）绝不被覆盖。
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
from pathlib import Path
import requests
from . import network

DEFAULT_OTA_REPO = "shian493719730-art/zoe-ota"

# 安全白名单：只允许更新程序代码与前端静态资源
ALLOWED_EXACT = {"desktop_app.py", "config.yaml", "version.json"}
ALLOWED_PREFIXES = ("ui/", "agent/")
FORBIDDEN_FRAGMENTS = (".env", "events/", "history/", "uploads/", ".venv/", ".cache/", "..")


def _parse_ver(v: str) -> tuple[int, ...]:
    nums = []
    for part in str(v or "0").lstrip("vV").split("."):
        digits = "".join(c for c in part if c.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_safe_relpath(rel: str) -> bool:
    r = rel.strip().lstrip("/")
    if not r or "\\" in r:
        return False
    if any(bad in r for bad in FORBIDDEN_FRAGMENTS):
        return False
    return r in ALLOWED_EXACT or any(r.startswith(p) for p in ALLOWED_PREFIXES)


def get_live_patch_dir() -> Path:
    return Path.home() / ".zoe" / "live_patch"


def _is_dir_writable(d: Path) -> bool:
    s = str(d)
    if "AppTranslocation" in s or s.startswith("/Volumes/"):
        return False
    return os.access(d, os.W_OK)


def get_local_version(root_dir: Path) -> dict:
    best = None
    for base in (get_live_patch_dir(), Path(root_dir)):
        vp = base / "version.json"
        if vp.exists():
            try:
                data = json.loads(vp.read_text(encoding="utf-8"))
                info = {
                    "version": str(data.get("version", "1.2.1")),
                    "build": int(data.get("build", 121)),
                    "updated_at": data.get("updated_at", ""),
                    "notes": data.get("notes", ""),
                }
                if best is None or info["build"] > best["build"]:
                    best = info
            except Exception:
                pass
    return best or {"version": "1.2.1", "build": 121, "updated_at": "", "notes": ""}


def _resolve_candidate_bases() -> list[str]:
    bases = []
    custom_url = os.getenv("ZOE_UPDATE_URL", "").strip().rstrip("/")
    if custom_url:
        # 内网更新源独立运行，不先请求公网元数据，也不回退到公网。
        return [custom_url]

    repo = os.getenv("ZOE_OTA_REPO", DEFAULT_OTA_REPO).strip() or DEFAULT_OTA_REPO
    # 1. 通过 jsDelivr 元数据接口实时获取最新 Git Tag（绕过 @main 分支 12 小时缓存）
    try:
        r = network.get(f"https://data.jsdelivr.com/v1/package/gh/{repo}", timeout=6)
        if r.status_code == 200:
            versions = r.json().get("versions", [])
            if versions:
                versions_sorted = sorted(versions, key=_parse_ver, reverse=True)
                latest_tag = versions_sorted[0]
                bases.append(f"https://cdn.jsdelivr.net/gh/{repo}@{latest_tag}")
    except Exception:
        pass

    # 2. 兜底镜像
    bases.append(f"https://cdn.jsdelivr.net/gh/{repo}@main")
    bases.append(f"https://raw.githubusercontent.com/{repo}/main")
    return bases


def _fetch_remote_manifest(timeout: int = 8) -> tuple[str | None, dict | None, str]:
    last_err = "暂未发现线上更新源"
    best_base, best_manifest = None, None
    custom = os.getenv("ZOE_UPDATE_URL", "").strip().rstrip("/")
    for base in _resolve_candidate_bases():
        url = f"{base}/manifest.json"
        try:
            r = network.get(url, timeout=timeout)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict) and "version" in data and "files" in data:
                    if custom and base == custom:
                        return base, data, ""
                    rank = (_parse_ver(data["version"]), int(data.get("build", 0)))
                    previous = (_parse_ver(best_manifest["version"]), int(best_manifest.get("build", 0))) if best_manifest else None
                    if previous is None or rank > previous:
                        best_base, best_manifest = base, data
            elif r.status_code == 404:
                last_err = "更新仓库尚未发布首个热更新包"
        except Exception as e:
            last_err = network.explain_error(e)
    return (best_base, best_manifest, "") if best_manifest else (None, None, last_err)


def check_for_update(root_dir: Path, *, _include_manifest: bool = False) -> dict:
    root = Path(root_dir)
    local_info = get_local_version(root)
    base, manifest, err = _fetch_remote_manifest()
    if not manifest or not base:
        return {
            "ok": False,
            "has_update": False,
            "current_version": local_info["version"],
            "current_build": local_info["build"],
            "message": err,
        }

    rem_ver = str(manifest.get("version", "0.0.0"))
    rem_build = int(manifest.get("build", 0))
    is_newer = (_parse_ver(rem_ver) > _parse_ver(local_info["version"])) or (rem_build > local_info["build"])

    changed = []
    files_map = manifest.get("files", {})
    patch_dir = get_live_patch_dir()
    for rel, expected_sha in files_map.items():
        if not _is_safe_relpath(rel):
            continue
        patched_file = patch_dir / rel
        local_file = patched_file if patched_file.exists() else (root / rel)
        if not local_file.exists() or _sha256_file(local_file) != expected_sha:
            changed.append(rel)

    has_update = is_newer and len(changed) > 0
    result = {
        "ok": True,
        "has_update": has_update,
        "base_url": base,
        "current_version": local_info["version"],
        "current_build": local_info["build"],
        "latest_version": rem_ver,
        "latest_build": rem_build,
        "notes": manifest.get("notes", ""),
        "changed_count": len(changed),
        "changed_files": changed,
    }
    if _include_manifest:
        result["_manifest"] = manifest
    return result


def apply_update(root_dir: Path) -> dict:
    root = Path(root_dir).resolve()
    info = check_for_update(root, _include_manifest=True)
    if not info.get("ok"):
        return {"ok": False, "message": info.get("message", "无法连接更新源")}
    if not info.get("has_update"):
        return {
            "ok": True,
            "updated": False,
            "version": info["current_version"],
            "needs_restart": False,
            "message": f"当前已是最新版本 v{info['current_version']}",
        }

    base = info["base_url"]
    # 清单与下载地址来自同一次检测，避免镜像缓存变化导致版本混用。
    manifest = info["_manifest"]

    target_root = root if _is_dir_writable(root) else get_live_patch_dir()
    target_root.mkdir(parents=True, exist_ok=True)
    target_root = target_root.resolve()

    files_map = manifest.get("files", {})
    staging = Path.home() / ".zoe" / ".update_staging"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    downloaded: list[tuple[str, Path]] = []
    try:
        for rel in info["changed_files"]:
            if not _is_safe_relpath(rel):
                continue
            expected_sha = files_map.get(rel, "")
            url = f"{base}/{rel}"
            r = network.get(url, timeout=20)
            if r.status_code != 200:
                raise RuntimeError(f"下载 {rel} 失败 (HTTP {r.status_code})")
            content = r.content
            if expected_sha:
                actual_sha = hashlib.sha256(content).hexdigest()
                if actual_sha != expected_sha:
                    raise RuntimeError(f"文件 {rel} 完整性校验失败，已中止更新")
            stage_target = (staging / rel).resolve()
            if not str(stage_target).startswith(str(staging.resolve())):
                raise RuntimeError(f"非法路径拦截: {rel}")
            stage_target.parent.mkdir(parents=True, exist_ok=True)
            stage_target.write_bytes(content)
            downloaded.append((rel, stage_target))

        # 全部下载并通过 SHA256 校验后，再原子写入目标目录（应用内或 ~/.zoe/live_patch）
        needs_restart = False
        for rel, src in downloaded:
            dest = (target_root / rel).resolve()
            if not str(dest).startswith(str(target_root)):
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            if rel.endswith(".py") or rel == "config.yaml":
                needs_restart = True

        # 写入新版 version.json
        new_ver = {
            "version": str(manifest.get("version", info["latest_version"])),
            "build": int(manifest.get("build", info["latest_build"])),
            "updated_at": manifest.get("updated_at", ""),
            "notes": manifest.get("notes", ""),
        }
        (target_root / "version.json").write_text(json.dumps(new_ver, ensure_ascii=False, indent=2), encoding="utf-8")

        return {
            "ok": True,
            "updated": True,
            "version": new_ver["version"],
            "build": new_ver["build"],
            "notes": new_ver["notes"],
            "updated_files": [rel for rel, _ in downloaded],
            "needs_restart": needs_restart,
            "message": f"已更新至 v{new_ver['version']}",
        }
    except PermissionError as pe:
        return {
            "ok": False,
            "message": f"更新目录无写入权限（请先将 Zoe 拖入「应用程序」后重试）：{pe}",
        }
    except Exception as e:
        return {"ok": False, "message": f"热更新失败：{e}"}
    finally:
        shutil.rmtree(staging, ignore_errors=True)
