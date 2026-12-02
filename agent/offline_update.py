"""无需外网的运行代码更新；先校验整个包，写入失败时恢复原文件。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path

from .updater import _is_safe_relpath, _parse_ver, get_local_version


def apply_offline_update(root_dir, package_path, *, check_only=False):
    root = Path(root_dir).resolve()
    try:
        with zipfile.ZipFile(package_path) as archive:
            infos = archive.infolist()
            names = [i.filename for i in infos]
            if len(names) != len(set(names)) or sum(i.file_size for i in infos) > 32 * 1024 * 1024:
                raise ValueError("更新包存在重复文件或超过大小限制")
            if any(stat.S_ISLNK(i.external_attr >> 16) for i in infos):
                raise ValueError("更新包不允许包含符号链接")
            manifest = json.loads(archive.read("manifest.json"))
            files = manifest["files"]
            if not isinstance(files, dict) or "version.json" not in files or not files or len(files) > 500:
                raise ValueError("更新清单缺少必需文件或格式错误")
            if set(names) != set(files) | {"manifest.json"}:
                raise ValueError("更新包文件与清单不一致")
            payload = {}
            for rel, expected in files.items():
                if not _is_safe_relpath(rel) or rel.startswith("/") or rel == "config.yaml":
                    raise ValueError("更新包包含不允许覆盖的路径")
                dest = (root / rel).resolve()
                if root not in dest.parents:
                    raise ValueError("更新目标超出软件目录")
                if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
                    raise ValueError("更新清单缺少有效完整性校验")
                content = archive.read(rel)
                if hashlib.sha256(content).hexdigest() != expected:
                    raise ValueError("更新文件完整性校验失败，未写入任何文件")
                payload[rel] = content
        version = json.loads(payload["version.json"])
        if (version["version"], version["build"]) != (manifest["version"], manifest["build"]):
            raise ValueError("更新包版本信息不一致")
        current = get_local_version(root)
        if _parse_ver(version["version"]) < _parse_ver(current["version"]) or int(version["build"]) < current["build"]:
            raise ValueError("不能使用旧版更新包覆盖当前版本")
        if check_only:
            return {"ok": True, "version": version["version"], "files_verified": len(payload), "updated": False}
        with tempfile.TemporaryDirectory(prefix="zoe-offline-") as temp:
            staging = Path(temp)
            backups = {}
            written = []
            try:
                for rel, content in payload.items():
                    dest = root / rel
                    backups[rel] = dest.read_bytes() if dest.exists() else None
                    source = staging / rel
                    source.parent.mkdir(parents=True, exist_ok=True)
                    source.write_bytes(content)
                for rel in payload:
                    dest = root / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    written.append(rel)
                    shutil.copy2(staging / rel, dest)
            except Exception:
                for rel in reversed(written):
                    dest = root / rel
                    if backups[rel] is None:
                        dest.unlink(missing_ok=True)
                    else:
                        dest.write_bytes(backups[rel])
                raise
        return {"ok": True, "updated": True, "version": version["version"],
                "files_verified": len(payload), "needs_restart": True,
                "message": "离线更新已完成，请重新打开 Zoe。"}
    except PermissionError:
        return {"ok": False, "message": "软件目录不可写，请将 Zoe 复制到应用程序或其他可写目录后重试。"}
    except Exception as error:
        detail = str(error) if isinstance(error, ValueError) else "更新包无法读取或写入失败，已尝试恢复原文件"
        return {"ok": False, "message": "离线更新失败：" + detail}
