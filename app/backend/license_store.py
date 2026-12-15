"""Server-only entitlements. SQLite serializes the final debit across workers."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import sqlite3
from pathlib import Path

DEMO_KEY = "FP-DEMO"
UTC = timezone.utc


class GateError(Exception):
    def __init__(self, status, code, message, quota=None):
        super().__init__(message)
        self.status = status
        self.payload = dict(code=code, error=message, quota=quota)


def fingerprint(key):
    if not isinstance(key, str) or not 1 <= len(key.strip()) <= 256 or not key.strip().isascii():
        raise GateError(401, "Invalid License", "授权码无效，请重新输入。")
    return hashlib.sha256(key.strip().encode()).hexdigest()


def expiry(value):
    when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if not when.tzinfo:
        raise ValueError("到期时间需要带时区。")
    return when.astimezone(UTC).isoformat(timespec="seconds")


class LicenseStore:
    def __init__(self, path, *, demo=True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS licenses (
                digest TEXT PRIMARY KEY, plan TEXT NOT NULL,
                remaining INTEGER NOT NULL CHECK (remaining >= 0),
                expires TEXT NOT NULL)""")
            if demo:
                con.execute("INSERT OR IGNORE INTO licenses VALUES (?, ?, ?, ?)",
                            (fingerprint(DEMO_KEY), "联调测试包", 20,
                             expiry(datetime.now(UTC) + timedelta(days=365))))

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def _get(con, digest):
        row = con.execute("SELECT plan, remaining, expires FROM licenses WHERE digest=?", (digest,)).fetchone()
        if not row:
            raise GateError(401, "Invalid License", "授权码无效，请重新输入。")
        plan, remaining, expires = row
        expired = datetime.fromisoformat(expires) <= datetime.now(UTC)
        return dict(planName=plan, remainingQuota=remaining, expiresAt=expires,
                    expired=expired, locked=expired or remaining == 0)

    @staticmethod
    def require(quota):
        if quota["locked"]:
            if quota["expired"]:
                raise GateError(402, "License Expired", "授权已到期，请续期或更换授权码。", quota)
            raise GateError(402, "Quota Exhausted", "云端诊断算力配额已耗尽。", quota)

    def status(self, key):
        with closing(self.connect()) as con:
            return self._get(con, fingerprint(key))

    def diagnose(self, key, compute):
        # Reject locked clients before doing work. Do not hold a database lock during numerical work.
        self.require(self.status(key))
        result = compute()
        digest = fingerprint(key)
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            self.require(self._get(con, digest))
            con.execute("UPDATE licenses SET remaining=remaining-1 WHERE digest=?", (digest,))
            quota = self._get(con, digest)
        return {**result, "quota": quota}

    def manage(self, body):
        digest = fingerprint(body.get("licenseKey"))
        mode, amount = body.get("action"), body.get("amount")
        if mode not in ("reset", "topup") or type(amount) is not int or not 0 <= amount <= 10**8:
            raise ValueError("请选择 reset 或 topup，并提供非负整数 amount。")
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT plan, remaining, expires FROM licenses WHERE digest=?", (digest,)).fetchone()
            if not row and (mode != "reset" or not body.get("expiresAt")):
                raise ValueError("新授权需要 reset 和 expiresAt。")
            total = amount + (row[1] if mode == "topup" else 0)
            plan = body.get("planName", row[0] if row else "企业授权")
            if not isinstance(plan, str) or not 1 <= len(plan.strip()) <= 64:
                raise ValueError("套餐名称不合法。")
            expires = expiry(body["expiresAt"]) if "expiresAt" in body else row[2]
            con.execute("INSERT OR REPLACE INTO licenses VALUES (?,?,?,?)", (digest, plan, total, expires))
            return self._get(con, digest)
