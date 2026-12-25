"""
Public Demo Sample Whitelist & Release Artifact Guard (V04).

Enforces an explicit allowlist of synthetic-only sample files for public/demo
distributions and scans staged release trees, Dockerfiles, and offline HTML
artifacts for non-whitelisted files, personal/school tokens, contact patterns,
and unexpected runtime database/secret files.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

# Explicit allowlist of synthetic-only files permitted in public/demo packages & Docker images.
# Any sample_data file outside this list MUST NOT be bundled automatically.
DEMO_SAMPLE_WHITELIST: tuple[str, ...] = (
    "cmj_standards.csv",
    "hardware_api_payloads.json",
    "raw_waveform_1000hz_demo.csv",
    "synthetic_vendor_export_fd_style.csv",
    "template_empty.csv",
)

FORBIDDEN_RELEASE_TOKENS: tuple[str, ...] = (
    "熊教练",
    "ATH_XIONG",
    "西南大学附中",
    "xiong_coach",
)

FORBIDDEN_RELEASE_EXTENSIONS: frozenset[str] = frozenset(
    {".db", ".sqlite", ".sqlite3", ".log", ".env", ".key", ".pem", ".p12", ".pfx", ".bak"}
)

_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)\d{3,4}-\d{7,8}(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CN_ID_RE = re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")
_ALLOWED_SYNTHETIC_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "invalid")

_SCANNABLE_TEXT_EXTS = frozenset({".html", ".htm", ".json", ".csv", ".txt", ".md", ".js", ".css", ".py"})


def scan_text_for_release_leaks(text: str, *, context: str = "", allow_rfc2606_emails: bool = False) -> list[dict[str, Any]]:
    """Checks text content for forbidden personal/school tokens, phone numbers, emails, and ID patterns."""
    violations: list[dict[str, Any]] = []
    if not text:
        return violations
    for tok in FORBIDDEN_RELEASE_TOKENS:
        if tok in text:
            violations.append({
                "code": "FORBIDDEN_TOKEN",
                "context": context,
                "detail": f"命中禁止发布的个人/队伍标识片段（长度 {len(tok)}）",
            })
    if _PHONE_RE.search(text):
        violations.append({
            "code": "PHONE_PATTERN_DETECTED",
            "context": context,
            "detail": "检测到疑似手机号或座机号模式",
        })
    if _CN_ID_RE.search(text):
        violations.append({
            "code": "NATIONAL_ID_PATTERN_DETECTED",
            "context": context,
            "detail": "检测到疑似 18 位证件号模式",
        })
    for m in _EMAIL_RE.finditer(text):
        addr = m.group(0).lower()
        domain = addr.rsplit("@", 1)[-1]
        if allow_rfc2606_emails and domain in _ALLOWED_SYNTHETIC_EMAIL_DOMAINS:
            continue
        violations.append({
            "code": "EMAIL_PATTERN_DETECTED",
            "context": context,
            "detail": f"检测到邮箱地址域 {domain}",
        })
        break
    return violations


def verify_sample_directory_against_whitelist(sample_dir: Path) -> dict[str, Any]:
    """Audits a sample_data directory against DEMO_SAMPLE_WHITELIST."""
    sample_dir = Path(sample_dir)
    whitelist = set(DEMO_SAMPLE_WHITELIST)
    existing = sorted(p.name for p in sample_dir.iterdir() if p.is_file()) if sample_dir.is_dir() else []
    allowed = [name for name in existing if name in whitelist]
    non_whitelisted = [name for name in existing if name not in whitelist]
    missing = sorted(whitelist - set(existing))
    content_violations: list[dict[str, Any]] = []
    for name in allowed:
        p = sample_dir / name
        if p.suffix.lower() in _SCANNABLE_TEXT_EXTS:
            content_violations.extend(
                scan_text_for_release_leaks(p.read_text(encoding="utf-8", errors="ignore"), context=f"sample_data/{name}")
            )
    return {
        "whitelist": list(DEMO_SAMPLE_WHITELIST),
        "allowed_files": allowed,
        "non_whitelisted_files": non_whitelisted,
        "missing_whitelisted_files": missing,
        "whitelisted_content_violations": content_violations,
        "whitelist_clean": (len(missing) == 0 and len(content_violations) == 0),
    }


def extract_offline_html_embedded_json(html_text: str) -> dict[str, Any] | None:
    """Extracts embedded JSON snapshot from read-only offline HTML exports when present."""
    # Support both <script id="offline-data" type="application/json">...</script>
    # and window.__OFFLINE_DATA__ = {...}; formats produced by offline.js.
    m = re.search(
        r'<script[^>]*id=["\']offline-data["\'][^>]*>(.*?)</script>',
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if m:
        raw = m.group(1).strip()
        if raw:
            try:
                obj = json.loads(raw)
                return obj if isinstance(obj, dict) else {"data": obj}
            except json.JSONDecodeError:
                return None
    m2 = re.search(r"__OFFLINE_DATA__\s*=\s*(\{.*?\})\s*;", html_text, flags=re.DOTALL)
    if m2:
        try:
            obj = json.loads(m2.group(1))
            return obj if isinstance(obj, dict) else {"data": obj}
        except json.JSONDecodeError:
            return None
    return None


def verify_offline_html(html_text: str, *, context: str = "offline_demo.html") -> dict[str, Any]:
    """Verifies an offline HTML demo file (both outer HTML and embedded JSON payload)."""
    violations = scan_text_for_release_leaks(html_text, context=context)
    embedded = extract_offline_html_embedded_json(html_text)
    athlete_count = 0
    non_demo_athletes: list[str] = []
    if isinstance(embedded, dict):
        embedded_str = json.dumps(embedded, ensure_ascii=False)
        violations.extend(scan_text_for_release_leaks(embedded_str, context=f"{context}#embedded_json"))
        squad = embedded.get("squad") if isinstance(embedded.get("squad"), dict) else {}
        roster = squad.get("roster") if isinstance(squad.get("roster"), list) else []
        athlete_count = len(roster)
        for item in roster:
            ath = item.get("athlete") if isinstance(item, dict) else None
            if isinstance(ath, dict):
                origin = str(ath.get("data_origin") or "").strip().lower()
                if origin and origin != "demo":
                    non_demo_athletes.append(str(ath.get("id") or "unknown"))
        if non_demo_athletes:
            violations.append({
                "code": "NON_DEMO_ATHLETE_IN_OFFLINE_HTML",
                "context": f"{context}#embedded_json",
                "detail": f"离线演示网页包含非 demo 来源记录（数量 {len(non_demo_athletes)}）",
            })
    return {
        "passed": len(violations) == 0,
        "has_embedded_json": embedded is not None,
        "athlete_count": athlete_count,
        "violations": violations,
    }


def verify_dockerfile_sample_copies(dockerfile_path: Path) -> dict[str, Any]:
    """Ensures Dockerfile never blindly copies the entire sample_data directory."""
    text = Path(dockerfile_path).read_text(encoding="utf-8")
    violations: list[dict[str, Any]] = []
    lines = text.splitlines()
    for idx, line in enumerate(lines, start=1):
        st = line.strip()
        if not st or st.startswith("#"):
            continue
        if re.match(r"^COPY\s+sample_data/?\s+", st, flags=re.IGNORECASE):
            violations.append({
                "code": "DOCKERFILE_BLANKET_SAMPLE_COPY",
                "context": f"Dockerfile:{idx}",
                "detail": "Dockerfile 禁止整目录复制 sample_data，必须按白名单逐文件复制合成样本。",
            })
        for tok in FORBIDDEN_RELEASE_TOKENS:
            if tok in st:
                violations.append({
                    "code": "FORBIDDEN_TOKEN",
                    "context": f"Dockerfile:{idx}",
                    "detail": "Dockerfile 引用了非白名单个人/队伍样本文件。",
                })
    # Also verify every sample_data/<file> mentioned in COPY belongs to DEMO_SAMPLE_WHITELIST
    whitelist = set(DEMO_SAMPLE_WHITELIST)
    copied_samples = sorted(set(re.findall(r"sample_data/([^\s\\]+)", text)))
    for fname in copied_samples:
        if fname not in whitelist:
            violations.append({
                "code": "DOCKERFILE_NON_WHITELISTED_SAMPLE",
                "context": f"Dockerfile:sample_data/{fname}",
                "detail": f"Dockerfile 复制了不在合成白名单中的文件：{fname}",
            })
    return {
        "passed": len(violations) == 0,
        "copied_samples": copied_samples,
        "violations": violations,
    }


def verify_release_tree(
    release_dir: Path,
    *,
    forbidden_extensions: frozenset[str] = FORBIDDEN_RELEASE_EXTENSIONS,
    forbid_csv: bool = False,
    license_digests: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Scans a staged release directory for forbidden extensions, non-whitelisted samples, and PII/tokens."""
    root = Path(release_dir)
    violations: list[dict[str, Any]] = []
    scanned: list[str] = []
    whitelist = set(DEMO_SAMPLE_WHITELIST)

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        scanned.append(rel)
        ext = path.suffix.lower()
        if ext in forbidden_extensions or (forbid_csv and ext == ".csv"):
            violations.append({
                "code": "FORBIDDEN_FILE_TYPE",
                "context": rel,
                "detail": f"发布目录禁止包含文件类型 {ext}",
            })
            continue
        if rel.startswith("sample_data/") and path.name not in whitelist:
            violations.append({
                "code": "NON_WHITELISTED_SAMPLE",
                "context": rel,
                "detail": f"sample_data 文件 {path.name} 不在公开合成样本白名单内",
            })
        if ext in _SCANNABLE_TEXT_EXTS:
            text = path.read_text(encoding="utf-8", errors="ignore")
            if ext in (".html", ".htm"):
                html_res = verify_offline_html(text, context=rel)
                violations.extend(html_res["violations"])
            else:
                issues = scan_text_for_release_leaks(text, context=rel)
                # Public author addresses are required in some upstream notices. Only accept an
                # exact copy of a build dependency's notice at its intended distribution path.
                expected = (license_digests or {}).get(rel)
                if expected and (rel.startswith("_internal/notices/") or ".dist-info/licenses/" in rel):
                    if hashlib.sha256(path.read_bytes()).hexdigest() == expected:
                        issues = [i for i in issues if i["code"] != "EMAIL_PATTERN_DETECTED"]
                    else:
                        issues.append({"code": "LICENSE_MISMATCH", "context": rel,
                                       "detail": "发布包许可文本与构建依赖原件不一致"})
                violations.extend(issues)

    return {
        "passed": len(violations) == 0,
        "scanned_count": len(scanned),
        "scanned_files": scanned,
        "violations": violations,
    }
