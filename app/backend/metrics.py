"""Force-time records use N, kg and absolute sample times in milliseconds."""
from __future__ import annotations

import csv
import io
import math
import numpy as np
from scipy.integrate import cumulative_trapezoid, trapezoid
from scipy.ndimage import uniform_filter1d
from scipy.signal import find_peaks

from .constants import G_ACCEL as G
from .signal_core import (
    SIGNAL_ALGORITHM_VERSION,
    auto_segment_jump,
    auto_tare_single_or_dual,
    compute_tts_stability,
    compute_window_impulses,
    cumulative_integrate,
    detect_timestamp_gaps,
    integrate_series,
    runs_bool,
)

JUMPS = ("DL-CMJ", "SL-CMJ-L", "SL-CMJ-R", "SJ")
SLOTS = (*JUMPS, "DJ", "10-HOP", "IMTP", "LANDING")
NAMES = {"startMs":"开始", "brakeMs":"刹车", "pushMs":"蹬地", "takeoffMs":"离地",
         "landingMs":"落地", "contactMs":"触地", "endMs":"结束"}
ALIASES = {
    "CMJ": "DL-CMJ", "10HOP": "10-HOP", "HOP10": "10-HOP", "10-HOPS": "10-HOP",
    "SL-CMJ-LEFT": "SL-CMJ-L", "SL-CMJ-RIGHT": "SL-CMJ-R", "SL-L": "SL-CMJ-L", "SL-R": "SL-CMJ-R",
    "DJ30": "DJ", "DJ-30": "DJ", "DJ45": "DJ", "DJ-45": "DJ",
    "TTS": "LANDING", "TTS-30": "LANDING", "TTS30": "LANDING", "LAND": "LANDING",
}


SLOT_IMPLIED_DROP = {
    "DJ30": 30.0, "DJ-30": 30.0, "DJ45": 45.0, "DJ-45": 45.0,
    "TTS-30": 30.0, "TTS30": 30.0,
}


def normalize_slot(raw_name) -> str:
    s = str(raw_name).strip().upper().replace("_", "-")
    return ALIASES.get(s, s)


def _scalar_float(val, err_msg: str) -> float:
    if isinstance(val, (bool, dict, list, tuple, set)):
        raise ValueError(err_msg)
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(err_msg) from exc
    if not math.isfinite(num):
        raise ValueError(err_msg)
    return num


def _column(source, *choices):
    return next((source[x] for x in choices if x in source and source[x] is not None), None)


def _channels(source):
    cols = {str(k).strip().lower(): v for k, v in source.items()}
    return (
        _column(cols, "fz", "fz_total", "force_n", "total_n", "fz_n", "total_fz"),
        _column(cols, "fz_left", "fz_l", "left_n", "left_fz", "fz_left_n", "plate_l_n", "l"),
        _column(cols, "fz_right", "fz_r", "right_n", "right_fz", "fz_right_n", "plate_r_n", "r"),
    )


def parse_waveform_csv(raw_text: str) -> dict:
    """
    Unified waveform CSV parser shared by Commercial Gateway (Trial) and Channel B (ingest_waveform).
    Supports UTF-8 BOM, '#' hardware comment headers, comma/semicolon/tab delimiters,
    trailing empty Excel delimiters, automatic sampling-rate inference from time_s/time_ms/t_ms/t_s,
    and optional self-describing metadata columns (athlete_id, session_id, slot/test_type, bw_kg/massKg, drop_cm/dropCm).
    """
    cleaned = str(raw_text or "").lstrip("\ufeff")
    raw_lines = cleaned.splitlines()
    active_lines: list[tuple[int, str]] = []
    for idx, line in enumerate(raw_lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        active_lines.append((idx, line))
    if not active_lines:
        raise ValueError("CSV 波形文件为空，请提供表头和采样数据。")

    _, header_line = active_lines[0]
    delim = "\t" if ("\t" in header_line and "," not in header_line) else ";" if (";" in header_line and "," not in header_line) else ","
    header_cells = next(csv.reader([header_line], delimiter=delim), [])
    fields = [s.strip().lower() for s in header_cells]
    trailing_empty = 0
    while fields and fields[-1] == "":
        fields.pop()
        trailing_empty += 1
    if not fields or any(f == "" for f in fields) or len(fields) != len(set(fields)):
        raise ValueError("请提供不重复的 CSV 表头。")

    cols: dict[str, list[str]] = {key: [] for key in fields}
    sample_count = 0
    for line_no, line_str in active_lines[1:]:
        row = next(csv.reader([line_str], delimiter=delim), [])
        if not row or all(not c.strip() for c in row):
            continue
        if len(row) > len(fields) and len(row) <= len(fields) + trailing_empty and all(not c.strip() for c in row[len(fields):]):
            row = row[:len(fields)]
        sample_count += 1
        if len(row) != len(fields) or sample_count > 120000:
            raise ValueError(f"请检查第 {line_no} 行列数或记录长度。")
        for key, val in zip(fields, row):
            cols[key].append(val.strip())

    if sample_count == 0:
        raise ValueError("CSV 波形未包含任何有效采样行。")

    meta: dict[str, object] = {}
    for canonical, candidates in (
        ("athleteId", ("athleteid", "athlete_id")),
        ("sessionId", ("sessionid", "session_id")),
        ("slot", ("slot", "test_type")),
        ("test_date", ("test_date", "testdate", "date")),
        ("sport_position", ("sport_position", "sportposition", "position")),
        ("cmj_protocol", ("cmj_protocol", "protocol")),
    ):
        found_vals: set[str] = set()
        raw_slot_tokens: set[str] = set()
        for name in candidates:
            if name in cols:
                for v in cols[name]:
                    if v:
                        if canonical == "slot":
                            raw_slot_tokens.add(v.strip().upper().replace("_", "-"))
                            found_vals.add(normalize_slot(v))
                        else:
                            found_vals.add(v)
        if len(found_vals) > 1:
            raise ValueError("文件中的队员、场次或测试动作不一致。")
        if len(found_vals) == 1:
            meta[canonical] = next(iter(found_vals))
            if canonical == "slot" and len(raw_slot_tokens) == 1:
                imp = SLOT_IMPLIED_DROP.get(next(iter(raw_slot_tokens)))
                if imp is not None:
                    meta["impliedDropCm"] = imp

    for canonical, candidates in (
        ("massKg", ("masskg", "mass_kg", "bw_kg", "body_mass_kg")),
        ("dropCm", ("dropcm", "drop_cm")),
        ("fs", ("fs", "fs_hz", "sample_rate", "sampling_rate")),
    ):
        num_vals: list[float] = []
        for name in candidates:
            if name in cols:
                for v in cols[name]:
                    if v != "":
                        num_vals.append(float(v))
        if num_vals:
            first_num = num_vals[0]
            if not all(math.isfinite(x) and math.isclose(x, first_num, rel_tol=1e-4, abs_tol=1e-4) for x in num_vals):
                raise ValueError(f"文件中的 {canonical} 参数数值不一致。")
            meta[canonical] = first_num

    inferred_fs = None
    t_s_arr = None
    for key, unit_num in (("time_s", 1.0), ("t_s", 1.0), ("time_sec", 1.0), ("time_ms", 1000.0), ("t_ms", 1000.0)):
        if key in cols:
            try:
                times = np.asarray(cols[key], dtype=float)
            except ValueError as exc:
                raise ValueError("时间必须递增且无缺失。") from exc
            dt = np.diff(times)
            if not dt.size or not np.isfinite(dt).all() or (dt <= 0).any():
                raise ValueError("时间必须递增且无缺失。")
            tick = float(np.median(dt))
            t_s_arr = times / unit_num
            inferred_fs = round(unit_num / tick, 5)
            break

    return {"cols": cols, "meta": meta, "inferred_fs": inferred_fs, "t_s": t_s_arr}


def _read(source):
    fs = source.get("fs")
    meta: dict[str, object] = {}
    t_s_arr: np.ndarray | None = None
    if "t_s" in source and source["t_s"] is not None:
        t_s_arr = np.asarray(source["t_s"], dtype=float).ravel()
    if "csv_text" in source:
        parsed = parse_waveform_csv(source["csv_text"])
        cols = parsed["cols"]
        meta = parsed["meta"]
        t_s_arr = parsed.get("t_s")
        for field in ("athleteId", "sessionId"):
            src_val = source.get(field)
            if field in meta and src_val is not None and str(src_val).strip() != "" and str(src_val).strip() != meta[field]:
                raise ValueError("文件中的队员、场次或测试动作不一致。")
        src_slot_raw = source.get("slot", source.get("test_type"))
        if "slot" in meta and src_slot_raw is not None and str(src_slot_raw).strip() != "":
            if normalize_slot(src_slot_raw) != meta["slot"]:
                raise ValueError("文件中的队员、场次或测试动作不一致。")
        if parsed["inferred_fs"] is not None:
            fs = parsed["inferred_fs"]
        elif fs is None and "fs" in meta:
            fs = meta["fs"]
        source = cols
    fs = float(1000 if fs is None else fs)
    if not 100 <= fs <= 5000:
        raise ValueError("采样率需在 100 至 5000 Hz 之间。")
    total, left, right = _channels(source)
    if (left is None) != (right is None) or (total is None and left is None):
        raise ValueError("需要 Fz 总力，或完整的一对 Fz_left、Fz_right（牛顿）。")

    def channel(values):
        try:
            arr = np.asarray(values, dtype=float)
        except ValueError as exc:
            raise ValueError("力值存在缺测或单位异常。") from exc
        if arr.ndim != 1 or not .2 * fs <= len(arr) <= 120000:
            raise ValueError("单条曲线应为 0.2 秒以上、最多 120000 点的一维数组。")
        if not np.isfinite(arr).all() or np.max(np.abs(arr)) > 100000:
            raise ValueError("力值存在缺测或单位异常。")
        return arr

    if total is not None:
        total = channel(total)
    if left is not None:
        left, right = channel(left), channel(right)
        if len(left) != len(right):
            raise ValueError("左右通道长度必须相同。")
        summed = left + right
        if total is not None and (total.shape != summed.shape or not np.allclose(total, summed, atol=2, rtol=.01)):
            raise ValueError("总力与左右板之和不一致。")
        total = summed
    if t_s_arr is not None:
        if t_s_arr.ndim != 1 or len(t_s_arr) != len(total) or not np.isfinite(t_s_arr).all() or (np.diff(t_s_arr) <= 0).any():
            raise ValueError("时间必须递增且与力值点数一致。")
    return fs, total, left, right, meta, t_s_arr


def runs(mask, minimum):
    edges = np.diff(np.r_[0, mask.astype(int), 0])
    return [(int(a), int(b)) for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
            if b - a >= minimum]


def diff(left, right):
    maximum = max(left, right)
    return (left - right) * 100 / maximum if maximum > 0 and min(left, right) >= 0 else None


def _auto_tare_flight_floor(fs: float, f: np.ndarray, l: np.ndarray | None, r: np.ndarray | None, min_flight_s: float):
    """Per-plate independent auto-tare handling both large (>20N) and subtle/opposite-sign (±1.5..65N) drifts."""
    f_corr, l_corr, r_corr, tot_off, l_off, r_off = auto_tare_single_or_dual(
        f, l, r, fs, min_unloaded_s=min_flight_s, min_corr_n=1.5
    )
    rep_off = tot_off if abs(tot_off) >= max(abs(l_off), abs(r_off)) else (l_off if abs(l_off) >= abs(r_off) else r_off)
    return f_corr, l_corr, r_corr, rep_off


def _find_quietest_window(f: np.ndarray, fs: float, limit_idx: int) -> tuple[int, int]:
    """#9: Finds the most stable 300ms standing window prior to movement when initial samples have foot-adjustment sway."""
    default_end = min(int(round(0.30 * fs)), max(20, len(f) // 4))
    first_seg = f[:default_end]
    if len(first_seg) >= 10 and float(np.std(first_seg)) <= 12.0 and float(np.median(first_seg)) >= 150.0:
        return 0, default_end
    win = min(int(round(0.30 * fs)), max(25, limit_idx // 3))
    if limit_idx <= win + 5:
        return 0, default_end
    stride = max(1, int(round(0.01 * fs)))
    best_sd = float("inf")
    best_s = 0
    for s in range(0, limit_idx - win + 1, stride):
        seg = f[s : s + win]
        med = float(np.median(seg))
        if med < 150.0:
            continue
        sd = float(np.std(seg))
        if sd < best_sd:
            best_sd = sd
            best_s = s
    if best_sd < float("inf"):
        return best_s, best_s + win
    return 0, default_end


class Trial:
    def __init__(self, source):
        if not isinstance(source, dict):
            raise ValueError("请提供单条测试记录。")
        self.fs, self.f, self.l, self.r, csv_meta, self.t_s = _read(source)
        raw_slot = next(
            (
                v
                for v in (source.get("slot"), source.get("test_type"), csv_meta.get("slot"))
                if v is not None and (not isinstance(v, str) or v.strip() != "")
            ),
            "DL-CMJ",
        )
        if not isinstance(raw_slot, str):
            raise ValueError("未知测试槽位。")
        raw_slot_norm = raw_slot.strip().upper().replace("_", "-")
        implied_drop = SLOT_IMPLIED_DROP.get(raw_slot_norm) or csv_meta.get("impliedDropCm")
        self.slot = normalize_slot(raw_slot_norm or "DL-CMJ")
        if self.slot not in SLOTS:
            raise ValueError("未知测试槽位。")
        self.metrics, self.alerts, self.notes = {}, [], []
        self.tare_offset_n = 0.0
        if self.slot in (*JUMPS, "DJ", "10-HOP"):
            min_fl = 0.12 if self.slot in JUMPS else 0.06
            self.f, self.l, self.r, tare_off = _auto_tare_flight_floor(self.fs, self.f, self.l, self.r, min_fl)
            self.tare_offset_n = tare_off
            if abs(tare_off) >= 6.0:
                self.notes.append(f"检测到传感器空载零偏约 {tare_off:+.1f} N，已自动归零校正。")
        self.n = len(self.f)
        kg = next(
            (
                source[k]
                for k in ("massKg", "bw_kg", "mass_kg")
                if k in source and source[k] not in (None, "")
            ),
            csv_meta.get("massKg"),
        )
        if kg == "":
            kg = None
        kg_f = _scalar_float(kg, "请核对体重，单位为公斤。") if kg is not None else None
        if kg_f is not None and not 10 <= kg_f <= 400:
            raise ValueError("请核对体重，单位为公斤。")
        self.mass = kg_f

        self._auto_seg = None
        if self.slot in JUMPS:
            self._auto_seg = auto_segment_jump(
                self.f,
                self.fs,
                t_s=self.t_s,
                proto_kind="SJ" if self.slot == "SJ" else "CMJ",
                bw_override_n=(kg_f * G if kg_f is not None else None),
                min_flight_s=0.12,
                g_accel=G,
            )
            self.q_start, self.q_end = self._auto_seg["q_start"], self._auto_seg["q_end"]
            self.quiet = max(10, self.q_end - self.q_start)
            self.rest = float(self._auto_seg["rest_n"])
        else:
            prelim_flights = []
            search_lim = max(self.at(350), self.n // 2)
            self.q_start, self.q_end = _find_quietest_window(self.f, self.fs, search_lim)
            self.quiet = max(10, self.q_end - self.q_start)
            self.rest = float(np.median(self.f[self.q_start:self.q_end]))

        tail = self.f[-min(self.at(400), self.n // 4):]
        if kg_f is not None:
            self.bw = kg_f * G
        elif self.slot in ("DJ", "10-HOP", "LANDING"):
            self.bw = float(np.median(tail))
        elif self.slot == "IMTP":
            tail_med = float(np.median(tail))
            tail_sd = float(np.std(tail))
            if 200.0 <= tail_med <= 3925.0 and tail_sd <= 15.0 and self.rest > tail_med * 1.06:
                self.bw = tail_med
                self.notes.append("检测到等长拉发力前存在预拉紧载荷，已自动采用松手静站段校准真实体重。")
            else:
                self.bw = self.rest
        else:
            self.bw = self.rest
        if kg_f is None and (
            not 98 <= (self.bw or 0) <= 3925
            or (self.slot in ("DJ", "10-HOP", "LANDING") and np.std(tail) > .06 * (self.bw or 1))
        ):
            self.bw = None
        self.events = []
        self.auto_points: dict[str, int] = {}
        self.auto_markers_ms: dict[str, float] = {}
        self.manual_marker_diff_ms: dict[str, float] = {}
        self.marker_source = "auto"
        raw_markers = source.get("markers")
        if raw_markers is not None and not isinstance(raw_markers, dict):
            raise ValueError("特征点须使用毫秒键值。")
        self._mark(raw_markers or {})
        raw_drop = next(
            (
                source[k]
                for k in ("dropCm", "drop_cm")
                if k in source and source[k] not in (None, "")
            ),
            csv_meta.get("dropCm"),
        )
        if raw_drop == "":
            raw_drop = None
        if raw_drop is not None:
            drop_f = _scalar_float(raw_drop, "请检查跌落高度。")
            if not 0 < drop_f <= 300:
                raise ValueError("请检查跌落高度。")
            self.drop = drop_f
        elif implied_drop is not None:
            self.drop = implied_drop
        elif self.slot == "LANDING":
            self.drop = 30.0
        else:
            self.drop = None

    def at(self, ms):
        val = _scalar_float(ms, "特征点须使用有限毫秒数值。")
        if self.t_s is not None and len(self.t_s) > 1:
            t0 = float(self.t_s[0])
            target_s = t0 + val / 1000.0
            idx = int(np.searchsorted(self.t_s, target_s))
            if idx <= 0:
                return 0 if target_s >= t0 - 0.5 / self.fs else -1
            if idx >= len(self.t_s):
                return len(self.t_s) - 1 if target_s <= float(self.t_s[-1]) + 0.5 / self.fs else len(self.t_s)
            return idx if abs(float(self.t_s[idx]) - target_s) < abs(float(self.t_s[idx - 1]) - target_s) else (idx - 1)
        return round(val * self.fs / 1000)

    def ms(self, index):
        if self.t_s is not None and 0 <= int(index) < len(self.t_s):
            return round(float(self.t_s[int(index)] - self.t_s[0]) * 1000.0, 5)
        return round(float(index) * 1000 / self.fs, 5)

    def _span_s(self, a: int, b: int) -> float:
        if self.t_s is not None and 0 <= a < len(self.t_s) and 0 <= b < len(self.t_s):
            return float(self.t_s[b] - self.t_s[a])
        return float(b - a) / self.fs

    def _mark(self, override):
        if not isinstance(override, dict):
            raise ValueError("特征点须使用毫秒键值。")
        f, n, fs = self.f, self.n, self.fs
        points = {}
        auto_defaults = {}

        def use(key, default):
            d_idx = int(default)
            auto_defaults[key] = d_idx
            i = self.at(override[key]) if key in override else d_idx
            if not 0 <= i < n:
                raise ValueError("特征点超出曲线范围。")
            points[key] = i
            return i

        if self.slot in JUMPS:
            seg = self._auto_seg or auto_segment_jump(
                f, fs, t_s=self.t_s, proto_kind="SJ" if self.slot == "SJ" else "CMJ",
                bw_override_n=self.bw, min_flight_s=0.12, g_accel=G,
            )
            if not seg["flight_found"]:
                self.notes.append("未自动识别腾空段，请核对离地和落地标记。")
            off = use("takeoffMs", seg["idx_to"])
            land = use("landingMs", seg["idx_land"])
            start = use("startMs", seg["idx_onset"])
            if off - start < 4:
                raise ValueError("动作起点须早于离地。")
            if self.slot != "SJ":
                if start == seg["idx_onset"] and off == seg["idx_to"]:
                    auto_brake = seg["idx_unw_end"]
                    auto_push = seg["idx_brake_end"]
                else:
                    dt_s = 1.0 / fs
                    t_sub = self.t_s[start : off + 1] if self.t_s is not None else None
                    bw_ref = self.bw or self.rest
                    acc = (f[start : off + 1] - bw_ref) / max(1e-6, bw_ref / G)
                    vel = cumulative_integrate(acc, t_s=t_sub, dt=dt_s)
                    disp = cumulative_integrate(vel, t_s=t_sub, dt=dt_s)
                    low = int(np.argmin(vel))
                    if low < 1 or low >= len(vel) - 2:
                        low = max(1, len(vel) // 3)
                    auto_brake = start + low
                    rel_push = int(np.argmin(disp))
                    if rel_push <= low or rel_push >= len(vel) - 1:
                        cross = np.flatnonzero(vel[low + 1 :] >= 0)
                        rel_push = (low + 1 + int(cross[0])) if cross.size else (len(vel) + low) // 2
                    auto_push = start + rel_push
                brake = use("brakeMs", auto_brake)
                use("pushMs", min(off - 1, max(brake + 1, auto_push)))
            order = ["startMs"] + ([] if self.slot == "SJ" else ["brakeMs", "pushMs"]) + ["takeoffMs", "landingMs", "endMs"]
            use("endMs", n - 1)
        elif self.slot in ("DJ", "10-HOP"):
            contacts = runs(f >= 20, fs * .012)
            raw_events = [(a, b, c) for (a, b), (c, _) in zip(contacts, contacts[1:])
                          if b - a >= .035 * fs and c - b >= .06 * fs]
            if len(raw_events) > 1 and raw_events[0][0] == 0 and raw_events[0][1] > .5 * fs:
                raw_events = raw_events[1:]
            if self.slot == "DJ":
                events = raw_events[:1]
            else:
                chains = []
                for ev in raw_events:
                    if chains and chains[-1][-1][2] == ev[0]:
                        chains[-1].append(ev)
                    else:
                        chains.append([ev])
                best_chain = max(chains, key=len) if chains else []
                events = best_chain[:10]
            if not events:
                self.notes.append("未识别完整反弹，请核对触地、离地和再次落地。")
                events = [(n // 5, n // 2, 4 * n // 5)]
            order = []
            for j, (a, b, c) in enumerate(events):
                suffix = str(j + 1) if j else ""
                first = "landingMs" + (str(j) if j > 1 else "") if j else "contactMs"
                if not j:
                    use(first, a)
                    order.append(first)
                off, land = "takeoffMs" + suffix, "landingMs" + suffix
                use(off, b)
                use(land, c)
                order.extend([off, land])
                self.events.append((first, off, land))
        elif self.slot == "IMTP":
            q_sd = float(np.std(f[self.q_start:self.q_end]))
            active = runs(f > self.rest + max(30, 5 * q_sd), .02 * fs)
            use("startMs", active[0][0] if active else n // 4)
            use("endMs", n - 1)
            order = ["startMs", "endMs"]
        else:
            contact = runs(f >= 20, .025 * fs)
            use("contactMs", contact[0][0] if contact else n // 5)
            use("endMs", n - 1)
            order = ["contactMs", "endMs"]
        if set(override) - set(order) or any(points[a] >= points[b] for a, b in zip(order, order[1:])):
            raise ValueError("特征点名称或顺序错误，请保持各点从左到右排列。")
        self.p = {key: points[key] for key in order}
        self.auto_points = {key: auto_defaults[key] for key in order if key in auto_defaults}
        self.auto_markers_ms = {key: self.ms(idx) for key, idx in self.auto_points.items()}
        self.manual_marker_diff_ms = {
            key: round(self.ms(self.p[key]) - self.ms(self.auto_points[key]), 5)
            for key in order
            if key in self.auto_points and self.p[key] != self.auto_points[key]
        }
        self.marker_source = "manual" if self.manual_marker_diff_ms else "auto"

    def public(self):
        labels = {k: NAMES[k.rstrip("0123456789")] + k[len(k.rstrip("0123456789")):] for k in self.p}
        raw = dict(slot=self.slot, fs=self.fs, Fz=self.f.tolist(),
                   markers={k: self.ms(i) for k, i in self.p.items()}, labels=labels)
        if self.l is not None:
            raw.update(Fz_left=self.l.tolist(), Fz_right=self.r.tolist())
        if self.t_s is not None:
            raw["t_s"] = self.t_s.tolist()
        if self.mass is not None:
            raw["massKg"] = self.mass
        if self.drop is not None:
            raw["dropCm"] = self.drop
        return raw

    def tag(self, code, title, a, b):
        if not any(x["code"] == code for x in self.alerts):
            self.alerts.append(dict(code=code, label=title, slot=self.slot,
                                    startMs=self.ms(max(0, a)), endMs=self.ms(min(self.n - 1, b))))

    def bilateral(self, a, b, key, net=False):
        if self.l is None or self.slot.startswith("SL-") or b - a < 2:
            return None
        imp = compute_window_impulses(
            self.l,
            self.r,
            a,
            b,
            t_s=self.t_s,
            dt=1.0 / self.fs,
            bw_n=(self.bw or self.rest),
            q_start=self.q_start,
            q_end=self.q_end,
        )
        chosen = imp["net_equal_half_bw"] if net else imp["gross"]
        self.metrics[key] = chosen["signed_asym_pct"]
        if imp["status"] == "gap_review":
            self.notes.append("所选区间存在采样时间戳缺口，已暂停该项左右差自动判级。")
        elif self.metrics[key] is None and net:
            self.notes.append("分侧净冲量方向异常，请复核力板归零和动作分段。")
        left, right = self.l[a:b], self.r[a:b]
        ref_bw = self.bw or (float(np.percentile(left + right, 75)) * 0.55 if len(left) else 0.0)
        if ref_bw > 120.0 and len(left) > self.at(35):
            active = (left + right) > .6 * ref_bw
            separated = active & (abs(left - right) > .15 * np.maximum(left, right))
            zones = runs(separated, .03 * self.fs)
            smooth = max(1, self.at(12))
            lp = int(np.argmax(uniform_filter1d(left, smooth)))
            rp = int(np.argmax(uniform_filter1d(right, smooth)))
            if zones:
                lo, hi = max(zones, key=lambda z: z[1] - z[0])
                self.tag("split", "两侧用力分开，注意单腿硬扛", a + lo, a + hi)
            elif abs(lp - rp) > self.at(25) and min(np.ptp(left), np.ptp(right)) > .3 * ref_bw:
                self.tag("lag", "两脚发力高峰不同步", a + min(lp, rp), a + max(lp, rp))
        return imp

    def impact(self, a, b):
        if not self.bw:
            return
        window = self.f[a:min(a + self.at(50) + 1, b)]
        if window.size < 3:
            return
        peak = int(np.argmax(window))
        if window[peak] > 3 * self.bw and window[peak] - min(window[0], self.bw) > 2 * self.bw:
            self.tag("impact", "落地硬砸，膝踝缓冲不足", a, min(a + self.at(50), b))

    def landing(self, a, b):
        self.impact(a, b)
        self.bilateral(a, min(a + self.at(250), b), "landingAsymPct")
        if not self.bw:
            self.notes.append("请提供体重或保留末端静站段，暂不能判断落地稳定时间。")
            return
        section = self.f[a:b + 1]
        t_sub = self.t_s[a:b + 1] if self.t_s is not None else None
        rel_idx, tts_s, _ = compute_tts_stability(section, self.bw, self.fs, hold_s=0.50, t_s=t_sub)
        self.metrics.update(landingPeakBW=float(section.max() / self.bw),
                            ttsMs=round(tts_s * 1000.0, 5) if tts_s is not None else None)
        if rel_idx is None:
            self.notes.append("未记录到持续站稳，请延长录制并复测。")

    def jump(self):
        p, m, fs = self.p, self.metrics, self.fs
        start, off, land = p["startMs"], p["takeoffMs"], p["landingMs"]
        push = p.get("pushMs", start)
        ttt_s = self._span_s(start, off)
        flight = self._span_s(off, land)
        if not self.bw or ttt_s < .08 or not .1 <= flight <= 1.5 or np.mean(self.f[off:land] < 20) < .75:
            raise ValueError("请核对体重、静站段及离地到落地的腾空区间。")

        gap_contact = detect_timestamp_gaps(self.t_s, fs, start, land)
        if gap_contact["has_gap"]:
            self.notes.append(f"动作区间检测到采样时间戳缺口（最大 {gap_contact['max_gap_s']*1000:.0f} ms），请复核原始采集。")

        h_ft_m = G * (flight ** 2) / 8.0
        h_ft_cm = h_ft_m * 100.0
        mass_kg = self.bw / G
        t_contact = self.t_s[start : off + 1] if self.t_s is not None else None
        net_imp = integrate_series(self.f[start : off + 1] - self.bw, t_s=t_contact, dt=1.0 / fs)
        v_to = net_imp / mass_kg if mass_kg > 0 else 0.0
        h_imp_m = (v_to * v_to / (2.0 * G)) if v_to > 0 else 0.0
        h_imp_cm = h_imp_m * 100.0

        auto_off = self.auto_points.get("takeoffMs", off)
        auto_land = self.auto_points.get("landingMs", land)
        flight_marker_edited = (abs(off - auto_off) > 2) or (abs(land - auto_land) > 2)
        if gap_contact["has_gap"]:
            primary_h_method = "ft"
            fallback_reason = "TIMESTAMP_GAP_IN_CONTACT"
            active_h_m = h_ft_m
            active_h_cm = h_ft_cm
        elif flight_marker_edited:
            primary_h_method = "ft"
            fallback_reason = "MANUAL_FLIGHT_MARKER_OVERRIDE"
            active_h_m = h_ft_m
            active_h_cm = h_ft_cm
        elif h_imp_cm > 3.0 and (0.5 * h_ft_m <= h_imp_m <= 1.35 * h_ft_m):
            primary_h_method = "impulse"
            fallback_reason = None
            active_h_m = h_imp_m
            active_h_cm = round(h_imp_cm, 2)
        else:
            primary_h_method = "ft"
            fallback_reason = "IMPULSE_DRIFT_OUTSIDE_FLIGHT_BOUNDS"
            active_h_m = h_ft_m
            active_h_cm = h_ft_cm

        force = self.f[push:off]
        t_push = self.t_s[push : off + 1] if self.t_s is not None else None
        m.update(
            heightCm=active_h_cm,
            flightHeightCm=h_ft_cm,
            primaryHeightMethod=primary_h_method,
            heightFallbackReason=fallback_reason,
            flightMs=flight * 1000.0,
            takeoffMs=round(ttt_s * 1000.0, 5),
            peakBW=float(force.max() / self.bw),
            rsiMod=(active_h_m / ttt_s) if ttt_s > 0 else None,
            rsiModImpulse=(h_imp_m / ttt_s) if (ttt_s > 0 and h_imp_m > 0) else None,
            rsiModFlight=(h_ft_m / ttt_s) if ttt_s > 0 else None,
            pushImpulseNs=integrate_series(self.f[push : off + 1] - self.bw, t_s=t_push, dt=1.0 / fs),
            markerSource=self.marker_source,
            autoMarkersMs=dict(self.auto_markers_ms),
            manualMarkerDiffMs=dict(self.manual_marker_diff_ms),
            algorithmVersion=SIGNAL_ALGORITHM_VERSION,
        )
        if h_imp_cm > 3.0:
            m["impulseHeightCm"] = round(h_imp_cm, 2)

        push_imp = self.bilateral(push, off, "pushAsymPct", net=False)
        if push_imp is not None:
            m["pushGrossAsymPct"] = push_imp["gross"]["signed_asym_pct"]
            m["pushNetEqualBwAsymPct"] = push_imp["net_equal_half_bw"]["signed_asym_pct"]
            m["pushNetPlateQuietAsymPct"] = push_imp["net_plate_quiet_mean"]["signed_asym_pct"]

        if self.slot == "SJ":
            m["preDip"] = bool(np.min(force[:max(1, len(force) // 3)]) < .93 * self.bw)
            if m["preDip"]:
                self.notes.append("静蹲跳起跳前有预蹲，请重测，暂不比较借力。")
        else:
            brake = p["brakeMs"]
            # Legacy brakeAsymPct keeps versioned net-equal-BW semantics; new consumers read brakeGrossAsymPct!
            brake_imp = self.bilateral(brake, push, "brakeAsymPct", net=True)
            if brake_imp is not None:
                m["brakeGrossAsymPct"] = brake_imp["gross"]["signed_asym_pct"]
                m["brakeNetEqualBwAsymPct"] = brake_imp["net_equal_half_bw"]["signed_asym_pct"]
                m["brakeNetPlateQuietAsymPct"] = brake_imp["net_plate_quiet_mean"]["signed_asym_pct"]
                m["brakingImpulseDetail"] = brake_imp
            dt_brake = self._span_s(brake, push)
            m["brakeRfd"] = float((self.f[push] - self.f[brake]) * G / self.bw / dt_brake) if dt_brake > 0 else 0.0
            t_ecc = self.t_s[start : push + 1] if self.t_s is not None else None
            vel = cumulative_integrate((self.f[start : push + 1] / self.bw - 1.0) * G, t_s=t_ecc, dt=1.0 / fs)
            depth = -integrate_series(vel, t_s=t_ecc, dt=1.0 / fs)
            m["stiffnessNm"] = float(self.f[push] / depth) if .02 < depth < .9 else None
            if dt_brake > .21 and m["brakeRfd"] < 80 and np.max(self.f[brake:push]) < 2.4 * self.bw:
                self.tag("flat", "下蹲刹车拖得久，回弹借力慢", brake, push)

        m["metricMeta"] = {
            "heightCm": {
                "unit": "cm",
                "method": primary_h_method,
                "fallback_reason": fallback_reason,
                "marker_source": self.marker_source,
                "status": "degraded_gap" if gap_contact["has_gap"] else "valid",
                "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            },
            "brakeGrossAsymPct": {
                "unit": "%",
                "method": "gross_impulse",
                "baseline_mode": "zero",
                "phase": "braking",
                "algorithm_version": SIGNAL_ALGORITHM_VERSION,
            },
            "brakeAsymPct": {
                "unit": "%",
                "method": "net_impulse",
                "baseline_mode": "equal_half_bw",
                "phase": "braking",
                "legacy_alias": True,
                "version": "legacy-net-v1",
            },
        }

        smooth = uniform_filter1d(force, max(1, self.at(14)))
        peaks, _ = find_peaks(smooth, distance=max(1, self.at(55)), prominence=.16 * self.bw, height=1.1 * self.bw)
        for i, j in zip(peaks, peaks[1:]):
            if min(smooth[i], smooth[j]) - np.min(smooth[i:j]) >= .25 * self.bw:
                self.tag("double", "起跳发力脱节，中途有泄力", push + i, push + j)
                break
        if h_imp_cm > 3.0 and (h_ft_cm - h_imp_cm) > 4.5:
            self.tag("tuck", "疑似空中屈膝收腿，腾空跳高虚高", off, land)
            self.notes.append(f"腾空法跳高 {h_ft_cm:.1f} cm 明显高于冲量法推算 {h_imp_cm:.1f} cm，请核对落地是否屈膝收腿延迟触地。")
        if self.slot in ("SL-CMJ-L", "SL-CMJ-R") and self.l is not None and self.r is not None:
            l_active = float(np.percentile(self.l[self.q_start:off], 90)) >= float(np.percentile(self.r[self.q_start:off], 90))
            stance = self.l if l_active else self.r
            free = self.r if l_active else self.l
            if float(np.median(stance[self.q_start:self.q_end])) > 180.0 and float(np.median(free[self.q_start:self.q_end])) < 40.0:
                touch_thresh = max(45.0, 0.08 * self.bw)
                touch_end = min(p["endMs"], land + int(0.50 * fs))
                touches = runs(free[start : touch_end + 1] > touch_thresh, max(3, int(0.015 * fs)))
                if touches:
                    ta, tb = max(touches, key=lambda z: z[1] - z[0])
                    self.tag("touch", "悬空脚触碰另一块力台借力", start + ta, start + tb)
                    self.notes.append("检测到悬空侧脚触碰另一块力台分担受力，本次单脚落地站稳读数仅供参考，建议重测。")
        self.landing(land, p["endMs"])

    def rebound(self):
        items = []
        for first,off,land in self.events:
            a,b,c = self.p[first],self.p[off],self.p[land]
            contact, flight = (b-a)/self.fs, (c-b)/self.fs
            if not .04 <= contact <= 1 or not .06 <= flight <= 1.5 or np.mean(self.f[b:c]<20)<.75 or np.mean(self.f[a:b]>=20)<.7:
                raise ValueError("请核对触地、离地和下一次落地的位置。")
            h = G*flight**2/8
            entry = dict(gctMs=contact*1000, flightMs=flight*1000, heightCm=h*100,
                         rsi=flight/contact, rsiHeight=h/contact)
            if self.slot=="DJ" and self.drop and self.bw:
                velocity = cumulative_trapezoid((self.f[a:b+1]/self.bw-1)*G,dx=1/self.fs,initial=0)
                velocity -= math.sqrt(2*G*float(self.drop)/100)
                compression = -float(np.min(cumulative_trapezoid(velocity,dx=1/self.fs,initial=0)))
                if velocity[-1]>0 and .02<compression<.9:
                    entry["stiffnessNm"] = float(max(self.f[a:b])/compression)
            if self.slot=="10-HOP" and self.bw:
                # Dalleau spring-mass estimate for consecutive hopping only.
                entry["stiffnessNm"] = self.bw/G*math.pi*(flight+contact)/(contact**2*((flight+contact)/math.pi-contact/4))
            items.append(entry)
            self.impact(a,b)
            if contact>.25 and entry["rsi"]<1.5:
                self.tag("slow","触地后下沉久，回弹偏慢",a,b)
            if self.l is not None:
                self.bilateral(a,b,"contactAsymPct")
                entry["contactAsymPct"] = self.metrics.get("contactAsymPct")
        for key in items[0]:
            values = [x[key] for x in items if x.get(key) is not None]
            self.metrics[key] = (max(values,key=abs) if key=="contactAsymPct" else float(np.mean(values))) if values else None
        if not self.bw:
            self.notes.append("未检测到静立体重段，建议填入体重以解锁落地硬砸冲击倍数与下肢刚度评估。")
        # #13: Detect late-stage stiffness / RSI collapse across consecutive hops
        if self.slot == "10-HOP" and len(items) >= 6:
            early_slice = items[1:4] if len(items) >= 7 else items[:3]
            late_slice = items[-3:]
            early_rsi = float(np.mean([x["rsi"] for x in early_slice]))
            late_rsi = float(np.mean([x["rsi"] for x in late_slice]))
            if early_rsi > 0:
                decay_pct = (early_rsi - late_rsi) / early_rsi * 100.0
                self.metrics["rsiDecayPct"] = round(decay_pct, 1)
                if decay_pct >= 20.0:
                    a_fade = self.p[self.events[-3][0]]
                    b_fade = self.p[self.events[-1][2]]
                    self.tag("fade", "后半程触地变慢、连续反弹掉劲", a_fade, b_fade)
        self.metrics.update(jumps=items,count=len(items))
        if self.slot=="10-HOP" and len(items)<10:
            self.notes.append(f"只检出 {len(items)} 次完整反弹，按已测次数汇总，请核对。")

    def measure(self):
        if self.slot in JUMPS:
            self.jump()
        elif self.slot in ("DJ","10-HOP"):
            self.rebound()
        elif self.slot=="LANDING":
            if np.max(self.f[self.p["contactMs"]:self.p["endMs"]]) < 20:
                raise ValueError("所选区间未记录到触地载荷。")
            self.landing(self.p["contactMs"],self.p["endMs"])
            self.metrics["dropCm"] = float(self.drop)
        else:
            a,b = self.p["startMs"],self.p["endMs"]
            if not self.bw:
                raise ValueError("等长拉需要体重或开始前的静站段。")
            peak = float(np.max(self.f[a:b+1]))
            if peak<=self.bw:
                raise ValueError("所选区间没有超过体重的有效拉力。")
            self.metrics.update(peakBW=peak/self.bw, peakN=peak,
                                at250Pct=100*float(self.f[a+self.at(250)])/peak if b-a>=self.at(250) else None)
            self.bilateral(a,b,"pullAsymPct")
        return self
