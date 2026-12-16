"""Force-time records use N, kg and absolute sample times in milliseconds."""
from __future__ import annotations

import csv
import io
import math
import numpy as np
from scipy.integrate import cumulative_trapezoid, trapezoid
from scipy.ndimage import uniform_filter1d
from scipy.signal import find_peaks

G = 9.80665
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


def normalize_slot(raw_name) -> str:
    s = str(raw_name).strip().upper().replace("_", "-")
    return ALIASES.get(s, s)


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
        for name in candidates:
            if name in cols:
                vals = {normalize_slot(v) if canonical == "slot" else v for v in cols[name] if v}
                found_vals |= vals
        if len(found_vals) > 1:
            raise ValueError("文件中的队员、场次或测试动作不一致。")
        if len(found_vals) == 1:
            meta[canonical] = next(iter(found_vals))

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
            if np.max(abs(dt - tick)) > .05 * tick:
                raise ValueError("采样间隔不均匀，请检查丢帧。")
            inferred_fs = round(unit_num / tick, 5)
            break

    return {"cols": cols, "meta": meta, "inferred_fs": inferred_fs}


def _read(source):
    fs = source.get("fs")
    meta: dict[str, object] = {}
    if "csv_text" in source:
        parsed = parse_waveform_csv(source["csv_text"])
        cols = parsed["cols"]
        meta = parsed["meta"]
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
    return fs, total, left, right, meta


def runs(mask, minimum):
    edges = np.diff(np.r_[0, mask.astype(int), 0])
    return [(int(a), int(b)) for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
            if b - a >= minimum]


def diff(left, right):
    maximum = max(left, right)
    return (left - right) * 100 / maximum if maximum > 0 and min(left, right) >= 0 else None


class Trial:
    def __init__(self, source):
        if not isinstance(source, dict):
            raise ValueError("请提供单条测试记录。")
        self.fs, self.f, self.l, self.r, csv_meta = _read(source)
        raw_slot = source.get("slot", source.get("test_type", csv_meta.get("slot", "DL-CMJ")))
        self.slot = normalize_slot(raw_slot or "DL-CMJ")
        if self.slot not in SLOTS:
            raise ValueError("未知测试槽位。")
        self.n = len(self.f)
        self.quiet = min(self.at(300), self.n // 4)
        self.rest = float(np.median(self.f[:self.quiet]))
        kg = source.get("massKg", source.get("bw_kg", source.get("mass_kg", csv_meta.get("massKg"))))
        if kg == "":
            kg = None
        if kg is not None and not 10 <= float(kg) <= 400:
            raise ValueError("请核对体重，单位为公斤。")
        tail = self.f[-min(self.at(400), self.n//4):]
        self.mass = float(kg) if kg is not None else None
        self.bw = float(kg)*G if kg is not None else (
            float(np.median(tail)) if self.slot in ("DJ","10-HOP","LANDING") else self.rest)
        if kg is None and (not 98 <= self.bw <= 3925 or
                            (self.slot in ("DJ","10-HOP","LANDING") and np.std(tail) > .06*self.bw)):
            self.bw = None
        self.metrics, self.alerts, self.notes = {}, [], []
        self.events = []
        self._mark(source.get("markers") or {})
        raw_drop = source.get("dropCm", source.get("drop_cm", csv_meta.get("dropCm")))
        if raw_drop == "":
            raw_drop = None
        self.drop = raw_drop if self.slot != "LANDING" else (raw_drop or 30)
        if self.drop is not None and not 0 < float(self.drop) <= 300:
            raise ValueError("请检查跌落高度。")

    def at(self, ms):
        return round(float(ms)*self.fs/1000)

    def ms(self, index):
        return round(float(index)*1000/self.fs, 5)

    def _mark(self, override):
        if not isinstance(override, dict):
            raise ValueError("特征点须使用毫秒键值。")
        f, n, fs = self.f, self.n, self.fs
        points = {}
        def use(key, default):
            i = self.at(override[key]) if key in override else int(default)
            if not 0 <= i < n:
                raise ValueError("特征点超出曲线范围。")
            points[key] = i
            return i
        if self.slot in JUMPS:
            flights = [(a,b) for a,b in runs(f < 20, fs*.12) if a > self.quiet and b < n]
            off, land = max(flights, key=lambda x:x[1]-x[0], default=(int(.5*n),int(.8*n)))
            if not flights:
                self.notes.append("未自动识别腾空段，请核对离地和落地标记。")
            off = use("takeoffMs",off)
            land = use("landingMs",land)
            moving = runs(np.abs(f[:off]-self.rest) > max(15,5*np.std(f[:self.quiet])), .012*fs)
            start = use("startMs",max(1,moving[0][0]-1) if moving else off//3)
            if off-start < 4:
                raise ValueError("动作起点须早于离地。")
            if self.slot != "SJ":
                v = cumulative_trapezoid(f[start:off]-(self.bw or self.rest), initial=0)
                low = int(np.argmin(v))
                if low < 1 or low >= len(v)-2:
                    low = len(v)//3
                brake = use("brakeMs", start+low)
                cross = np.flatnonzero(v[low+1:] >= 0)
                push = start+low+1+int(cross[0]) if cross.size else (off+brake)//2
                use("pushMs",min(off-1,max(brake+1,push)))
            order = ["startMs"] + ([] if self.slot=="SJ" else ["brakeMs","pushMs"]) + ["takeoffMs","landingMs","endMs"]
            use("endMs", n-1)
        elif self.slot in ("DJ","10-HOP"):
            contacts = runs(f >= 20, fs*.012)
            events = [(a,b,c) for (a,b),(c,_) in zip(contacts,contacts[1:])
                      if b-a >= .035*fs and c-b >= .06*fs]
            if len(events)>1 and events[0][0] == 0 and events[0][1] > .5*fs:
                events = events[1:]
            if self.slot == "DJ":
                events = events[:1]
            else:
                events = events[:10]
            if not events:
                self.notes.append("未识别完整反弹，请核对触地、离地和再次落地。")
                events = [(n//5, n//2, 4*n//5)]
            order = []
            for j,(a,b,c) in enumerate(events):
                suffix = str(j+1) if j else ""
                first = "landingMs"+(str(j) if j>1 else "") if j else "contactMs"
                if not j:
                    use(first, a)
                    order.append(first)
                off, land = "takeoffMs"+suffix, "landingMs"+suffix
                use(off,b)
                use(land,c)
                order.extend([off,land])
                self.events.append((first,off,land))
        elif self.slot == "IMTP":
            active = runs(f > self.rest+max(30,5*np.std(f[:self.quiet])), .02*fs)
            use("startMs",active[0][0] if active else n//4)
            use("endMs", n-1)
            order = ["startMs","endMs"]
        else:
            contact = runs(f >= 20, .025*fs)
            use("contactMs",contact[0][0] if contact else n//5)
            use("endMs",n-1)
            order = ["contactMs","endMs"]
        if set(override)-set(order) or any(points[a]>=points[b] for a,b in zip(order,order[1:])):
            raise ValueError("特征点名称或顺序错误，请保持各点从左到右排列。")
        self.p = {key:points[key] for key in order}

    def public(self):
        labels = {k:NAMES[k.rstrip("0123456789")]+k[len(k.rstrip("0123456789")):] for k in self.p}
        raw = dict(slot=self.slot, fs=self.fs, Fz=self.f.tolist(),
                   markers={k:self.ms(i) for k,i in self.p.items()}, labels=labels)
        if self.l is not None:
            raw.update(Fz_left=self.l.tolist(), Fz_right=self.r.tolist())
        if self.mass is not None:
            raw["massKg"] = self.mass
        if self.drop is not None:
            raw["dropCm"] = self.drop
        return raw

    def tag(self, code, title, a, b):
        if not any(x["code"]==code for x in self.alerts):
            self.alerts.append(dict(code=code, label=title, slot=self.slot,
                                    startMs=self.ms(max(0,a)), endMs=self.ms(min(self.n-1,b))))

    def bilateral(self, a, b, key, net=False):
        if self.l is None or self.slot.startswith("SL-") or b-a < 2:
            return
        def impulse(side):
            baseline = np.median(side[:self.quiet]) if net else 0
            return float(trapezoid(side[a:b+1]-baseline, dx=1/self.fs))
        self.metrics[key] = diff(impulse(self.l),impulse(self.r))
        if self.metrics[key] is None:
            self.notes.append("分侧净冲量方向异常，请复核力板归零和动作分段。")
        left, right = self.l[a:b],self.r[a:b]
        if self.bw and len(left)>self.at(35):
            active = (left+right) > .6*self.bw
            separated = active & (abs(left-right) > .15*np.maximum(left,right))
            zones = runs(separated, .03*self.fs)
            smooth = max(1,self.at(12))
            lp = int(np.argmax(uniform_filter1d(left,smooth)))
            rp = int(np.argmax(uniform_filter1d(right,smooth)))
            if zones:
                lo,hi = max(zones,key=lambda z:z[1]-z[0])
                self.tag("split","两侧用力分开，注意单腿硬扛",a+lo,a+hi)
            elif abs(lp-rp)>self.at(25) and min(np.ptp(left),np.ptp(right))>.3*self.bw:
                self.tag("lag","两脚发力高峰不同步",a+min(lp,rp),a+max(lp,rp))

    def impact(self, a, b):
        if not self.bw:
            return
        window = self.f[a:min(a+self.at(50)+1,b)]
        if window.size < 3:
            return
        peak = int(np.argmax(window))
        if window[peak] > 3*self.bw and window[peak]-min(window[0],self.bw) > 2*self.bw:
            self.tag("impact","落地硬砸，膝踝缓冲不足",a,min(a+self.at(50),b))

    def landing(self, a, b):
        self.impact(a,b)
        self.bilateral(a,min(a+self.at(250),b),"landingAsymPct")
        if not self.bw:
            self.notes.append("请提供体重或保留末端静站段，暂不能判断落地稳定时间。")
            return
        section = self.f[a:b+1]
        steady = runs(abs(section-self.bw)<=.05*self.bw, .5*self.fs)
        self.metrics.update(landingPeakBW=float(section.max()/self.bw),
                            ttsMs=self.ms(steady[0][0]) if steady else None)
        if not steady:
            self.notes.append("未记录到持续站稳，请延长录制并复测。")

    def jump(self):
        p, m, fs = self.p, self.metrics, self.fs
        start, off, land = p["startMs"],p["takeoffMs"],p["landingMs"]
        push = p.get("pushMs",start)
        if not self.bw or (off-start)/fs < .08 or not .1 <= (land-off)/fs <= 1.5 or np.mean(self.f[off:land]<20)<.75:
            raise ValueError("请核对体重、静站段及离地到落地的腾空区间。")
        flight = (land-off)/fs
        height = G*flight**2/8
        force = self.f[push:off]
        m.update(heightCm=height*100, flightMs=flight*1000, takeoffMs=self.ms(off-start),
                 peakBW=float(force.max()/self.bw), rsiMod=height*fs/(off-start),
                 pushImpulseNs=float(trapezoid(self.f[push:off+1]-self.bw,dx=1/fs)))
        self.bilateral(push,off,"pushAsymPct")
        if self.slot=="SJ":
            m["preDip"] = bool(np.min(force[:max(1,len(force)//3)])<.93*self.bw)
            if m["preDip"]:
                self.notes.append("静蹲跳起跳前有预蹲，请重测，暂不比较借力。")
        else:
            brake = p["brakeMs"]
            self.bilateral(brake,push,"brakeAsymPct",net=True)
            dt = (push-brake)/fs
            m["brakeRfd"] = float((self.f[push]-self.f[brake])*G/self.bw/dt)
            vel = cumulative_trapezoid((self.f[start:push+1]/self.bw-1)*G,dx=1/fs,initial=0)
            depth = -float(trapezoid(vel,dx=1/fs))
            m["stiffnessNm"] = float(self.f[push]/depth) if .02 < depth < .9 else None
            if dt>.21 and m["brakeRfd"]<80 and np.max(self.f[brake:push]) < 2.4*self.bw:
                self.tag("flat","下蹲刹车拖得久，回弹借力慢",brake,push)
        smooth = uniform_filter1d(force,max(1,self.at(14)))
        peaks,_ = find_peaks(smooth, distance=max(1,self.at(55)), prominence=.16*self.bw, height=1.1*self.bw)
        for i,j in zip(peaks,peaks[1:]):
            if min(smooth[i],smooth[j])-np.min(smooth[i:j]) >= .25*self.bw:
                self.tag("double","起跳发力脱节，中途有泄力",push+i,push+j)
                break
        self.landing(land,p["endMs"])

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
