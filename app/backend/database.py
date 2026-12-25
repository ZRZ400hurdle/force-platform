"""
SQLite Persistence & Schema Migration Layer for Force Plate Biomechanics Workbench.
Stores:
  - schema_migrations (single-entry schema version ledger)
  - athletes (metadata, sex confirmation state, data_origin, source_org)
  - test_sessions (normalized Channel A/B payloads, scoped external/batch IDs, session_time, rule snapshot)
  - override_feedback (coach accept/reject audit trail bound to concrete session_id)
  - plan_sync_log (local confirmed weekly plan sync log)
  - review_resolutions (non-destructive on-site coach review checklist resolutions)

Formal new databases start completely empty by default (`seed_demo=False`).
Demo mode explicitly loads synthetic fixtures via `demo_seeds.seed_demo_profiles`.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import copy
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from . import pilot_eval
from .demo_seeds import seed_demo_profiles
from .standards import normalize_sex

SCHEMA_VERSION = 4
VALID_DATA_ORIGINS = {"production", "demo", "unverified_legacy"}


def _clean_origin(val: Any, default: str = "production") -> str:
    s = str(val or "").strip().lower()
    return s if s in VALID_DATA_ORIGINS else default


class WorkbenchDB:
    def __init__(
        self,
        db_path: Path,
        *,
        seed_demo: bool = False,
        enrich_ath_d_overview: bool = False,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.last_backup_path: Path | None = None
        self._init_and_migrate_schema()
        if seed_demo:
            seed_demo_profiles(self, enrich_ath_d_overview=enrich_ath_d_overview)

    @contextmanager
    def batch(self, *, preview: bool) -> Iterator["WorkbenchDB"]:
        """Use a request-local connection. Nested operations share one rollback boundary."""
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            scoped = copy(self)
            scoped._batch_connection = conn
            try:
                yield scoped
            finally:
                if preview:
                    conn.rollback()
                del scoped._batch_connection

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        shared = getattr(self, "_batch_connection", None)
        if shared is not None:
            shared.execute("SAVEPOINT batch_operation")
            try:
                yield shared
            except Exception:
                shared.execute("ROLLBACK TO batch_operation")
                raise
            finally:
                shared.execute("RELEASE batch_operation")
            return
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def create_consistent_backup(self, tag: str = "manual") -> Path:
        """Creates a page-consistent SQLite backup using sqlite3.Connection.backup()."""
        ts = datetime.now().strftime("%Y%m%dT%H%M%S")
        backup_path = self.db_path.with_name(f"{self.db_path.name}.bak-{tag}-{ts}")
        counter = 1
        while backup_path.exists():
            backup_path = self.db_path.with_name(f"{self.db_path.name}.bak-{tag}-{ts}-{counter}")
            counter += 1
        src = sqlite3.connect(str(self.db_path), timeout=15)
        dst = sqlite3.connect(str(backup_path), timeout=15)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        self.last_backup_path = backup_path
        return backup_path

    def _detect_current_version_readonly(self) -> tuple[int, set[str]]:
        if not self.db_path.exists() or self.db_path.stat().st_size == 0:
            return 0, set()
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            tables = {
                r["name"]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "schema_migrations" in tables:
                row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations").fetchone()
                return int(row["v"] or 0), tables
            if "athletes" in tables or "test_sessions" in tables:
                return 1, tables
            return 0, tables
        finally:
            conn.close()

    def _init_and_migrate_schema(self) -> None:
        cur_ver, existing_tables = self._detect_current_version_readonly()
        had_legacy_tables = ("athletes" in existing_tables) or ("test_sessions" in existing_tables)
        needs_migration_backup = had_legacy_tables and (
            cur_ver < SCHEMA_VERSION
            or "pilot_review_records" not in existing_tables
            or "pilot_enrollments" not in existing_tables
        )
        if needs_migration_backup:
            self.create_consistent_backup(tag=f"v{cur_ver}")

        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            had_athletes = "athletes" in existing_tables
            had_sessions = "test_sessions" in existing_tables
            old_ath_cols = (
                {r["name"] for r in conn.execute("PRAGMA table_info(athletes)").fetchall()}
                if had_athletes
                else set()
            )
            old_sess_cols = (
                {r["name"] for r in conn.execute("PRAGMA table_info(test_sessions)").fetchall()}
                if had_sessions
                else set()
            )

            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL,
                    note TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS athletes (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    jersey TEXT DEFAULT '',
                    team TEXT DEFAULT '本地测试队',
                    sport_position TEXT NOT NULL DEFAULT 'basketball_guard',
                    sex TEXT NOT NULL DEFAULT 'unknown',
                    sex_confirmed INTEGER NOT NULL DEFAULT 0,
                    sex_source TEXT NOT NULL DEFAULT 'unspecified',
                    sex_original TEXT DEFAULT 'unknown',
                    data_origin TEXT NOT NULL DEFAULT 'production',
                    source_org TEXT NOT NULL DEFAULT '',
                    profile_tag TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS test_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    test_date TEXT NOT NULL,
                    session_time TEXT NOT NULL DEFAULT '',
                    channel TEXT NOT NULL DEFAULT 'A',
                    tier TEXT NOT NULL DEFAULT 'L1',
                    data_origin TEXT NOT NULL DEFAULT 'production',
                    source_org TEXT NOT NULL DEFAULT '',
                    external_session_id TEXT DEFAULT NULL,
                    batch_id TEXT DEFAULT NULL,
                    rule_version TEXT NOT NULL DEFAULT '',
                    input_fingerprint TEXT NOT NULL DEFAULT '',
                    analysis_snapshot_json TEXT DEFAULT NULL,
                    payload_json TEXT NOT NULL,
                    waveform_json TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS override_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER,
                    rule_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    rule_version TEXT DEFAULT '',
                    input_fingerprint TEXT DEFAULT '',
                    actor TEXT DEFAULT '本机教练操作',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS plan_sync_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER,
                    synced_by TEXT DEFAULT '本机教练操作',
                    summary_json TEXT NOT NULL,
                    synced_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS review_resolutions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER NOT NULL,
                    item_key TEXT NOT NULL,
                    reviewer TEXT NOT NULL DEFAULT '本机教练操作',
                    action_taken TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    retested INTEGER NOT NULL DEFAULT 0,
                    linked_trial_index INTEGER DEFAULT NULL,
                    resolved_at TEXT NOT NULL,
                    FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
                    FOREIGN KEY (session_id) REFERENCES test_sessions(id) ON DELETE CASCADE
                )
                """
            )
            # v3 (P2-13): optional local pilot-evaluation review log. Purely additive table;
            # independent reviewer conclusions never modify scores, decisions or resolutions.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pilot_review_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pilot_id TEXT NOT NULL,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER NOT NULL,
                    arm TEXT NOT NULL,
                    reviewer_role TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL DEFAULT '',
                    sample_frame TEXT NOT NULL,
                    review_started_at TEXT DEFAULT NULL,
                    review_ended_at TEXT DEFAULT NULL,
                    needs_review INTEGER DEFAULT NULL,
                    conclusion_code TEXT NOT NULL DEFAULT '',
                    reason_codes TEXT NOT NULL DEFAULT '',
                    retest_performed INTEGER NOT NULL DEFAULT 0,
                    retest_linked_trial_index INTEGER DEFAULT NULL,
                    rule_version TEXT NOT NULL DEFAULT '',
                    idempotency_key TEXT DEFAULT NULL,
                    review_version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
                    FOREIGN KEY (session_id) REFERENCES test_sessions(id) ON DELETE CASCADE
                )
                """
            )
            # v4 (V13): explicit pre-frozen pilot cohort enrollment table so unreviewed sessions
            # remain in pilot denominators and attrition/mixed-arm checks are auditable.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pilot_enrollments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pilot_id TEXT NOT NULL,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER NOT NULL,
                    arm TEXT NOT NULL,
                    pilot_round INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'enrolled',
                    enrolled_at TEXT NOT NULL,
                    UNIQUE (pilot_id, session_id),
                    FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
                    FOREIGN KEY (session_id) REFERENCES test_sessions(id) ON DELETE CASCADE
                )
                """
            )
            # V11: Separate actual completed training load event ledger (distinct from machine prescriptions)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS completed_training_loads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    athlete_id TEXT NOT NULL,
                    session_id INTEGER DEFAULT NULL,
                    load_date TEXT NOT NULL,
                    modality TEXT NOT NULL DEFAULT 'general_strength',
                    sets_completed INTEGER DEFAULT NULL,
                    rpe REAL DEFAULT NULL,
                    duration_min REAL DEFAULT NULL,
                    volume_load_au REAL DEFAULT NULL,
                    recorded_by TEXT NOT NULL DEFAULT '本机教练操作',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (athlete_id) REFERENCES athletes(id) ON DELETE CASCADE,
                    FOREIGN KEY (session_id) REFERENCES test_sessions(id) ON DELETE SET NULL
                )
                """
            )
            # V14: Minimal non-PII security/access audit log (records role, tenant, action, resource, status only)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS security_audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    occurred_at TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    tenant_scope TEXT NOT NULL DEFAULT '',
                    action TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    status_code INTEGER NOT NULL
                )
                """
            )

            # Incremental athlete columns
            ath_cols = {r["name"] for r in conn.execute("PRAGMA table_info(athletes)").fetchall()}
            if "sex" not in ath_cols:
                conn.execute("ALTER TABLE athletes ADD COLUMN sex TEXT NOT NULL DEFAULT 'unknown'")
            if "sex_confirmed" not in ath_cols:
                conn.execute("ALTER TABLE athletes ADD COLUMN sex_confirmed INTEGER NOT NULL DEFAULT 0")
            if "sex_source" not in ath_cols:
                default_src = "legacy_unverified" if had_athletes and "sex_confirmed" not in old_ath_cols else "unspecified"
                conn.execute(f"ALTER TABLE athletes ADD COLUMN sex_source TEXT NOT NULL DEFAULT '{default_src}'")
            if "sex_original" not in ath_cols:
                conn.execute("ALTER TABLE athletes ADD COLUMN sex_original TEXT DEFAULT NULL")
                conn.execute("UPDATE athletes SET sex_original = sex WHERE sex_original IS NULL")
            if "data_origin" not in ath_cols:
                default_origin = "unverified_legacy" if had_athletes and "data_origin" not in old_ath_cols else "production"
                conn.execute(f"ALTER TABLE athletes ADD COLUMN data_origin TEXT NOT NULL DEFAULT '{default_origin}'")
                if had_athletes:
                    conn.execute(
                        "UPDATE athletes SET data_origin = CASE "
                        "WHEN sex_source = 'demo_seed' THEN 'demo' "
                        "ELSE 'unverified_legacy' END"
                    )
            if "source_org" not in ath_cols:
                conn.execute("ALTER TABLE athletes ADD COLUMN source_org TEXT NOT NULL DEFAULT ''")

            # Incremental test_sessions columns
            sess_cols = {r["name"] for r in conn.execute("PRAGMA table_info(test_sessions)").fetchall()}
            if "session_time" not in sess_cols:
                conn.execute("ALTER TABLE test_sessions ADD COLUMN session_time TEXT NOT NULL DEFAULT ''")
            if "data_origin" not in sess_cols:
                default_s_origin = "unverified_legacy" if had_sessions and "data_origin" not in old_sess_cols else "production"
                conn.execute(f"ALTER TABLE test_sessions ADD COLUMN data_origin TEXT NOT NULL DEFAULT '{default_s_origin}'")
                if had_sessions:
                    conn.execute(
                        "UPDATE test_sessions SET data_origin = COALESCE("
                        "(SELECT a.data_origin FROM athletes a WHERE a.id = test_sessions.athlete_id), "
                        "'unverified_legacy')"
                    )
            if "source_org" not in sess_cols:
                conn.execute("ALTER TABLE test_sessions ADD COLUMN source_org TEXT NOT NULL DEFAULT ''")
            if "external_session_id" not in sess_cols:
                conn.execute("ALTER TABLE test_sessions ADD COLUMN external_session_id TEXT DEFAULT NULL")
            if "batch_id" not in sess_cols:
                conn.execute("ALTER TABLE test_sessions ADD COLUMN batch_id TEXT DEFAULT NULL")
            if "rule_version" not in sess_cols:
                conn.execute("ALTER TABLE test_sessions ADD COLUMN rule_version TEXT NOT NULL DEFAULT ''")
            if "input_fingerprint" not in sess_cols:
                conn.execute("ALTER TABLE test_sessions ADD COLUMN input_fingerprint TEXT NOT NULL DEFAULT ''")
            if "analysis_snapshot_json" not in sess_cols:
                conn.execute("ALTER TABLE test_sessions ADD COLUMN analysis_snapshot_json TEXT DEFAULT NULL")

            # Incremental override_feedback columns
            fb_cols = {r["name"] for r in conn.execute("PRAGMA table_info(override_feedback)").fetchall()}
            if "rule_version" not in fb_cols:
                conn.execute("ALTER TABLE override_feedback ADD COLUMN rule_version TEXT DEFAULT ''")
            if "input_fingerprint" not in fb_cols:
                conn.execute("ALTER TABLE override_feedback ADD COLUMN input_fingerprint TEXT DEFAULT ''")
            if "actor" not in fb_cols:
                conn.execute("ALTER TABLE override_feedback ADD COLUMN actor TEXT DEFAULT '本机教练操作'")

            # Incremental pilot_review_records columns (v4)
            pr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(pilot_review_records)").fetchall()}
            if "reviewer_id" not in pr_cols:
                conn.execute("ALTER TABLE pilot_review_records ADD COLUMN reviewer_id TEXT NOT NULL DEFAULT ''")
            if "idempotency_key" not in pr_cols:
                conn.execute("ALTER TABLE pilot_review_records ADD COLUMN idempotency_key TEXT DEFAULT NULL")
            if "review_version" not in pr_cols:
                conn.execute("ALTER TABLE pilot_review_records ADD COLUMN review_version INTEGER NOT NULL DEFAULT 1")

            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_athlete_date ON test_sessions(athlete_id, test_date, session_time, id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_ext_org ON test_sessions(source_org, external_session_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_review_resolutions_session ON review_resolutions(session_id, item_key)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_pilot_review_pilot ON pilot_review_records(pilot_id, session_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_pilot_enroll_pilot ON pilot_enrollments(pilot_id, session_id)"
            )

            existing_v = conn.execute(
                "SELECT version FROM schema_migrations WHERE version = ?", (SCHEMA_VERSION,)
            ).fetchone()
            if not existing_v:
                note = (
                    f"Incremental migration v{cur_ver} -> v{SCHEMA_VERSION} (data_origin, scoped session IDs, "
                    "snapshots, review_resolutions, pilot_review_records)"
                    if had_legacy_tables
                    else f"Initialized schema v{SCHEMA_VERSION}"
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, note) VALUES (?,?,?)",
                    (SCHEMA_VERSION, now, note),
                )

    def get_schema_version(self) -> int:
        with self._conn() as conn:
            row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations").fetchone()
            return int(row["v"] or 0)

    def verify_integrity(self) -> dict[str, Any]:
        with self._conn() as conn:
            integ = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
            fk_errs = [dict(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
            counts = {
                tbl: int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                for tbl in (
                    "athletes", "test_sessions", "override_feedback", "plan_sync_log",
                    "review_resolutions", "pilot_review_records", "pilot_enrollments",
                )
            }
            ver = int(conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0])
        ok = (integ == ["ok"]) and (len(fk_errs) == 0) and (ver >= SCHEMA_VERSION)
        return {
            "ok": ok,
            "schema_version": ver,
            "integrity_check": integ,
            "foreign_key_errors": fk_errs,
            "counts": counts,
            "last_backup_path": str(self.last_backup_path) if self.last_backup_path else None,
        }

    def inventory_data_origins(self) -> dict[str, Any]:
        """Read-only audit of athletes and sessions by data_origin and sex confirmation status."""
        with self._conn() as conn:
            ath_by_origin = {
                r["data_origin"]: int(r["cnt"])
                for r in conn.execute("SELECT data_origin, COUNT(*) AS cnt FROM athletes GROUP BY data_origin").fetchall()
            }
            sess_by_origin = {
                r["data_origin"]: int(r["cnt"])
                for r in conn.execute("SELECT data_origin, COUNT(*) AS cnt FROM test_sessions GROUP BY data_origin").fetchall()
            }
            unconfirmed_sex = int(
                conn.execute("SELECT COUNT(*) FROM athletes WHERE sex_confirmed = 0 OR sex = 'unknown'").fetchone()[0]
            )
        return {
            "athletes_by_origin": ath_by_origin,
            "sessions_by_origin": sess_by_origin,
            "unconfirmed_sex_athletes": unconfirmed_sex,
        }

    # -----------------------------------------------------------------------
    # Queries & Mutations
    # -----------------------------------------------------------------------
    def list_athletes(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM athletes ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]

    def get_athlete(self, athlete_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM athletes WHERE id = ?", (athlete_id,)).fetchone()
            return dict(row) if row else None

    def upsert_athlete(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("运动员档案必须为 JSON 对象。")
        raw_id = data.get("id", data.get("athlete_id"))
        aid = str(raw_id or "").strip()
        if not aid or aid in (".", "..") or any(ord(ch) < 32 for ch in aid):
            raise ValueError("请填写可识别的唯一运动员编号 id。")
        now = datetime.now().isoformat(timespec="seconds")
        has_sex_key = ("sex" in data and data.get("sex") not in (None, "")) or (
            "gender" in data and data.get("gender") not in (None, "")
        )
        raw_sex = data.get("sex") if data.get("sex") not in (None, "") else data.get("gender")
        parsed_sex = normalize_sex(raw_sex) if has_sex_key else None

        with self._conn() as conn:
            exists = conn.execute("SELECT * FROM athletes WHERE id = ?", (aid,)).fetchone()
            if exists:
                cur_sex = exists["sex"] or "unknown"
                cur_conf = int(exists["sex_confirmed"] or 0)
                cur_src = str(exists["sex_source"] or "unspecified")
                if not has_sex_key:
                    sex_val, sex_conf, sex_src = cur_sex, cur_conf, cur_src
                elif parsed_sex == "unknown":
                    if cur_sex in ("male", "female") and cur_conf == 1:
                        sex_val, sex_conf, sex_src = cur_sex, cur_conf, cur_src
                    else:
                        sex_val, sex_conf, sex_src = "unknown", 0, "explicit_unknown"
                else:
                    sex_val = parsed_sex
                    sex_conf = 1
                    sex_src = "user_confirmed" if cur_conf == 0 else "explicit"

                def _keep_or_set(col: str, default: str = "", *, allow_clear: bool = False) -> str:
                    if col not in data or data[col] is None:
                        return str(exists[col] if exists[col] is not None else default)
                    val = str(data[col]).strip()
                    if not val and not allow_clear:
                        return str(exists[col] if exists[col] is not None else default)
                    return val

                origin_val = (
                    _clean_origin(data["data_origin"], exists["data_origin"])
                    if "data_origin" in data and data["data_origin"]
                    else str(exists["data_origin"] or "production")
                )
                conn.execute(
                    "UPDATE athletes SET name=?, jersey=?, team=?, sport_position=?, sex=?, sex_confirmed=?, "
                    "sex_source=?, data_origin=?, source_org=?, profile_tag=?, notes=? WHERE id=?",
                    (
                        _keep_or_set("name", aid),
                        _keep_or_set("jersey", "", allow_clear=True),
                        _keep_or_set("team", "本地测试队"),
                        _keep_or_set("sport_position", "basketball_guard"),
                        sex_val,
                        sex_conf,
                        sex_src,
                        origin_val,
                        _keep_or_set("source_org", "", allow_clear=True),
                        _keep_or_set("profile_tag", "", allow_clear=True),
                        _keep_or_set("notes", "", allow_clear=True),
                        aid,
                    ),
                )
            else:
                sex_val = parsed_sex if parsed_sex is not None else "unknown"
                sex_conf = 1 if sex_val in ("male", "female") else 0
                sex_src = "explicit" if sex_conf == 1 else ("explicit_unknown" if has_sex_key else "unspecified")
                name_val = str(data.get("name") or "").strip() or aid
                pos_val = str(data.get("sport_position") or "").strip() or "basketball_guard"
                team_val = str(data.get("team") if data.get("team") is not None else "本地测试队").strip() or "本地测试队"
                origin_val = _clean_origin(data.get("data_origin"), "production")
                source_org_val = str(data.get("source_org") or "").strip()
                conn.execute(
                    "INSERT INTO athletes (id, name, jersey, team, sport_position, sex, sex_confirmed, sex_source, "
                    "sex_original, data_origin, source_org, profile_tag, notes, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        aid,
                        name_val,
                        str(data.get("jersey") or "").strip(),
                        team_val,
                        pos_val,
                        sex_val,
                        sex_conf,
                        sex_src,
                        sex_val,
                        origin_val,
                        source_org_val,
                        str(data.get("profile_tag") or "").strip(),
                        str(data.get("notes") or "").strip(),
                        now,
                    ),
                )
        return self.get_athlete(aid)  # type: ignore[return-value]

    def _hydrate_session_row(self, r: sqlite3.Row) -> dict[str, Any]:
        item = dict(r)
        try:
            loaded_pay = json.loads(item["payload_json"])
            item["payload"] = loaded_pay if isinstance(loaded_pay, dict) else {}
        except (TypeError, ValueError):
            item["payload"] = {}
        if item.get("waveform_json"):
            try:
                loaded_wf = json.loads(item["waveform_json"])
                item["waveform"] = loaded_wf if isinstance(loaded_wf, dict) else None
            except (TypeError, ValueError):
                item["waveform"] = None
        else:
            item["waveform"] = None
        if item.get("analysis_snapshot_json"):
            try:
                loaded_snap = json.loads(item["analysis_snapshot_json"])
                item["analysis_snapshot"] = loaded_snap if isinstance(loaded_snap, dict) else None
            except (TypeError, ValueError):
                item["analysis_snapshot"] = None
        else:
            item["analysis_snapshot"] = None
        return item

    def get_sessions(self, athlete_id: str, *, with_waveforms: bool = True) -> list[dict[str, Any]]:
        columns = (
            "*"
            if with_waveforms
            else "id, athlete_id, test_date, session_time, channel, tier, data_origin, source_org, "
                 "external_session_id, batch_id, rule_version, input_fingerprint, analysis_snapshot_json, "
                 "payload_json, NULL AS waveform_json, created_at"
        )
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {columns} FROM test_sessions WHERE athlete_id = ? "
                "ORDER BY test_date ASC, COALESCE(NULLIF(session_time, ''), '00:00:00') ASC, id ASC",
                (athlete_id,),
            ).fetchall()
            return [self._hydrate_session_row(r) for r in rows]

    def find_sessions_by_external_id(
        self,
        source_org: str,
        external_session_id: str,
        *,
        athlete_id: str | None = None,
    ) -> list[dict[str, Any]]:
        ext = str(external_session_id or "").strip()
        if not ext:
            return []
        org = str(source_org or "").strip()
        with self._conn() as conn:
            if athlete_id:
                rows = conn.execute(
                    "SELECT * FROM test_sessions WHERE source_org = ? AND external_session_id = ? AND athlete_id = ? "
                    "ORDER BY id ASC",
                    (org, ext, athlete_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM test_sessions WHERE source_org = ? AND external_session_id = ? ORDER BY id ASC",
                    (org, ext),
                ).fetchall()
            return [self._hydrate_session_row(r) for r in rows]

    def get_session_waveform(self, session_id: int) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT waveform_json FROM test_sessions WHERE id = ?", (session_id,)).fetchone()
            if not row or not row["waveform_json"]:
                return None
            try:
                loaded = json.loads(row["waveform_json"])
                return loaded if isinstance(loaded, dict) else None
            except (TypeError, ValueError):
                return None

    def add_session(
        self,
        athlete_id: str,
        test_date: str,
        channel: str,
        tier: str,
        payload: dict[str, Any],
        waveform: dict[str, Any] | None = None,
        profile: dict[str, Any] | None = None,
        *,
        session_time: str = "",
        data_origin: str = "production",
        source_org: str = "",
        external_session_id: str | None = None,
        batch_id: str | None = None,
        rule_version: str = "",
        input_fingerprint: str = "",
        analysis_snapshot: dict[str, Any] | None = None,
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        origin_clean = _clean_origin(
            data_origin or (profile or {}).get("data_origin") or payload.get("data_origin"),
            "production",
        )
        org_clean = str(source_org or (profile or {}).get("source_org") or payload.get("source_org") or "").strip()
        stime_clean = str(session_time or payload.get("session_time") or payload.get("test_time") or "").strip()
        ext_id_raw = external_session_id if external_session_id is not None else payload.get("external_session_id")
        ext_id_clean = str(ext_id_raw).strip() if ext_id_raw not in (None, "") else None
        batch_raw = batch_id if batch_id is not None else payload.get("batch_id")
        batch_clean = str(batch_raw).strip() if batch_raw not in (None, "") else None

        with self._conn() as conn:
            if profile is not None:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT name, sex, sex_confirmed, sex_source, source_org FROM athletes WHERE id=?",
                    (athlete_id,),
                ).fetchone()
                name = str(profile.get("athlete_name") or "").strip()
                has_explicit_sex = bool(profile.get("_has_explicit_sex")) or (
                    "_has_explicit_sex" not in profile
                    and (profile.get("sex") not in (None, "") or profile.get("gender") not in (None, ""))
                )
                raw_sex = (
                    profile.get("_raw_explicit_sex")
                    if "_has_explicit_sex" in profile
                    else (profile.get("sex") if profile.get("sex") not in (None, "") else profile.get("gender"))
                )
                if row and name and str(row["name"]).strip() != name:
                    raise ValueError(f"编号 {athlete_id} 已登记为其他姓名。请核对编号，新队员请换一个编号。")
                if row:
                    if org_clean and not (row["source_org"] or ""):
                        conn.execute("UPDATE athletes SET source_org=? WHERE id=?", (org_clean, athlete_id))
                    elif not org_clean and (row["source_org"] or ""):
                        org_clean = str(row["source_org"])
                if row and has_explicit_sex and raw_sex not in (None, ""):
                    norm_sex = normalize_sex(raw_sex)
                    cur_conf = int(row["sex_confirmed"] or 0)
                    if norm_sex in ("male", "female"):
                        new_src = "user_confirmed" if cur_conf == 0 else "explicit"
                        conn.execute(
                            "UPDATE athletes SET sex=?, sex_confirmed=1, sex_source=? WHERE id=?",
                            (norm_sex, new_src, athlete_id),
                        )
                    elif not (row["sex"] in ("male", "female") and cur_conf == 1):
                        conn.execute(
                            "UPDATE athletes SET sex='unknown', sex_confirmed=0, sex_source='explicit_unknown' WHERE id=?",
                            (athlete_id,),
                        )
                if not row:
                    sex_val = normalize_sex(raw_sex) if (has_explicit_sex and raw_sex not in (None, "")) else "unknown"
                    sex_conf = 1 if sex_val in ("male", "female") else 0
                    sex_src = "explicit" if sex_conf == 1 else ("explicit_unknown" if has_explicit_sex else "unspecified")
                    conn.execute(
                        "INSERT INTO athletes (id, name, jersey, team, sport_position, sex, sex_confirmed, sex_source, "
                        "sex_original, data_origin, source_org, profile_tag, notes, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,'','',?)",
                        (
                            athlete_id,
                            name or athlete_id,
                            str(profile.get("jersey") or "").strip(),
                            str(profile.get("team") or "").strip() or "测试接入队列",
                            str(profile.get("sport_position") or "").strip() or "general",
                            sex_val,
                            sex_conf,
                            sex_src,
                            sex_val,
                            origin_clean,
                            org_clean,
                            now,
                        ),
                    )
            clean_payload = {k: v for k, v in payload.items() if not str(k).startswith("_")}
            cur = conn.execute(
                "INSERT INTO test_sessions (athlete_id, test_date, session_time, channel, tier, data_origin, "
                "source_org, external_session_id, batch_id, rule_version, input_fingerprint, analysis_snapshot_json, "
                "payload_json, waveform_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    athlete_id,
                    test_date,
                    stime_clean,
                    channel,
                    tier,
                    origin_clean,
                    org_clean,
                    ext_id_clean,
                    batch_clean,
                    str(rule_version or ""),
                    str(input_fingerprint or ""),
                    json.dumps(analysis_snapshot, ensure_ascii=False) if analysis_snapshot is not None else None,
                    json.dumps(clean_payload, ensure_ascii=False),
                    json.dumps(waveform, ensure_ascii=False) if waveform else None,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_session_snapshot(self, session_id: int, snapshot: dict[str, Any]) -> None:
        """Stamp the inserted ID without replacing the rule version or input fingerprint."""
        with self._conn() as conn:
            conn.execute(
                "UPDATE test_sessions SET analysis_snapshot_json = ? WHERE id = ?",
                (json.dumps(snapshot, ensure_ascii=False, allow_nan=False), int(session_id)),
            )

    @staticmethod
    def _validate_positive_session_id(session_id: Any) -> int:
        if session_id in (None, "") or isinstance(session_id, bool):
            raise ValueError("场次编号 session_id 不能为空，禁止使用 NULL 通配场次。")
        try:
            sid_int = int(session_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("场次编号 session_id 必须为正整数。") from exc
        if sid_int <= 0 or (isinstance(session_id, str) and session_id.strip() != str(sid_int)) or (
            isinstance(session_id, float) and session_id != float(sid_int)
        ):
            raise ValueError("场次编号 session_id 必须为正整数。")
        return sid_int

    def get_coach_decisions(self, athlete_id: str, session_id: int | None = None) -> dict[str, dict[str, Any]]:
        if session_id is None or isinstance(session_id, bool) or int(session_id) <= 0:
            return {}
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT rule_id, status, reason, rule_version, input_fingerprint, actor, updated_at "
                "FROM override_feedback WHERE athlete_id=? AND session_id=? ORDER BY id ASC",
                (athlete_id, int(session_id)),
            ).fetchall()
            out: dict[str, dict[str, Any]] = {}
            for r in rows:
                out[r["rule_id"]] = {
                    "status": r["status"],
                    "reason": r["reason"],
                    "rule_version": r["rule_version"] or "",
                    "input_fingerprint": r["input_fingerprint"] or "",
                    "actor": r["actor"] or "本机教练操作",
                    "updated_at": r["updated_at"],
                }
            return out

    def save_coach_decision(
        self,
        athlete_id: str,
        session_id: Any,
        rule_id: str,
        status: str,
        reason: str = "",
        *,
        rule_version: str = "",
        input_fingerprint: str = "",
        actor: str = "本机教练操作",
        valid_rule_ids: set[str] | list[str] | tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        aid = str(athlete_id or "").strip()
        rid = str(rule_id or "").strip()
        st = str(status or "").strip().lower()
        if not aid or not rid:
            raise ValueError("请提供有效的运动员编号与规则节点。")
        if st == "modified":
            raise ValueError("结构化改课 (modified) 当前版本暂未开放，请使用采纳 (accepted) 或驳回 (rejected)。")
        if st not in ("pending", "accepted", "rejected", "revoked"):
            raise ValueError("确认状态须为 pending / accepted / rejected / revoked。")
        sid_int = self._validate_positive_session_id(session_id)
        if valid_rule_ids is not None and rid not in set(valid_rule_ids):
            raise ValueError(f"规则节点 {rid} 不属于该场次当前有效的建议列表。")

        actor_clean = str(actor or "").strip() or "本机教练操作"
        reason_clean = str(reason or "")
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            ath_row = conn.execute("SELECT id FROM athletes WHERE id=?", (aid,)).fetchone()
            if not ath_row:
                raise KeyError(f"未找到运动员 ID: {aid}")
            sess_row = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if not sess_row:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            if sess_row["athlete_id"] != aid:
                raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")

            latest = conn.execute(
                "SELECT id, status, reason, rule_version, input_fingerprint, actor, updated_at "
                "FROM override_feedback WHERE athlete_id=? AND session_id=? AND rule_id=? ORDER BY id DESC LIMIT 1",
                (aid, sid_int, rid),
            ).fetchone()
            if (
                latest is not None
                and latest["status"] == st
                and (latest["reason"] or "") == reason_clean
                and (not rule_version or (latest["rule_version"] or "") == rule_version)
                and (not input_fingerprint or (latest["input_fingerprint"] or "") == input_fingerprint)
            ):
                return {
                    "athlete_id": aid,
                    "session_id": sid_int,
                    "rule_id": rid,
                    "status": st,
                    "reason": reason_clean,
                    "rule_version": latest["rule_version"] or rule_version,
                    "input_fingerprint": latest["input_fingerprint"] or input_fingerprint,
                    "actor": latest["actor"] or actor_clean,
                    "updated_at": latest["updated_at"],
                    "idempotent": True,
                }

            conn.execute(
                "INSERT INTO override_feedback (athlete_id, session_id, rule_id, status, reason, rule_version, input_fingerprint, actor, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (aid, sid_int, rid, st, reason_clean, rule_version, input_fingerprint, actor_clean, now),
            )
        return {
            "athlete_id": aid,
            "session_id": sid_int,
            "rule_id": rid,
            "status": st,
            "reason": reason_clean,
            "rule_version": rule_version,
            "input_fingerprint": input_fingerprint,
            "actor": actor_clean,
            "updated_at": now,
            "idempotent": False,
        }

    def list_override_audit(self, limit: int = 30, *, tenant_scope: str = "") -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT f.id, f.athlete_id, f.session_id, a.name AS athlete_name,
                       f.rule_id, f.status, f.reason, f.rule_version, f.input_fingerprint,
                       f.actor, f.updated_at,
                       CASE WHEN f.session_id IS NULL THEN 1 ELSE 0 END AS legacy_null_session
                FROM override_feedback f
                LEFT JOIN athletes a ON a.id = f.athlete_id
                WHERE ?='' OR a.source_org=? OR substr(a.source_org,-length(?)-1)=':'||?
                ORDER BY f.id DESC LIMIT ?
                """,
                (tenant_scope, tenant_scope, tenant_scope, tenant_scope, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def log_plan_sync(
        self,
        athlete_id: str,
        session_id: Any,
        summary: dict[str, Any],
        synced_by: str = "本机教练操作",
    ) -> dict[str, Any]:
        aid = str(athlete_id or "").strip()
        if not aid:
            raise ValueError("请提供有效的运动员编号 athlete_id。")
        sid_int = self._validate_positive_session_id(session_id)
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            ath_row = conn.execute("SELECT id FROM athletes WHERE id=?", (aid,)).fetchone()
            if not ath_row:
                raise KeyError(f"未找到运动员 ID: {aid}")
            sess_row = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if not sess_row:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            if sess_row["athlete_id"] != aid:
                raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")
            cur = conn.execute(
                "INSERT INTO plan_sync_log (athlete_id, session_id, synced_by, summary_json, synced_at) VALUES (?,?,?,?,?)",
                (aid, sid_int, str(synced_by or "本机教练操作"), json.dumps(summary, ensure_ascii=False), now),
            )
            return {
                "sync_id": int(cur.lastrowid),
                "synced_at": now,
                "athlete_id": aid,
                "session_id": sid_int,
                "storage_scope": "local_sqlite_log",
            }

    def save_review_resolution(
        self,
        *,
        athlete_id: str,
        session_id: Any,
        item_key: str,
        reviewer: str,
        action_taken: str,
        reason: str = "",
        retested: bool = False,
        linked_trial_index: int | None = None,
    ) -> dict[str, Any]:
        """Non-destructively logs an on-site coach review resolution without overwriting original scores."""
        aid = str(athlete_id or "").strip()
        ikey = str(item_key or "").strip()
        act = str(action_taken or "").strip()
        if not aid or not ikey or not act:
            raise ValueError("请提供运动员编号、复核项标识与实际处理操作。")
        sid_int = self._validate_positive_session_id(session_id)
        rev_clean = str(reviewer or "").strip() or "本机教练操作"
        reason_clean = str(reason or "").strip()
        linked_idx = int(linked_trial_index) if linked_trial_index not in (None, "") else None
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            ath_row = conn.execute("SELECT id FROM athletes WHERE id=?", (aid,)).fetchone()
            if not ath_row:
                raise KeyError(f"未找到运动员 ID: {aid}")
            sess_row = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if not sess_row:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            if sess_row["athlete_id"] != aid:
                raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")
            cur = conn.execute(
                "INSERT INTO review_resolutions (athlete_id, session_id, item_key, reviewer, action_taken, "
                "reason, retested, linked_trial_index, resolved_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (aid, sid_int, ikey, rev_clean, act, reason_clean, 1 if retested else 0, linked_idx, now),
            )
            res_id = int(cur.lastrowid)
        return {
            "id": res_id,
            "status": "resolved",
            "athlete_id": aid,
            "session_id": sid_int,
            "item_key": ikey,
            "reviewer": rev_clean,
            "action_taken": act,
            "reason": reason_clean,
            "retested": bool(retested),
            "linked_trial_index": linked_idx,
            "resolved_at": now,
        }

    def get_review_resolutions(
        self,
        *,
        session_id: int | None = None,
        athlete_id: str | None = None,
    ) -> dict[tuple[int, str], dict[str, Any]]:
        """Returns latest resolution keyed by (session_id, item_key), preserving full history in SQLite."""
        with self._conn() as conn:
            if session_id is not None:
                rows = conn.execute(
                    "SELECT * FROM review_resolutions WHERE session_id = ? ORDER BY id ASC",
                    (int(session_id),),
                ).fetchall()
            elif athlete_id is not None:
                rows = conn.execute(
                    "SELECT * FROM review_resolutions WHERE athlete_id = ? ORDER BY id ASC",
                    (athlete_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM review_resolutions ORDER BY id ASC").fetchall()
        out: dict[tuple[int, str], dict[str, Any]] = {}
        for r in rows:
            key = (int(r["session_id"]), str(r["item_key"]))
            prev_history = out.get(key, {}).get("history_count", 0)
            out[key] = {
                "id": int(r["id"]),
                "status": "resolved",
                "athlete_id": r["athlete_id"],
                "session_id": int(r["session_id"]),
                "item_key": r["item_key"],
                "reviewer": r["reviewer"],
                "action_taken": r["action_taken"],
                "reason": r["reason"] or "",
                "retested": bool(r["retested"]),
                "linked_trial_index": r["linked_trial_index"],
                "resolved_at": r["resolved_at"],
                "history_count": prev_history + 1,
            }
        return out

    # -----------------------------------------------------------------------
    # P2-13 / V03 / V13 optional local pilot-evaluation cohort & review log
    # -----------------------------------------------------------------------
    PILOT_ARMS = ("baseline_workflow", "assisted_workflow")
    PILOT_ROLES = ("coach_a", "coach_b", "adjudicator")
    PILOT_SAMPLE_FRAMES = ("alerted", "full_sample", "spot_check_unalerted")
    PILOT_ENROLL_STATUSES = ("enrolled", "withdrawn", "lost_to_followup")

    def enroll_pilot_session(
        self,
        *,
        pilot_id: str,
        athlete_id: str,
        session_id: Any,
        arm: str,
        pilot_round: int = 1,
        status: str = "enrolled",
    ) -> dict[str, Any]:
        pid = str(pilot_id or "").strip()
        aid = str(athlete_id or "").strip()
        if not pid or not aid:
            raise ValueError("请提供试点编号 pilot_id 与运动员编号 athlete_id。")
        if len(pid) > 64 or len(aid) > 128:
            raise ValueError("pilot_id 或 athlete_id 超出最大长度限制。")
        arm_c = str(arm or "").strip()
        if arm_c not in self.PILOT_ARMS:
            raise ValueError(f"arm 须为 {' / '.join(self.PILOT_ARMS)}。")
        st_c = str(status or "enrolled").strip().lower()
        if st_c not in self.PILOT_ENROLL_STATUSES:
            raise ValueError(f"status 须为 {' / '.join(self.PILOT_ENROLL_STATUSES)}。")
        if isinstance(pilot_round, bool) or not isinstance(pilot_round, int) or pilot_round < 1 or pilot_round > 20:
            raise ValueError("pilot_round 须为 1–20 的正整数。")
        sid_int = self._validate_positive_session_id(session_id)
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT id FROM athletes WHERE id=?", (aid,)).fetchone():
                raise KeyError(f"未找到运动员 ID: {aid}")
            sess_row = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if not sess_row:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            if sess_row["athlete_id"] != aid:
                raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")
            existing = conn.execute(
                "SELECT * FROM pilot_enrollments WHERE pilot_id=? AND session_id=?",
                (pid, sid_int),
            ).fetchone()
            if existing is not None:
                if existing["arm"] != arm_c:
                    raise ValueError(f"场次 {sid_int} 已登记在 {existing['arm']}，不可静默改为 {arm_c}。")
                conn.execute(
                    "UPDATE pilot_enrollments SET status=?, pilot_round=? WHERE id=?",
                    (st_c, pilot_round, int(existing["id"])),
                )
                return {
                    "id": int(existing["id"]), "pilot_id": pid, "athlete_id": aid, "session_id": sid_int,
                    "arm": arm_c, "pilot_round": pilot_round, "status": st_c,
                    "enrolled_at": existing["enrolled_at"], "idempotent": True,
                }
            cur = conn.execute(
                "INSERT INTO pilot_enrollments (pilot_id, athlete_id, session_id, arm, pilot_round, status, enrolled_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (pid, aid, sid_int, arm_c, pilot_round, st_c, now),
            )
            eid = int(cur.lastrowid)
        return {
            "id": eid, "pilot_id": pid, "athlete_id": aid, "session_id": sid_int,
            "arm": arm_c, "pilot_round": pilot_round, "status": st_c,
            "enrolled_at": now, "idempotent": False,
        }

    def list_pilot_enrollments(self, pilot_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM pilot_enrollments WHERE pilot_id=? ORDER BY id ASC",
                (str(pilot_id),),
            ).fetchall()
        return [dict(r) for r in rows]

    def save_pilot_review_record(
        self,
        *,
        pilot_id: str,
        athlete_id: str,
        session_id: Any,
        arm: str,
        reviewer_role: str,
        sample_frame: str,
        review_started_at: str | None = None,
        review_ended_at: str | None = None,
        needs_review: bool | None = None,
        conclusion_code: str = "",
        reason_codes: list[str] | tuple[str, ...] | str = (),
        retest_performed: Any = False,
        retest_linked_trial_index: Any = None,
        rule_version: str = "",
        reviewer_id: str = "",
        idempotency_key: str | None = None,
        require_tz: bool = False,
    ) -> dict[str, Any]:
        pid = str(pilot_id or "").strip()
        aid = str(athlete_id or "").strip()
        if not pid or not aid:
            raise ValueError("请提供试点编号 pilot_id 与运动员编号。")
        if len(pid) > 64 or len(aid) > 128:
            raise ValueError("pilot_id 或 athlete_id 超出最大长度限制（分别限 64 / 128 字符）。")
        rev_id = str(reviewer_id or "").strip()
        if len(rev_id) > 64:
            raise ValueError("reviewer_id 长度不能超过 64 个字符。")
        idem = str(idempotency_key).strip() if idempotency_key not in (None, "") else None
        if idem is not None and len(idem) > 128:
            raise ValueError("idempotency_key 长度不能超过 128 个字符。")
        arm_c = str(arm or "").strip()
        role_c = str(reviewer_role or "").strip()
        frame_c = str(sample_frame or "").strip()
        if arm_c not in self.PILOT_ARMS:
            raise ValueError(f"arm 须为 {' / '.join(self.PILOT_ARMS)}。")
        if role_c not in self.PILOT_ROLES:
            raise ValueError(f"reviewer_role 须为 {' / '.join(self.PILOT_ROLES)}。")
        if frame_c not in self.PILOT_SAMPLE_FRAMES:
            raise ValueError(f"sample_frame 须为 {' / '.join(self.PILOT_SAMPLE_FRAMES)}。")

        needs_val = pilot_eval.parse_strict_bool(needs_review, "needs_review", allow_none=True, default_if_missing=None)
        retest_val = bool(pilot_eval.parse_strict_bool(retest_performed, "retest_performed", allow_none=False, default_if_missing=False))
        conc_clean = pilot_eval.validate_conclusion_code(conclusion_code)
        codes_list = pilot_eval.validate_reason_codes(reason_codes)
        codes_clean = ",".join(codes_list)

        def _parse_ts(v: Any, label: str) -> tuple[datetime | None, str | None]:
            if v in (None, ""):
                return None, None
            raw_s = str(v).strip()
            if len(raw_s) > 64:
                raise ValueError(f"{label} 长度异常。")
            norm_s = raw_s[:-1] + "+00:00" if raw_s.endswith(("Z", "z")) else raw_s
            try:
                dt = datetime.fromisoformat(norm_s)
            except ValueError as exc:
                raise ValueError(f"{label} 需为合法 ISO 8601 时间（建议含时区偏移如 +08:00 或 Z）。") from exc
            if require_tz and dt.tzinfo is None:
                raise ValueError(f"{label} 须包含明确时区偏移（如 +08:00 或 Z）。")
            return dt, dt.isoformat(timespec="seconds")

        dt_st, st = _parse_ts(review_started_at, "review_started_at")
        dt_en, en = _parse_ts(review_ended_at, "review_ended_at")
        if dt_st is not None and dt_en is not None:
            if (dt_st.tzinfo is None) != (dt_en.tzinfo is None):
                raise ValueError("review_started_at 与 review_ended_at 不可混用有/无时区时间，请统一提供带时区的 ISO 8601 时间。")
            if dt_en < dt_st:
                raise ValueError("复核结束时间不能早于开始时间。")
            if (dt_en - dt_st).total_seconds() > 86400:
                raise ValueError("单次复核时长超过 24 小时，请核对起止时间。")

        sid_int = self._validate_positive_session_id(session_id)
        linked = None
        if retest_linked_trial_index not in (None, ""):
            if isinstance(retest_linked_trial_index, bool):
                raise ValueError("retest_linked_trial_index 须为正整数。")
            try:
                linked = int(retest_linked_trial_index)
            except (TypeError, ValueError) as exc:
                raise ValueError("retest_linked_trial_index 须为正整数。") from exc
            if linked < 1 or linked > 999:
                raise ValueError("retest_linked_trial_index 须在 1–999 之间。")

        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT id FROM athletes WHERE id=?", (aid,)).fetchone():
                raise KeyError(f"未找到运动员 ID: {aid}")
            sess_row = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
            if not sess_row:
                raise KeyError(f"未找到场次 ID: {sid_int}")
            if sess_row["athlete_id"] != aid:
                raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")

            # Role isolation: the same explicit reviewer_id cannot fill two distinct roles on one session.
            if rev_id:
                other_role = conn.execute(
                    "SELECT reviewer_role FROM pilot_review_records "
                    "WHERE pilot_id=? AND session_id=? AND reviewer_id=? AND reviewer_role<>? LIMIT 1",
                    (pid, sid_int, rev_id, role_c),
                ).fetchone()
                if other_role is not None:
                    raise ValueError(
                        f"同一复核人 {rev_id} 已在场次 {sid_int} 担任 {other_role['reviewer_role']}，"
                        f"盲法角色隔离禁止兼任 {role_c}。"
                    )

            # Explicit idempotency key deduplication
            if idem is not None:
                dup_idem = conn.execute(
                    "SELECT * FROM pilot_review_records WHERE pilot_id=? AND idempotency_key=? LIMIT 1",
                    (pid, idem),
                ).fetchone()
                if dup_idem is not None:
                    d = dict(dup_idem)
                    d["needs_review"] = None if d["needs_review"] is None else bool(d["needs_review"])
                    d["retest_performed"] = bool(d["retest_performed"])
                    d["reason_codes"] = [c for c in str(d.get("reason_codes") or "").split(",") if c]
                    d["idempotent"] = True
                    return d

            # Exact-duplicate submission idempotency (prevents accidental double-submit of identical payload)
            prev_rows = conn.execute(
                "SELECT * FROM pilot_review_records WHERE pilot_id=? AND session_id=? AND reviewer_role=? ORDER BY id DESC",
                (pid, sid_int, role_c),
            ).fetchall()
            if prev_rows:
                latest = prev_rows[0]
                same_payload = (
                    latest["arm"] == arm_c
                    and latest["sample_frame"] == frame_c
                    and (latest["review_started_at"] or None) == st
                    and (latest["review_ended_at"] or None) == en
                    and (None if latest["needs_review"] is None else bool(latest["needs_review"])) == needs_val
                    and (latest["conclusion_code"] or "") == conc_clean
                    and (latest["reason_codes"] or "") == codes_clean
                    and bool(latest["retest_performed"]) == retest_val
                    and latest["retest_linked_trial_index"] == linked
                    and (latest["reviewer_id"] or "") == rev_id
                )
                if same_payload:
                    d = dict(latest)
                    d["needs_review"] = None if d["needs_review"] is None else bool(d["needs_review"])
                    d["retest_performed"] = bool(d["retest_performed"])
                    d["reason_codes"] = [c for c in str(d.get("reason_codes") or "").split(",") if c]
                    d["idempotent"] = True
                    return d
                next_ver = int(latest["review_version"] or len(prev_rows)) + 1
            else:
                next_ver = 1

            cur = conn.execute(
                "INSERT INTO pilot_review_records (pilot_id, athlete_id, session_id, arm, reviewer_role, reviewer_id, "
                "sample_frame, review_started_at, review_ended_at, needs_review, conclusion_code, reason_codes, "
                "retest_performed, retest_linked_trial_index, rule_version, idempotency_key, review_version, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    pid, aid, sid_int, arm_c, role_c, rev_id, frame_c, st, en,
                    None if needs_val is None else (1 if needs_val else 0),
                    conc_clean, codes_clean, 1 if retest_val else 0,
                    linked, str(rule_version or ""), idem, next_ver, now,
                ),
            )
            rid = int(cur.lastrowid)
        return {
            "id": rid, "pilot_id": pid, "athlete_id": aid, "session_id": sid_int, "arm": arm_c,
            "reviewer_role": role_c, "reviewer_id": rev_id, "sample_frame": frame_c,
            "review_started_at": st, "review_ended_at": en, "needs_review": needs_val,
            "conclusion_code": conc_clean, "reason_codes": codes_list, "retest_performed": retest_val,
            "retest_linked_trial_index": linked, "rule_version": str(rule_version or ""),
            "idempotency_key": idem, "review_version": next_ver, "created_at": now, "idempotent": False,
        }

    def list_pilot_review_records(self, pilot_id: str | None = None) -> list[dict[str, Any]]:
        with self._conn() as conn:
            if pilot_id:
                rows = conn.execute(
                    "SELECT * FROM pilot_review_records WHERE pilot_id=? ORDER BY id ASC", (str(pilot_id),)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM pilot_review_records ORDER BY id ASC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["needs_review"] = None if d["needs_review"] is None else bool(d["needs_review"])
            d["retest_performed"] = bool(d["retest_performed"])
            d["reason_codes"] = [c for c in str(d.get("reason_codes") or "").split(",") if c]
            out.append(d)
        return out

    def delete_session(self, athlete_id: str, session_id: int) -> bool:
        sid_int = int(session_id)
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("DELETE FROM test_sessions WHERE id = ? AND athlete_id = ?", (sid_int, athlete_id))
            if cur.rowcount == 0:
                return False
            conn.execute("DELETE FROM override_feedback WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            conn.execute("DELETE FROM plan_sync_log WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            conn.execute("DELETE FROM review_resolutions WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            conn.execute("DELETE FROM pilot_review_records WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            conn.execute("DELETE FROM pilot_enrollments WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            conn.execute("DELETE FROM completed_training_loads WHERE athlete_id = ? AND session_id = ?", (athlete_id, sid_int))
            rem = conn.execute("SELECT COUNT(*) FROM test_sessions WHERE athlete_id = ?", (athlete_id,)).fetchone()[0]
            if rem == 0:
                conn.execute("DELETE FROM override_feedback WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM plan_sync_log WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM review_resolutions WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM pilot_review_records WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM pilot_enrollments WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM completed_training_loads WHERE athlete_id = ?", (athlete_id,))
                conn.execute("DELETE FROM athletes WHERE id = ?", (athlete_id,))
            return True

    def record_completed_training_load(
        self,
        *,
        athlete_id: str,
        load_date: str,
        modality: str = "general_strength",
        session_id: Any = None,
        sets_completed: int | None = None,
        rpe: float | None = None,
        duration_min: float | None = None,
        volume_load_au: float | None = None,
        recorded_by: str = "本机教练操作",
        notes: str = "",
    ) -> dict[str, Any]:
        """V11: Records actual completed training load as an independent event separate from planned prescriptions."""
        aid = str(athlete_id or "").strip()
        ldate = str(load_date or "").strip()
        if not aid or not ldate:
            raise ValueError("请提供运动员编号 athlete_id 与实际训练日期 load_date。")
        sid_int = self._validate_positive_session_id(session_id) if session_id not in (None, "") else None
        if rpe is not None and (float(rpe) < 0.0 or float(rpe) > 10.0):
            raise ValueError("rpe 须在 0–10 之间。")
        if duration_min is not None and float(duration_min) < 0.0:
            raise ValueError("duration_min 不能为负数。")
        if sets_completed is not None and (isinstance(sets_completed, bool) or int(sets_completed) < 0):
            raise ValueError("sets_completed 须为非负整数。")
        eff_au = volume_load_au
        if eff_au is None and rpe is not None and duration_min is not None:
            eff_au = round(float(rpe) * float(duration_min), 2)
        now = datetime.now().isoformat(timespec="seconds")
        actor = str(recorded_by or "").strip() or "本机教练操作"
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT id FROM athletes WHERE id=?", (aid,)).fetchone():
                raise KeyError(f"未找到运动员 ID: {aid}")
            if sid_int is not None:
                sr = conn.execute("SELECT athlete_id FROM test_sessions WHERE id=?", (sid_int,)).fetchone()
                if not sr:
                    raise KeyError(f"未找到场次 ID: {sid_int}")
                if sr["athlete_id"] != aid:
                    raise ValueError(f"场次 {sid_int} 不属于运动员 {aid}。")
            cur = conn.execute(
                "INSERT INTO completed_training_loads (athlete_id, session_id, load_date, modality, sets_completed, "
                "rpe, duration_min, volume_load_au, recorded_by, notes, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (aid, sid_int, ldate, str(modality or "general_strength").strip(), sets_completed,
                 float(rpe) if rpe is not None else None, float(duration_min) if duration_min is not None else None,
                 float(eff_au) if eff_au is not None else None, actor, str(notes or ""), now),
            )
            lid = int(cur.lastrowid)
        return {
            "id": lid, "athlete_id": aid, "session_id": sid_int, "load_date": ldate,
            "modality": str(modality or "general_strength").strip(),
            "sets_completed": sets_completed, "rpe": rpe, "duration_min": duration_min,
            "volume_load_au": eff_au, "recorded_by": actor, "notes": str(notes or ""), "created_at": now,
            "event_type": "actual_completed_training_load",
        }

    def list_completed_training_loads(self, athlete_id: str | None = None, limit: int = 100,
                                      *, tenant_scope: str = "") -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT t.* FROM completed_training_loads t
                LEFT JOIN athletes a ON a.id=t.athlete_id
                WHERE (?='' OR t.athlete_id=?)
                  AND (?='' OR a.source_org=? OR substr(a.source_org,-length(?)-1)=':'||?)
                ORDER BY t.load_date DESC, t.id DESC LIMIT ?
                """,
                (athlete_id or "", athlete_id or "", tenant_scope, tenant_scope, tenant_scope, tenant_scope, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def log_security_event(
        self,
        *,
        actor_role: str,
        action: str,
        resource_type: str,
        status_code: int,
        tenant_scope: str = "",
    ) -> None:
        """V14: Minimal non-PII audit trail (no names, athlete IDs, notes, or raw payloads)."""
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO security_audit_log (occurred_at, actor_role, tenant_scope, action, resource_type, status_code) "
                "VALUES (?,?,?,?,?,?)",
                (now, str(actor_role or "unknown")[:32], str(tenant_scope or "")[:64],
                 str(action or "")[:64], str(resource_type or "")[:64], int(status_code)),
            )

    def list_security_audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM security_audit_log ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(r) for r in rows]

    def purge_sessions_before(self, cutoff_date: str, *, include_demo: bool = False) -> dict[str, Any]:
        """V14: Retention & purge helper removing sessions strictly earlier than `cutoff_date` (YYYY-MM-DD)."""
        cut = str(cutoff_date or "").strip()[:10]
        if len(cut) != 10:
            raise ValueError("cutoff_date 须为 YYYY-MM-DD 格式。")
        removed_sessions = 0
        removed_athletes = 0
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if include_demo:
                targets = conn.execute("SELECT id, athlete_id FROM test_sessions WHERE test_date < ?", (cut,)).fetchall()
            else:
                targets = conn.execute(
                    "SELECT id, athlete_id FROM test_sessions WHERE test_date < ? AND data_origin <> 'demo'", (cut,)
                ).fetchall()
            t_sids = [int(r["id"]) for r in targets]
            t_aids = {str(r["athlete_id"]) for r in targets}
            for sid in t_sids:
                conn.execute("DELETE FROM test_sessions WHERE id = ?", (sid,))
                conn.execute("DELETE FROM override_feedback WHERE session_id = ?", (sid,))
                conn.execute("DELETE FROM plan_sync_log WHERE session_id = ?", (sid,))
                conn.execute("DELETE FROM review_resolutions WHERE session_id = ?", (sid,))
                conn.execute("DELETE FROM pilot_review_records WHERE session_id = ?", (sid,))
                conn.execute("DELETE FROM pilot_enrollments WHERE session_id = ?", (sid,))
                conn.execute("DELETE FROM completed_training_loads WHERE session_id = ?", (sid,))
                removed_sessions += 1
            for aid in t_aids:
                rem = conn.execute("SELECT COUNT(*) FROM test_sessions WHERE athlete_id = ?", (aid,)).fetchone()[0]
                if rem == 0:
                    conn.execute("DELETE FROM athletes WHERE id = ?", (aid,))
                    removed_athletes += 1
        return {
            "cutoff_date": cut,
            "removed_sessions": removed_sessions,
            "removed_athletes": removed_athletes,
            "integrity": self.verify_integrity(),
        }

    def verify_backup_and_restore_roundtrip(self, backup_path: Path, restore_target: Path) -> dict[str, Any]:
        """V14: Performs an offline restore verification into a separate path and compares integrity & row counts."""
        bp = Path(backup_path)
        rt = Path(restore_target)
        if not bp.is_file():
            raise FileNotFoundError(f"备份文件不存在: {bp}")
        src = sqlite3.connect(str(bp), timeout=15)
        dst = sqlite3.connect(str(rt), timeout=15)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        restored_db = WorkbenchDB(rt)
        orig_integ = self.verify_integrity()
        rest_integ = restored_db.verify_integrity()
        return {
            "ok": bool(rest_integ["ok"] and orig_integ["counts"] == rest_integ["counts"]),
            "backup_path": str(bp),
            "restore_path": str(rt),
            "original_counts": orig_integ["counts"],
            "restored_counts": rest_integ["counts"],
            "restored_schema_version": rest_integ["schema_version"],
        }

    def attach_waveform_to_session(self, session_id: int, tier: str, payload: dict[str, Any], waveform: dict[str, Any]) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE test_sessions SET channel = 'B', tier = ?, payload_json = ?, waveform_json = ? WHERE id = ?",
                (tier, json.dumps(payload, ensure_ascii=False), json.dumps(waveform, ensure_ascii=False), int(session_id)),
            )
