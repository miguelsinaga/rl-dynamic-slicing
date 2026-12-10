"""Cek cepat (tanpa Mininet): apakah mengganti profil per langkah memang lebih untung daripada profil tetap?

Model fluida kasar per bottleneck, memakai RateSchedule dan bobot reward dari config:
    kepuasan eMBB = min(1, jatah eMBB / permintaan)
    pelanggaran   = beban URLLC (+ probe) > 90% jatah URLLC
    drop          = kelebihan beban eMBB + URLLC / total beban
Oracle memilih profil terbaik tiap detik (tahu beban saat itu); "konstan" memakai satu profil terus.
Gap besar = ada yang bisa dipelajari agen. Gap kecil = profil tetap sudah cukup.

    python -m analysis.fluid_check
    python -m analysis.fluid_check --embb 5 25 10 --w2 1     # bandingkan dengan beban/bobot lain
"""
import argparse
from collections import Counter

from topology.qos_setup import load_cfg, load_profiles
from traffic.scheduler import RateSchedule


def evaluate(cfg, profiles, seeds, steps):
    cap = cfg['capacity_bps'] / 1e6
    R, tr = cfg['reward'], cfg['traffic']
    probe = tr['probe']['size'] * 8 / tr['probe']['interval_ms'] / 1e3  # Mbps per host
    oracle, const, picks, n = 0.0, [0.0] * len(profiles), Counter(), 0
    for seed in seeds:
        hosts = sorted(cfg['flows'])
        for spec in cfg['agents'].values():
            idx = [hosts.index(h) for h in spec['hosts']]  # indeks host sama dengan env.py
            E = [RateSchedule(seed=seed * 100 + i, **tr['embb']) for i in idx]
            U = [RateSchedule(seed=seed * 100 + i + 50, **tr['urllc_load']) for i in idx]
            for t in range(steps):
                d = sum(e.mbps(t) for e in E)
                u = sum(x.mbps(t) for x in U) + probe * len(idx)
                r = []
                for p in profiles:
                    ce, cu = cap * p['embb'] / 100, cap * p['urllc'] / 100
                    drop = (max(0, d - ce) + max(0, u - cu)) / (d + u)
                    r.append(R['w1'] * min(1, ce / d) - R['w2'] * float(u > 0.9 * cu) - R['w3'] * drop)
                best = max(range(len(r)), key=r.__getitem__)
                oracle += r[best]
                picks[best] += 1
                const = [c + x for c, x in zip(const, r)]
                n += 1
    k = max(range(len(const)), key=const.__getitem__)
    return oracle / n, const[k] / n, k, {p: round(c / n, 2) for p, c in sorted(picks.items())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--embb', nargs=3, type=float, metavar=('MIN', 'MAX', 'SPIKE'), help='override beban eMBB/host')
    ap.add_argument('--w2', type=float, help='override bobot pelanggaran URLLC')
    ap.add_argument('--seeds', nargs='+', type=int, default=[1, 2, 3, 4, 5])
    a = ap.parse_args()
    cfg, profiles = load_cfg(), load_profiles()['profiles']
    if a.embb:
        cfg['traffic']['embb'].update(min_mbps=a.embb[0], max_mbps=a.embb[1], spike_mbps=a.embb[2])
    if a.w2 is not None:
        cfg['reward']['w2'] = a.w2
    oracle, const, k, picks = evaluate(cfg, profiles, a.seeds, int(cfg['run_s']))
    print('reward/langkah  oracle %.3f | konstan terbaik %.3f (profil %d) | gap %.3f' % (oracle, const, k, oracle - const))
    print('pilihan oracle (fraksi langkah per profil):', picks)


if __name__ == '__main__':
    main()
