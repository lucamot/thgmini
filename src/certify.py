#!/usr/bin/env python3
"""
certify.py — cross-scene certification of the GW192A radiometric model.

Takes a NEW vendor JPEG (scene B, captured from the phone) and checks whether the
model fitted on scene A (the existing JPEG: slope=2.30215e6, baseGray=5465.85)
reproduces scene B's app-reported anchors WITHOUT refitting. If yes -> the model
is device-invariant and absolute °C is certified across scenes.

Usage: python3 certify.py [path_to_new_jpeg]
       (default: newest I_*NE_O*.jpg in ~/Downloads by mtime)
Also prints the independent scene-B fit for parameter-drift comparison.
"""
import sys, glob, os, re, numpy as np

C_K = 273.15
C1, C2 = 3.7418e-16, 1.4388e-2

# scene A fit (from ta_model.py on the Dec-12 JPEG)
A_SLOPE, A_B = 2.30215e6, 5465.85

def find_plane(d):
    for off in range(0, len(d) - 18432, 2):
        v = np.frombuffer(d[off:off + 18432], '<u2')
        lo, hi = int(v.min()), int(v.max())
        if 4000 < lo < hi < 7000 and (hi - lo) > 100:
            return v.astype(float), lo, hi
    return None, None, None

def parse_anchors(d):
    """Extract Measure_Results anchors + TA env params from the NDMP JSON segment."""
    import json
    i = d.find(b'{"Asset"')
    depth = 0; j = i
    while j < len(d):
        c = d[j:j+1]
        if c == b'{': depth += 1
        elif c == b'}':
            depth -= 1
            if depth == 0: j += 1; break
        j += 1
    js = json.loads(d[i:j])
    rad = js['Radiometric']
    out = {}
    for res in rad['TA'].get('Measure_Results', []):
        for rr in res['Rule_Result']:
            out[rr['Type']] = (rr['Temperature']['d3'] / 10000.0, rr.get('Gray'))
    env = rad['TA']['EnvironmentalParameters']
    out['AtmosphericTemperature'] = env['AtmosphericTemperature']['d3'] / 10000.0
    out['Humidity'] = env.get('Humidity', 60)
    irw = rad['TA'].get('IRWindow', {})
    out['OpticsTransmittance'] = irw.get('OpticsTransmittance', {}).get('d3', 8192) / 10000.0
    out['OpticsTemperature'] = irw.get('OpticsTemperature', {}).get('d3', 163840) / 10000.0
    for r in rad['TA'].get('Rules', []):
        ep = r.get('Rule_ExpertParameters', {})
        if 'Emissivity' in ep: out['Emissivity'] = ep['Emissivity']['d3'] / 10000.0
        if 'ReflectedTemperature' in ep: out['ReflectedTemperature'] = ep['ReflectedTemperature']['d3'] / 10000.0
    out['LevelSpan'] = rad['IA']['ISP'].get('LevelSpanRange', {}).get('Range_d3')
    return out

def L_env(t_atm, t_refl, eps):
    Ta, Tr = t_atm + C_K, t_refl + C_K
    return Ta ** 4 - ((1 - eps) / eps) * (Tr ** 4 - Ta ** 4)

def T4_of(gray, slope, b, c0):
    Lobj = c0 + slope * (gray - b)
    return np.maximum(Lobj, 1e-9) ** 0.25 - C_K

def fit(grays, TsC, c0):
    g = np.array(grays, float)
    y = np.array([(t + C_K) ** 4 - c0 for t in TsC])
    A = np.vstack([g, np.ones_like(g)]).T
    (slope, intercept), *_ = np.linalg.lstsq(A, y, rcond=None)
    return slope, -intercept / slope

def main():
    path = sys.argv[1] if len(sys.argv) > 1 else max(
        glob.glob(os.path.expanduser('~/Downloads/I_*NE_O*.jpg')),
        key=os.path.getmtime)
    print('JPEG:', path, os.path.getmtime(path))
    d = open(path, 'rb').read()
    plane, lo, hi = find_plane(d)
    assert plane is not None, 'no raw plane found'
    an = parse_anchors(d)
    print('plane gray %d..%d mean %.1f' % (lo, hi, plane.mean()))
    print('parsed:', an)

    grays, TsC, labels = [], [], []
    for k in ('MinT', 'MaxT', 'CentT'):
        if k in an and an[k][1] is not None:
            grays.append(float(an[k][1])); TsC.append(an[k][0]); labels.append(k)
    if 'AvgT' in an:
        grays.append(float(plane.mean())); TsC.append(an['AvgT'][0]); labels.append('AvgT(mean gray)')

    eps = an.get('Emissivity', 0.7454)
    t_atm = an.get('AtmosphericTemperature', 22.0528)
    t_refl = an.get('ReflectedTemperature', 20.48)
    c0B = L_env(t_atm, t_refl, eps)
    print('env B: atm %.4f refl %.4f eps %.4f levels span %s' % (t_atm, t_refl, eps, an.get('LevelSpan')))

    # 1) apply scene-A model with scene-B env -> residuals vs app anchors
    c0A = L_env(22.0528, 20.48, 0.7454)
    predA = T4_of(np.array(grays), A_SLOPE, A_B, c0B)
    resA = [p - t for p, t in zip(predA, TsC)]
    print('scene-A model on scene-B anchors: residuals C:',
          [f'{l}:{r:+.3f}' for l, r in zip(labels, resA)])

    # 2) independent scene-B fit
    sB, bB = fit(grays, TsC, c0B)
    print('scene-B fit: slope=%.6g baseGray=%.2f  (A: %.6g / %.2f)' % (sB, bB, A_SLOPE, A_B))

    # 3) whole-plane consistency: scene-A model T over plane vs app range
    Tp = T4_of(plane, A_SLOPE, A_B, c0B)
    print('scene-B plane via A-model: %.2f..%.2f C (app anchors %.2f..%.2f)' %
          (Tp.min(), Tp.max(), min(TsC), max(TsC)))

if __name__ == '__main__':
    main()