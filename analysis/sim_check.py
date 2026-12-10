"""Kalibrasi simulator: jalankan baseline di SimEnv dengan seed yang sama seperti run emulator, lalu bandingkan.

Jadwal trafik deterministik per seed, jadi perbandingan bisa per metrik rata-rata maupun per detik.
Tanpa Mininet/root.

    python -m analysis.sim_check                              # bandingkan dengan results/raw (run terbaru)
    python -m analysis.sim_check --emu-raw path/ke/raw --methods static greedy
"""
import argparse
import os

import numpy as np
import pandas as pd

from agent.sim_env import SimEnv
from analysis.plots import latest_runs
from baselines.greedy import Greedy
from baselines.static_split import StaticSplit
from topology.qos_setup import ROOT

POL = {'static': lambda env: StaticSplit(env.agents), 'greedy': lambda env: Greedy(env.agents, env.cfg)}


def summarize(df, thr):
    a = df[df['step'] > 0]
    return dict(reward=a['reward'].mean(),
                embb_sat=np.minimum(1, a['embb_thr_bps'] / a['embb_demand_bps'].clip(lower=1)).mean(),
                viol_rate=(a['urllc_p99_ms'].astype(float) > thr).mean(),
                drop_rate=a['drop_rate'].mean(),
                thr_urllc=a['thr_q1_bps'].mean() / 1e6)


def run_sim(method, seed, steps):
    env = SimEnv()
    pol = POL[method](env)
    obs, info = env.reset(seed, method)
    rows = []
    for n in range(steps + 1):
        if n:
            obs, rew, info = env.step(pol.act(obs, info))
        for a in env.agents:
            m = info[a]
            rows.append(dict(step=n, agent=a, reward=rew[a] if n else np.nan, embb_thr_bps=m['embb_thr'],
                             embb_demand_bps=m['embb_demand'], urllc_p99_ms=m['urllc_p99_ms'],
                             drop_rate=m['drop_rate'], thr_q1_bps=m['thr'][1]))
    return pd.DataFrame(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--emu-raw', default=os.path.join(ROOT, 'results', 'raw'))
    ap.add_argument('--methods', nargs='+', default=['static', 'greedy'], choices=list(POL))
    a = ap.parse_args()
    env = SimEnv()
    thr, steps = env.cfg['reward']['urllc_p99_ms'], int(env.cfg['run_s'] / env.cfg['step_s'])
    runs = latest_runs(a.emu_raw, a.methods)
    if not runs:
        ap.error('tidak ada run emulator %s di %s' % (a.methods, a.emu_raw))
    rows = []
    for (method, seed), d in sorted(runs.items()):
        emu = pd.read_csv(os.path.join(d, 'steps.csv'))
        sim = run_sim(method, seed, steps)
        se, ss = summarize(emu, thr), summarize(sim, thr)
        # kecocokan per detik: korelasi pelanggaran URLLC dan throughput URLLC
        m = emu.merge(sim, on=['step', 'agent'], suffixes=('_e', '_s'))
        m = m[m['step'] > 0]
        ve, vs = m['urllc_p99_ms_e'].astype(float) > thr, m['urllc_p99_ms_s'] > thr
        rows.append(dict(method=method, seed=seed, **{'%s_emu' % k: v for k, v in se.items()},
                         **{'%s_sim' % k: v for k, v in ss.items()},
                         viol_agree=(ve == vs).mean(),
                         thr_u_corr=np.corrcoef(m['thr_q1_bps_e'], m['thr_q1_bps_s'])[0, 1]))
    r = pd.DataFrame(rows)
    keys = ['reward', 'embb_sat', 'viol_rate', 'drop_rate', 'thr_urllc']
    out = r.groupby('method')[[k + s for k in keys for s in ('_emu', '_sim')] + ['viol_agree', 'thr_u_corr']].mean()
    pd.set_option('display.width', 200)
    print('rata-rata %d seed (emu = emulator, sim = simulator)' % r['seed'].nunique())
    print(out.T.round(3).to_string())


if __name__ == '__main__':
    main()
