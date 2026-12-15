"""Deterministic force samples, never precomputed diagnostic labels."""
import numpy as np
from .metrics import G, Trial

BW = 80 * G


def split(slot, force, start=None, off=None, **extra):
    right = force / 2
    if start is not None:
        # Change distribution only during braking and push-off; conserve measured total.
        right[start:811] = .5 + (force[start:811]-1)/1.815
        right[811:off] = force[811:off]/1.815
        right[811] += .5*(force[810]/1.815-right[810])
    return dict(slot=slot, fs=1000, massKg=80, Fz_left=np.round(BW*(force-right),4).tolist(),
                Fz_right=np.round(BW*right,4).tolist(), **extra)


def jump(slot, flight, uneven=False):
    off = 1050
    land = off+flight
    f = np.ones(land+1050)
    sj = slot=="SJ"
    if not sj:
        f[400:650] -= .68*np.sin(np.pi*np.arange(250)/250)
        f[650:810] += (650-f[:650].sum())/160*(1-np.cos(np.pi*np.arange(160)/160))
    x = np.arange(240)/240
    ramp = np.clip((1-x)/.095,0,1)
    base = (1+(f[809]-1)*(1-x)**3)*ramp
    shape = (np.sin(np.pi*x)**1.35 if not uneven else
             np.exp(-((x-.22)/.115)**2)+1.2*np.exp(-((x-.73)/.135)**2))*ramp
    scale = (flight/2+off-f[:810].sum()-base.sum())/shape.sum()
    f[810:off] = base+scale*shape
    f[off:land] = 0
    t = np.arange(1050)
    f[land:] += 1.85*np.exp(-((t-82)/65)**2) + .55*np.exp(-t/220)
    markers = dict(startMs=810 if sj else 400,takeoffMs=off,landingMs=land,endMs=len(f)-1)
    if not sj:
        markers.update(brakeMs=650,pushMs=810)
    return split(slot,f,650 if uneven else None,off,markers=markers)


def drop():
    t = np.arange(295)
    f = np.zeros(1800)
    f[200:495] = .16+2.9*np.sin(np.pi*t/295)**1.4+4.8*np.exp(-((t-21)/6)**2)
    f[845:] = 1+1.65*np.exp(-((np.arange(955)-74)/60)**2)
    return split("DJ", f, dropCm=30)


def landing():
    f = np.zeros(2600)
    t = np.arange(2300)
    f[300:] = 1+3.5*np.exp(-((t-28)/12)**2)+.38*np.exp(-t/800)*np.cos(t/52)
    return split("LANDING", f, dropCm=30)


def demo(index):
    if index=="1":
        raw = [jump("DL-CMJ",600),jump("SL-CMJ-L",384),jump("SJ",541)]
    elif index=="2":
        raw = [drop()]
    elif index=="3":
        raw = [jump("DL-CMJ",610,True),landing()]
    else:
        raise ValueError("请选择案例 1、2 或 3。")
    athlete, session = "演示队员 "+index, "模拟场次 "+index
    return dict(athleteId=athlete,sessionId=session,records=[
        dict(Trial(r).public(),massKg=80,athleteId=athlete,sessionId=session) for r in raw])
