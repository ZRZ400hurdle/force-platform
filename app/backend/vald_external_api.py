"""
VALD External ForceDecks API Server-Side Adapter & Mock Contract (V15).

IMPORTANT STATUS & BOUNDARY:
  - production_api_status = "mock_contract_only_not_connected"
  - NO live network calls are executed unless an explicit HTTP transport callable
    is injected by an authorized server operator after completing the VALD API
    License Agreement and obtaining tenant credentials.
  - Raw force-time recording retrieval is DISABLED BY DEFAULT
    (`enable_raw_recording_fetch=False`) until separate authorization and scope
    are formally approved.

Design targets (per VALD External ForceDecks API & March 2026 OAuth updates):
  - Region routing (au / eu / us / sandbox)
  - OAuth2 Client Credentials with `audience="vald-api-external"`, env/vault loader
    (never hardcoded or logged), expiry-aware token cache, 401/403 actionable errors
  - Incremental `modifiedFromUtc` sync with same-timestamp overlap deduplication,
    HTTP 204 No Content empty-page handling, stalled-cursor protection, 429 Retry-After
    exponential backoff, restartable cursor serialization, and withdrawal/revision handling
  - Official ResultDefinition unit scaling applied strictly ONCE (idempotent guard)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import os
from typing import Any, Callable

ADAPTER_NAME = "vald_external_forcedecks_api"
ADAPTER_VERSION = "0.1.0-mock-contract"
PRODUCTION_API_STATUS = "mock_contract_only_not_connected"
REQUIRED_OAUTH_AUDIENCE = "vald-api-external"

MISSING_PREREQUISITES: tuple[str, ...] = (
    "VALD API License Agreement (with authorized customer/partner representative)",
    "Authorized tenant_id and OAuth2 client_id / client_secret (stored in env/vault only)",
    "Confirmed VALD API region (au / eu / us)",
    "Authorized real paired ForceDecks results, raw recordings, and official resultDefinitions",
    "Separate scope authorization before enabling raw recording downloads",
)

REGION_BASE_URLS: dict[str, str] = {
    "au": "https://prd-aue-api-extforcedecks.valdperformance.com",
    "eu": "https://prd-euw-api-extforcedecks.valdperformance.com",
    "us": "https://prd-use-api-extforcedecks.valdperformance.com",
    "sandbox": "https://sandbox.invalid/vald-external-forcedecks",
}

REGION_TOKEN_URLS: dict[str, str] = {
    "au": "https://security.valdperformance.com/connect/token",
    "eu": "https://security.valdperformance.com/connect/token",
    "us": "https://security.valdperformance.com/connect/token",
    "sandbox": "https://sandbox.invalid/connect/token",
}


class ValdApiError(RuntimeError):
    """Base error for VALD External API adapter failures."""


class ValdAuthError(ValdApiError):
    """Raised on 401 Unauthorized / 403 Forbidden or missing credentials."""

    def __init__(self, status_code: int, message: str, *, remediation: str = "") -> None:
        super().__init__(message)
        self.status_code = int(status_code)
        self.remediation = remediation


class ValdRateLimitError(ValdApiError):
    """Raised when HTTP 429 retries are exhausted."""


class ValdCursorStalledError(ValdApiError):
    """Raised when pagination fails to advance modifiedFromUtc/watermark across retries."""


class ValdRawRecordingDisabledError(ValdApiError):
    """Raised when raw recording download is requested while feature flag is OFF."""


@dataclass(frozen=True)
class MockHttpResponse:
    """Minimal transport response contract for deterministic mock & live HTTP adapters."""

    status_code: int
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)


TransportFn = Callable[[str, str, dict[str, str], dict[str, Any] | None], MockHttpResponse]


@dataclass
class ValdApiConfig:
    region: str
    tenant_id: str
    client_id: str
    client_secret: str
    audience: str = REQUIRED_OAUTH_AUDIENCE
    enable_raw_recording_fetch: bool = False  # Default OFF per V15!
    token_refresh_skew_sec: int = 60
    max_retries_429: int = 4
    base_backoff_sec: float = 0.5
    max_backoff_sec: float = 30.0
    max_stalled_pages: int = 2

    def __post_init__(self) -> None:
        reg = str(self.region or "").strip().lower()
        if reg not in REGION_BASE_URLS:
            raise ValueError(f"不支持的 VALD API 区域 {self.region!r}（允许：{', '.join(sorted(REGION_BASE_URLS))}）。")
        self.region = reg
        if not str(self.tenant_id or "").strip():
            raise ValueError("缺少 tenant_id。")
        if not str(self.client_id or "").strip() or not str(self.client_secret or "").strip():
            raise ValueError("缺少 OAuth2 client_id 或 client_secret（须通过环境变量或安全密钥库注入）。")
        if str(self.audience or "").strip() != REQUIRED_OAUTH_AUDIENCE:
            raise ValueError(f"OAuth2 audience 必须为 {REQUIRED_OAUTH_AUDIENCE!r}。")

    @property
    def base_url(self) -> str:
        return REGION_BASE_URLS[self.region]

    @property
    def token_url(self) -> str:
        return REGION_TOKEN_URLS[self.region]

    def __repr__(self) -> str:
        return (
            f"ValdApiConfig(region={self.region!r}, tenant_id={self.tenant_id!r}, "
            f"client_id='<redacted>', client_secret='<redacted>', audience={self.audience!r}, "
            f"enable_raw_recording_fetch={self.enable_raw_recording_fetch!r})"
        )

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "ValdApiConfig":
        src = os.environ if env is None else env
        raw_flag = str(src.get("VALD_ENABLE_RAW_RECORDING", "false")).strip().lower() in ("1", "true", "yes")
        return cls(
            region=src.get("VALD_REGION", ""),
            tenant_id=src.get("VALD_TENANT_ID", ""),
            client_id=src.get("VALD_CLIENT_ID", ""),
            client_secret=src.get("VALD_CLIENT_SECRET", ""),
            audience=src.get("VALD_OAUTH_AUDIENCE", REQUIRED_OAUTH_AUDIENCE),
            enable_raw_recording_fetch=raw_flag,
        )


@dataclass
class SyncCursor:
    """Restartable incremental sync cursor tracking watermark + identical-timestamp test IDs."""

    modified_from_utc: str
    seen_ids_at_watermark: list[str] = field(default_factory=list)
    pages_fetched: int = 0
    total_tests_synced: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "modified_from_utc": self.modified_from_utc,
            "seen_ids_at_watermark": sorted(set(self.seen_ids_at_watermark)),
            "pages_fetched": int(self.pages_fetched),
            "total_tests_synced": int(self.total_tests_synced),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyncCursor":
        return cls(
            modified_from_utc=str(data["modified_from_utc"]),
            seen_ids_at_watermark=list(data.get("seen_ids_at_watermark") or []),
            pages_fetched=int(data.get("pages_fetched") or 0),
            total_tests_synced=int(data.get("total_tests_synced") or 0),
        )


class ResultDefinitionRegistry:
    """
    Holds official VALD resultDefinitions and applies unit/scale conversion EXACTLY ONCE.
    Never double-scales records that already carry `unit_scaled=True`.
    """

    def __init__(self, definitions: list[dict[str, Any]] | None = None) -> None:
        self._by_id: dict[str, dict[str, Any]] = {}
        self._by_string: dict[str, dict[str, Any]] = {}
        for item in definitions or ():
            self.register(item)

    def register(self, definition: dict[str, Any]) -> None:
        rid = str(definition.get("resultId") or "").strip()
        rstr = str(definition.get("resultIdString") or "").strip().upper()
        entry = {
            "resultId": rid,
            "resultIdString": rstr,
            "resultName": str(definition.get("resultName") or rstr or rid),
            "raw_unit": str(definition.get("unit") or ""),
            "canonical_unit": str(definition.get("canonicalUnit") or definition.get("unit") or ""),
            "scale_factor": float(definition.get("scaleFactor", 1.0)),
            "version": str(definition.get("version") or "mock-v1"),
        }
        if not math.isfinite(entry["scale_factor"]) or entry["scale_factor"] == 0.0:
            raise ValueError(f"resultDefinition scaleFactor 非法: {entry['scale_factor']!r}")
        if rid:
            self._by_id[rid] = entry
        if rstr:
            self._by_string[rstr] = entry

    def resolve(self, *, result_id: str | None = None, result_id_string: str | None = None) -> dict[str, Any] | None:
        if result_id is not None and str(result_id).strip() in self._by_id:
            return self._by_id[str(result_id).strip()]
        if result_id_string is not None and str(result_id_string).strip().upper() in self._by_string:
            return self._by_string[str(result_id_string).strip().upper()]
        return None

    def normalize_result_once(self, result_record: dict[str, Any]) -> dict[str, Any]:
        out = dict(result_record)
        if out.get("unit_scaled") is True:
            return out
        defn = self.resolve(
            result_id=out.get("resultId"),
            result_id_string=out.get("resultIdString"),
        )
        raw_val = out.get("value")
        if defn is None or raw_val is None:
            out["unit_scaled"] = False
            out["definition_matched"] = defn is not None
            return out
        val_f = float(raw_val)
        if not math.isfinite(val_f):
            raise ValueError(f"结果值非有限数: {raw_val!r}")
        out["raw_value"] = val_f
        out["raw_unit"] = defn["raw_unit"]
        out["canonical_value"] = round(val_f * defn["scale_factor"], 6)
        out["canonical_unit"] = defn["canonical_unit"]
        out["scale_factor_applied"] = defn["scale_factor"]
        out["definition_version"] = defn["version"]
        out["definition_matched"] = True
        out["unit_scaled"] = True
        return out


def _parse_iso_utc(ts: str) -> datetime:
    s = str(ts or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ValdExternalApiAdapter:
    """
    Server-side VALD External ForceDecks API client with strict mock-transport boundary.
    No real network calls are ever made unless an explicit transport is supplied.
    """

    def __init__(
        self,
        config: ValdApiConfig,
        *,
        transport: TransportFn | None = None,
        clock_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
        result_definitions: ResultDefinitionRegistry | None = None,
    ) -> None:
        if transport is None:
            raise ValdApiError(
                "未注入受控传输层 transport；本适配器默认不发起真实外网请求，正式连接须先取得 VALD API License Agreement 与授权凭据。"
            )
        self.config = config
        self._transport = transport
        self._clock = clock_fn or (lambda: datetime.now(timezone.utc).timestamp())
        self._sleep = sleep_fn or (lambda _sec: None)
        self.result_definitions = result_definitions or ResultDefinitionRegistry()
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0
        self.token_fetch_count: int = 0
        self.sleep_history: list[float] = []

    def contract_status(self) -> dict[str, Any]:
        return {
            "adapter": ADAPTER_NAME,
            "adapter_version": ADAPTER_VERSION,
            "production_api_status": PRODUCTION_API_STATUS,
            "region": self.config.region,
            "base_url": self.config.base_url,
            "oauth_audience": self.config.audience,
            "raw_recording_enabled": self.config.enable_raw_recording_fetch,
            "missing_prerequisites": list(MISSING_PREREQUISITES),
        }

    def get_access_token(self, *, force_refresh: bool = False) -> str:
        now = float(self._clock())
        if (
            not force_refresh
            and self._cached_token
            and now < (self._token_expires_at - self.config.token_refresh_skew_sec)
        ):
            return self._cached_token
        resp = self._transport(
            "POST",
            self.config.token_url,
            {"Content-Type": "application/x-www-form-urlencoded"},
            {
                "grant_type": "client_credentials",
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "audience": self.config.audience,
            },
        )
        if resp.status_code in (401, 403):
            raise ValdAuthError(
                resp.status_code,
                f"VALD OAuth2 令牌获取被拒绝 (HTTP {resp.status_code})。",
                remediation="请核对 client_id/client_secret、audience='vald-api-external' 及租户授权状态。",
            )
        if resp.status_code != 200 or not isinstance(resp.body, dict) or not resp.body.get("access_token"):
            raise ValdApiError(f"VALD OAuth2 令牌响应异常 (HTTP {resp.status_code})。")
        token = str(resp.body["access_token"])
        expires_in = float(resp.body.get("expires_in", 3600))
        self._cached_token = token
        self._token_expires_at = now + max(1.0, expires_in)
        self.token_fetch_count += 1
        return token

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> MockHttpResponse:
        token = self.get_access_token()
        retried_auth = False
        attempt_429 = 0
        while True:
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            }
            resp = self._transport(method, url, headers, params)
            if resp.status_code == 401 and not retried_auth:
                retried_auth = True
                token = self.get_access_token(force_refresh=True)
                continue
            if resp.status_code == 401:
                raise ValdAuthError(
                    401,
                    "VALD External API 认证失败 (HTTP 401 Unauthorized)。",
                    remediation="令牌已过期或无效，请核对 OAuth2 client credentials 与 audience='vald-api-external'。",
                )
            if resp.status_code == 403:
                raise ValdAuthError(
                    403,
                    "VALD External API 权限不足 (HTTP 403 Forbidden)。",
                    remediation="请向授权组织管理员核实 tenantId、区域路由及端点授权范围。",
                )
            if resp.status_code == 429:
                attempt_429 += 1
                if attempt_429 > self.config.max_retries_429:
                    raise ValdRateLimitError(f"VALD External API 触发限流 (HTTP 429)，已达最大重试次数 {self.config.max_retries_429}。")
                retry_hdr = resp.headers.get("Retry-After") or resp.headers.get("retry-after")
                if retry_hdr is not None:
                    try:
                        wait_s = max(0.0, float(retry_hdr))
                    except ValueError:
                        wait_s = min(self.config.max_backoff_sec, self.config.base_backoff_sec * (2 ** (attempt_429 - 1)))
                else:
                    wait_s = min(self.config.max_backoff_sec, self.config.base_backoff_sec * (2 ** (attempt_429 - 1)))
                self.sleep_history.append(wait_s)
                self._sleep(wait_s)
                continue
            if resp.status_code not in (200, 204):
                raise ValdApiError(f"VALD External API 请求失败 (HTTP {resp.status_code})。")
            return resp

    def sync_tests_incremental(
        self,
        cursor: SyncCursor,
        *,
        existing_store: dict[str, dict[str, Any]] | None = None,
        max_pages: int = 50,
    ) -> dict[str, Any]:
        """
        Incrementally pulls modified tests using `modifiedFromUtc` with:
          - Same-timestamp overlap deduplication via `(modifiedDateUtc, testId)` watermark
          - HTTP 204 No Content clean termination
          - Stalled cursor guard (`ValdCursorStalledError`)
          - Revisions / corrections / withdrawals reconciled idempotently into `store`
          - Official ResultDefinition single-pass unit scaling
        """
        store: dict[str, dict[str, Any]] = {} if existing_store is None else existing_store
        cur_wm = cursor.modified_from_utc
        cur_wm_dt = _parse_iso_utc(cur_wm)
        seen_at_wm = set(cursor.seen_ids_at_watermark)
        stalled_hits = 0
        synced_this_run = 0
        withdrawn_this_run = 0
        revised_this_run = 0
        duplicates_skipped = 0
        pages_this_run = 0

        for _ in range(max_pages):
            resp = self._request_with_retry(
                "GET",
                f"{self.config.base_url}/tests",
                params={"tenantId": self.config.tenant_id, "modifiedFromUtc": cur_wm},
            )
            pages_this_run += 1
            cursor.pages_fetched += 1

            if resp.status_code == 204:
                break
            body = resp.body if isinstance(resp.body, dict) else {}
            tests = body.get("tests") if isinstance(body.get("tests"), list) else []
            if not tests:
                break

            page_new_or_advanced = False
            max_dt = cur_wm_dt
            max_str = cur_wm
            next_seen_at_max = set(seen_at_wm)

            for raw_test in tests:
                tid = str(raw_test.get("testId") or "").strip()
                mod_raw = str(raw_test.get("modifiedDateUtc") or raw_test.get("recordedDateUtc") or "").strip()
                if not tid or not mod_raw:
                    continue
                mod_dt = _parse_iso_utc(mod_raw)
                # Overlap & identical-timestamp dedup
                if mod_dt < cur_wm_dt:
                    duplicates_skipped += 1
                    continue
                if mod_dt == cur_wm_dt and tid in seen_at_wm:
                    duplicates_skipped += 1
                    continue

                page_new_or_advanced = True
                if mod_dt > max_dt:
                    max_dt = mod_dt
                    max_str = mod_raw
                    next_seen_at_max = {tid}
                elif mod_dt == max_dt:
                    next_seen_at_max.add(tid)

                is_withdrawn = bool(raw_test.get("isDeleted")) or str(raw_test.get("status") or "").strip().lower() in (
                    "deleted", "withdrawn", "void", "cancelled",
                )
                norm_results = [
                    self.result_definitions.normalize_result_once(r)
                    for r in (raw_test.get("results") or [])
                    if isinstance(r, dict)
                ]
                prev = store.get(tid)
                record = {
                    "tenant_id": self.config.tenant_id,
                    "region": self.config.region,
                    "test_id": tid,
                    "profile_id": str(raw_test.get("profileId") or ""),
                    "test_type": str(raw_test.get("testType") or ""),
                    "modified_utc": mod_raw,
                    "recorded_utc": str(raw_test.get("recordedDateUtc") or mod_raw),
                    "status": "withdrawn" if is_withdrawn else "active",
                    "results": [] if is_withdrawn else norm_results,
                    "revision_count": (int(prev.get("revision_count", 0)) + 1) if prev else 1,
                    "prior_modified_utc": prev.get("modified_utc") if prev else None,
                    "production_api_status": PRODUCTION_API_STATUS,
                }
                if prev is not None and not is_withdrawn:
                    revised_this_run += 1
                if is_withdrawn:
                    withdrawn_this_run += 1
                store[tid] = record
                synced_this_run += 1
                cursor.total_tests_synced += 1

            has_more = bool(body.get("hasMore", False))
            if not page_new_or_advanced:
                stalled_hits += 1
                if stalled_hits >= self.config.max_stalled_pages:
                    raise ValdCursorStalledError(
                        f"同步游标停滞：连续 {stalled_hits} 页未推进 modifiedFromUtc={cur_wm!r}，已安全终止以避免死循环。"
                    )
                if not has_more:
                    break
            else:
                stalled_hits = 0
                cur_wm = max_str
                cur_wm_dt = max_dt
                seen_at_wm = next_seen_at_max
                cursor.modified_from_utc = cur_wm
                cursor.seen_ids_at_watermark = sorted(seen_at_wm)
                if not has_more:
                    break

        return {
            "production_api_status": PRODUCTION_API_STATUS,
            "cursor": cursor.to_dict(),
            "pages_this_run": pages_this_run,
            "synced_this_run": synced_this_run,
            "revised_this_run": revised_this_run,
            "withdrawn_this_run": withdrawn_this_run,
            "duplicates_skipped": duplicates_skipped,
            "active_tests_in_store": sum(1 for v in store.values() if v["status"] == "active"),
            "withdrawn_tests_in_store": sum(1 for v in store.values() if v["status"] == "withdrawn"),
        }

    def fetch_raw_recording(self, test_id: str) -> dict[str, Any]:
        """
        Raw recording path is strictly gated behind `enable_raw_recording_fetch=True` (default OFF).
        """
        if not self.config.enable_raw_recording_fetch:
            raise ValdRawRecordingDisabledError(
                "原始力曲线录制拉取开关默认关闭（enable_raw_recording_fetch=False）；须在取得 VALD 原始录制单独授权并确认实测范围后再显式启用。"
            )
        tid = str(test_id or "").strip()
        if not tid:
            raise ValueError("请提供 test_id。")
        resp = self._request_with_retry(
            "GET",
            f"{self.config.base_url}/tests/{tid}/recording",
            params={"tenantId": self.config.tenant_id},
        )
        if resp.status_code == 204 or not resp.body:
            return {"test_id": tid, "available": False, "production_api_status": PRODUCTION_API_STATUS}
        return {
            "test_id": tid,
            "available": True,
            "recording": resp.body,
            "production_api_status": PRODUCTION_API_STATUS,
        }
