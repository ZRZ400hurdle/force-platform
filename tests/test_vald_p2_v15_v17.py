"""
VALD Partnership Readiness Audit — P2 Remediation Contract & Verification Suite (V15–V17).

All tests use strictly synthetic fixtures and injectable mock HTTP transports.
NO real network calls, NO real credentials, and NO real athlete data are used.

Covers:
  - V15: VALD External API server-side mock adapter contract:
         regions, OAuth2 client_credentials (`audience="vald-api-external"`),
         credential redaction, expiry-aware token cache, 401/403 actionable errors,
         `modifiedFromUtc` same-timestamp & overlap deduplication, HTTP 204 empty page,
         stalled-cursor diagnostic abort, HTTP 429 Retry-After + exponential backoff,
         restartable cursor idempotency, revision/withdrawal reconciliation,
         official ResultDefinition single-pass unit scaling, raw recording flag default OFF
  - V16: CI workflow, dependency lock, version consistency, release_guard checks,
         clean-room partner_launcher.self_test()
  - V17: Synthetic squad benchmark execution & RELEASE_MATRIX.md completeness
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from app.backend import APP_VERSION, release_guard, vald_external_api as api
import benchmark_squad
import partner_launcher


class TestValdP2V15V17(unittest.TestCase):
    def _make_config(self, **overrides) -> api.ValdApiConfig:
        params = dict(
            region="au",
            tenant_id="SYN-TENANT-01",
            client_id="syn-client-id-secret-test",
            client_secret="syn-client-secret-value-test",
        )
        params.update(overrides)
        return api.ValdApiConfig(**params)

    # ------------------------------------------------------------------
    # V15: OAuth2, Region Routing, Credential Redaction, Token Cache, 401/403
    # ------------------------------------------------------------------
    def test_v15_config_regions_env_loader_and_secret_redaction(self) -> None:
        cfg = api.ValdApiConfig.from_env({
            "VALD_REGION": "eu",
            "VALD_TENANT_ID": "SYN-TEN-EU",
            "VALD_CLIENT_ID": "cid-should-not-leak",
            "VALD_CLIENT_SECRET": "csec-should-not-leak",
        })
        self.assertEqual(cfg.region, "eu")
        self.assertIn("prd-euw", cfg.base_url)
        self.assertEqual(cfg.audience, "vald-api-external")
        self.assertFalse(cfg.enable_raw_recording_fetch)
        r = repr(cfg)
        self.assertNotIn("cid-should-not-leak", r)
        self.assertNotIn("csec-should-not-leak", r)

        with self.assertRaises(ValueError):
            self._make_config(region="mars")
        with self.assertRaises(ValueError):
            self._make_config(audience="wrong-audience")
        with self.assertRaises(api.ValdApiError):
            api.ValdExternalApiAdapter(cfg, transport=None)

    def test_v15_oauth_token_cache_expiry_and_401_403_errors(self) -> None:
        now = [1000.0]
        oauth_payloads: list[dict] = []

        def transport(method: str, url: str, headers: dict, body: dict | None) -> api.MockHttpResponse:
            if "connect/token" in url:
                oauth_payloads.append(dict(body or {}))
                return api.MockHttpResponse(200, {"access_token": f"tok-{len(oauth_payloads)}", "expires_in": 300})
            if headers.get("Authorization") == "Bearer tok-forbidden":
                return api.MockHttpResponse(403, {"error": "forbidden"})
            return api.MockHttpResponse(204)

        adapter = api.ValdExternalApiAdapter(
            self._make_config(),
            transport=transport,
            clock_fn=lambda: now[0],
        )
        status = adapter.contract_status()
        self.assertEqual(status["production_api_status"], "mock_contract_only_not_connected")
        self.assertGreaterEqual(len(status["missing_prerequisites"]), 4)

        t1 = adapter.get_access_token()
        t2 = adapter.get_access_token()
        self.assertEqual(t1, t2)
        self.assertEqual(adapter.token_fetch_count, 1)
        self.assertEqual(oauth_payloads[0]["audience"], "vald-api-external")
        self.assertEqual(oauth_payloads[0]["grant_type"], "client_credentials")

        # Advance clock within refresh skew (300 - 60 = 240s -> now=1250 forces refresh)
        now[0] = 1250.0
        t3 = adapter.get_access_token()
        self.assertNotEqual(t3, t1)
        self.assertEqual(adapter.token_fetch_count, 2)

        # 401 on OAuth token endpoint raises actionable ValdAuthError
        def bad_auth(method: str, url: str, headers: dict, body: dict | None) -> api.MockHttpResponse:
            return api.MockHttpResponse(401, {"error": "invalid_client"})

        bad_adapter = api.ValdExternalApiAdapter(self._make_config(), transport=bad_auth)
        with self.assertRaises(api.ValdAuthError) as ctx:
            bad_adapter.get_access_token()
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertIn("vald-api-external", ctx.exception.remediation)

        # 403 on resource endpoint raises actionable ValdAuthError
        def forbidden_transport(method: str, url: str, headers: dict, body: dict | None) -> api.MockHttpResponse:
            if "connect/token" in url:
                return api.MockHttpResponse(200, {"access_token": "tok-ok", "expires_in": 3600})
            return api.MockHttpResponse(403, {"error": "tenant_not_allowed"})

        f_adapter = api.ValdExternalApiAdapter(self._make_config(), transport=forbidden_transport)
        with self.assertRaises(api.ValdAuthError) as fctx:
            f_adapter.sync_tests_incremental(api.SyncCursor(modified_from_utc="2026-12-01T00:00:00Z"))
        self.assertEqual(fctx.exception.status_code, 403)

    # ------------------------------------------------------------------
    # V15: Incremental Sync, Overlap, 204, 429 Backoff, Stalled Cursor,
    #      Restart Idempotency, Withdrawal/Revision, Single Unit Scaling & Raw Flag
    # ------------------------------------------------------------------
    def test_v15_incremental_sync_overlap_204_429_revisions_and_unit_scaling(self) -> None:
        defs = api.ResultDefinitionRegistry([
            {
                "resultId": "1001",
                "resultIdString": "JUMP_HEIGHT_IMP_MOM",
                "resultName": "Jump Height (Imp-Mom)",
                "unit": "m",
                "canonicalUnit": "cm",
                "scaleFactor": 100.0,
                "version": "mock-fd-def-v2",
            }
        ])
        # Single-pass unit scaling guard: calling twice MUST NOT double-scale!
        once = defs.normalize_result_once({"resultId": "1001", "value": 0.42})
        twice = defs.normalize_result_once(once)
        self.assertAlmostEqual(once["canonical_value"], 42.0, places=4)
        self.assertAlmostEqual(twice["canonical_value"], 42.0, places=4)
        self.assertTrue(twice["unit_scaled"])

        pages_served = [0]

        def sync_transport(method: str, url: str, headers: dict, params: dict | None) -> api.MockHttpResponse:
            if "connect/token" in url:
                return api.MockHttpResponse(200, {"access_token": "tok-sync", "expires_in": 3600})
            pages_served[0] += 1
            call_n = pages_served[0]
            # Call 1: HTTP 429 with Retry-After=1.5
            if call_n == 1:
                return api.MockHttpResponse(429, {"error": "rate_limited"}, headers={"Retry-After": "1.5"})
            # Call 2: Page 1 with two tests sharing IDENTICAL modifiedDateUtc
            if call_n == 2:
                return api.MockHttpResponse(200, {
                    "hasMore": True,
                    "tests": [
                        {
                            "testId": "T-101", "profileId": "P-1", "testType": "CMJ",
                            "modifiedDateUtc": "2026-12-10T01:00:00Z",
                            "results": [{"resultId": "1001", "value": 0.40}],
                        },
                        {
                            "testId": "T-102", "profileId": "P-2", "testType": "CMJ",
                            "modifiedDateUtc": "2026-12-10T01:00:00Z",
                            "results": [{"resultId": "1001", "value": 0.44}],
                        },
                    ],
                })
            # Call 3: Page 2 overlaps T-102 at identical timestamp + brings T-103 at same timestamp + revision to T-101 + withdrawal of T-102
            if call_n == 3:
                return api.MockHttpResponse(200, {
                    "hasMore": True,
                    "tests": [
                        {
                            "testId": "T-102", "profileId": "P-2", "testType": "CMJ",
                            "modifiedDateUtc": "2026-12-10T01:00:00Z",  # duplicate overlap at watermark -> skipped!
                            "results": [{"resultId": "1001", "value": 0.44}],
                        },
                        {
                            "testId": "T-103", "profileId": "P-3", "testType": "CMJ",
                            "modifiedDateUtc": "2026-12-10T01:00:00Z",  # NEW test sharing identical timestamp -> MUST NOT DROP!
                            "results": [{"resultId": "1001", "value": 0.39}],
                        },
                        {
                            "testId": "T-101", "profileId": "P-1", "testType": "CMJ",
                            "modifiedDateUtc": "2026-12-10T01:05:00Z",  # revision!
                            "results": [{"resultId": "1001", "value": 0.415}],
                        },
                        {
                            "testId": "T-102", "profileId": "P-2", "testType": "CMJ",
                            "modifiedDateUtc": "2026-12-10T01:06:00Z",
                            "isDeleted": True,  # withdrawal!
                        },
                    ],
                })
            # Call 4+: HTTP 204 No Content clean termination
            return api.MockHttpResponse(204)

        sleeps: list[float] = []
        adapter = api.ValdExternalApiAdapter(
            self._make_config(),
            transport=sync_transport,
            sleep_fn=lambda s: sleeps.append(s),
            result_definitions=defs,
        )
        store: dict[str, dict] = {}
        cursor = api.SyncCursor(modified_from_utc="2026-12-10T00:00:00Z")
        res = adapter.sync_tests_incremental(cursor, existing_store=store)

        self.assertEqual(sleeps, [1.5])
        self.assertEqual(res["duplicates_skipped"], 1)
        self.assertEqual(res["revised_this_run"], 1)
        self.assertEqual(res["withdrawn_this_run"], 1)
        self.assertEqual(res["active_tests_in_store"], 2)  # T-101 (revised) + T-103 (same-timestamp kept!)
        self.assertEqual(res["withdrawn_tests_in_store"], 1)  # T-102 withdrawn
        self.assertAlmostEqual(store["T-101"]["results"][0]["canonical_value"], 41.5, places=3)
        self.assertEqual(store["T-101"]["revision_count"], 2)
        self.assertEqual(store["T-102"]["status"], "withdrawn")
        self.assertEqual(store["T-103"]["status"], "active")

        # Job restart serialization & idempotent re-run gets HTTP 204 and zero duplicates
        saved_cursor = api.SyncCursor.from_dict(res["cursor"])
        res2 = adapter.sync_tests_incremental(saved_cursor, existing_store=store)
        self.assertEqual(res2["synced_this_run"], 0)
        self.assertEqual(res2["active_tests_in_store"], 2)

        # Raw recording flag is OFF by default -> raises ValdRawRecordingDisabledError
        with self.assertRaises(api.ValdRawRecordingDisabledError):
            adapter.fetch_raw_recording("T-101")

        # Stalled cursor guard: repeating the exact same watermark & ID forever aborts cleanly!
        def stalled_transport(method: str, url: str, headers: dict, params: dict | None) -> api.MockHttpResponse:
            if "connect/token" in url:
                return api.MockHttpResponse(200, {"access_token": "tok-stall", "expires_in": 3600})
            return api.MockHttpResponse(200, {
                "hasMore": True,
                "tests": [{"testId": "T-STUCK", "modifiedDateUtc": "2026-12-10T01:00:00Z", "results": []}],
            })

        s_adapter = api.ValdExternalApiAdapter(self._make_config(max_stalled_pages=2), transport=stalled_transport)
        with self.assertRaises(api.ValdCursorStalledError):
            s_adapter.sync_tests_incremental(api.SyncCursor(modified_from_utc="2026-12-10T01:00:00Z", seen_ids_at_watermark=["T-STUCK"]))

    # ------------------------------------------------------------------
    # V16: CI Workflow, Lockfile, Version Consistency & Clean-Room Self-Test
    # ------------------------------------------------------------------
    def test_v16_ci_lockfile_release_guard_and_clean_room_self_test(self) -> None:
        ci_path = ROOT / ".github" / "workflows" / "ci.yml"
        self.assertTrue(ci_path.is_file())
        ci_txt = ci_path.read_text("utf-8")
        self.assertIn("ubuntu-latest", ci_txt)
        self.assertIn("windows-latest", ci_txt)
        self.assertIn("3.11", ci_txt)
        self.assertIn("3.14", ci_txt)
        self.assertIn("unittest discover", ci_txt)
        self.assertIn("node --test", ci_txt)
        self.assertIn("release_guard", ci_txt)

        lock_path = ROOT / "requirements-lock.txt"
        self.assertTrue(lock_path.is_file())
        lock_txt = lock_path.read_text("utf-8")
        for pkg in ("numpy", "scipy", "Pillow"):
            self.assertIn(pkg, lock_txt)

        self.assertTrue(release_guard.verify_dockerfile_sample_copies(ROOT / "Dockerfile")["passed"])
        self.assertTrue(release_guard.verify_sample_directory_against_whitelist(ROOT / "sample_data")["whitelist_clean"])
        demo_html = (ROOT / "力台教练详解-演示版.html").read_text("utf-8")
        self.assertTrue(release_guard.verify_offline_html(demo_html)["passed"])

        # Clean-room runtime self-test (no writes into repo root)
        st = partner_launcher.self_test()
        self.assertEqual(st, f"OK {APP_VERSION}")

    # ------------------------------------------------------------------
    # V17: Synthetic Squad Benchmark Harness & Release Matrix Verification
    # ------------------------------------------------------------------
    def test_v17_synthetic_benchmark_and_release_matrix(self) -> None:
        res = benchmark_squad.run_benchmark(n_athletes=4, n_rounds=2, n_reps=3, waveform_athletes=2)
        self.assertEqual(res["data_label"], "SYNTHETIC_BENCHMARK_ONLY")
        self.assertEqual(res["workload"]["sessions_imported"], 8)
        self.assertEqual(res["workload"]["waveforms_persisted"], 4)
        self.assertTrue(res["recovery_verified"])
        self.assertGreater(res["timings_ms"]["batch_import_total"], 0.0)
        self.assertGreater(res["sizes_kb"]["sqlite_db_kb"], 0.0)

        rm_path = ROOT / "RELEASE_MATRIX.md"
        self.assertTrue(rm_path.is_file())
        rm_txt = rm_path.read_text("utf-8")
        for marker in ("fp-rules-2026.12.21-v08", "fp-mc-2026.12.21-v1", "10 分钟", "SQLite", "BSD-3-Clause"):
            self.assertIn(marker, rm_txt)


if __name__ == "__main__":
    unittest.main()
