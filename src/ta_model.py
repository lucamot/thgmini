#!/usr/bin/env python3
"""
ta_model.py v2 — fit radiometric model (slope, baseGray) to JPEG anchors.
Radiance balance:  L_obj = L_env + slope*(gray - baseGray)
  T^4 variant:  L(T)=T^4 ; L_env = T_atm^4 - ((1-e)/e)*(T_refl^4 - T_atm^4)
  Planck variant: L(T)=c1/(lam^5 (exp(c2/(lam T))-1)) ; L_env same form with Planck
T_obj = L^-1(L_obj).  Fit (slope, baseGray) least squares; Planck also scans lambda.
"""
import numpy as np, glob, re, os

C_K = 273.15
T_ATM = 22.0528 + C_K
T_REFL = 20.48 + C_K
EPS = 0.7454
ANCHORS = [(5213, 16.7936), (5455, 22.3641), (5609, 25.7228)]

def L_t4(T): return T ** 4
def L_env_t4(): return T_ATM**4 - ((1-EPS)/EPS)*(T_REFL**4 - T_ATM**4)

C1, C2 = 3.7418e-16, 1.4388e-2
def L_planck(T, lam): return C1 / (lam*1e-6)**5 / (np.exp(C2/(lam*1e-6*T)) - 1.0)
def L_env_planck(lam):
    return L_planck(T_ATM, lam) - ((1-EPS)/EPS)*(L_planck(T_REFL, lam) - L_planck(T_ATM, lam))

def inv_planck(L, lam, lo=150.0, hi=700.0):
    lo = np.full_like(L, lo); hi = np.full_like(L, hi)
    for _ in range(80):
        mid = 0.5*(lo+hi)
        bl = L_planck(mid, lam) < L
        lo = np.where(bl, mid, lo); hi = np.where(bl, hi, mid)
    return 0.5*(lo+hi)

def model_T(grays, slope, b, kind, lam=10.0):
    Lobj = (L_env_t4() if kind == 't4' else L_env_planck(lam)) + slope*(np.asarray(grays, float)-b)
    if kind == 't4':
        return np.maximum(Lobj, 1e-9)**0.25
    return inv_planck(Lobj, lam)

def fit(grays, Ts, kind, lam=10.0):
    g = np.array(grays, float)
    # linear in (slope, -slope*b) for t4; for planck do gauss-newton
    if kind == 't4':
        C0 = L_env_t4()
        y = np.array([t**4 - C0 for t in Ts])
        A = np.vstack([g, np.ones_like(g)]).T
        (slope, intercept), *_ = np.linalg.lstsq(A, y, rcond=None)
        return slope, -intercept/slope
    b, slope = 5450.0, 2.3e6
    for _ in range(80):
        pred = model_T(g, slope, b, kind, lam) - C_K
        r = np.array(Ts) - pred
        J = np.zeros((len(g), 2))
        for j, (db, ds) in enumerate([(1.0, 0.0), (0.0, 1e3)]):
            p2 = model_T(g, slope+ds, b+db, kind, lam) - C_K
            J[:, j] = (p2-pred)/(ds if j else db)
        dx, *_ = np.linalg.lstsq(J, r, rcond=None)
        b += dx[0]; slope += dx[1]
        if np.max(np.abs(r)) < 1e-10: break
    return slope, b

def main():
    jpg = glob.glob(os.path.expanduser('~/Downloads/I_2026*NE_O*.jpg'))[0]
    d = open(jpg, 'rb').read()
    plane = None
    for off in range(0, len(d)-18432, 2):
        v = np.frombuffer(d[off:off+18432], '<u2')
        if v.min() == 5213 and v.max() == 5609:
            plane = v.astype(float); break
    assert plane is not None
    gavg = plane.mean()
    grays = [g for g, _ in ANCHORS] + [gavg]
    TsC = [t for _, t in ANCHORS] + [22.0523]
    Ts = [t+C_K for t in TsC]
    print(f'mean gray {gavg:.2f}')

    best = None
    for kind in ('t4', 'planck'):
        for lam in ([10.0] if kind == 't4' else [8.0, 9.0, 9.5, 10.0, 10.5, 11.0, 12.0, 14.0]):
            s, b = fit(grays, Ts, kind, lam)
            pred = model_T(grays, s, b, kind, lam) - C_K
            res = [p-t for p, t in zip(pred, TsC)]
            rms = float(np.sqrt(np.mean(np.square(res))))
            print(f'{kind} lam={lam}: slope={s:.4g} b={b:.2f} rms={rms:.4f}C res={[f"{r:+.3f}" for r in res]}')
            if best is None or rms < best[0]: best = (rms, kind, lam, s, b)
    rms, kind, lam, s, b = best
    print(f'BEST: {kind} lam={lam} slope={s:.6g} baseGray={b:.2f} rms={rms:.4f}')

    live = np.load('/tmp/live.gray.npy')
    T = model_T(live.reshape(live.shape[0], -1), s, b, kind, lam).reshape(live.shape) - C_K
    print(f'live T: {T.min():.2f}..{T.max():.2f} C mean {T.mean():.2f}; f0 mean {T[0].mean():.2f} p1 {np.percentile(T[0],1):.2f} p99 {np.percentile(T[0],99):.2f}')
    np.save('/tmp/live.Tphys.npy', T.astype(np.float32))
    print('saved /tmp/live.Tphys.npy')

if __name__ == '__main__':
    main()