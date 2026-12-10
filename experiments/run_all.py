"""Jalankan metode x seed di emulator (Ryu harus sudah jalan) atau di simulator fluida (--sim).

    sudo .venv-agent/bin/python -m experiments.run_all --methods static greedy --seeds 1 2 3 4 5
    sudo .venv-agent/bin/python -m experiments.run_all --methods ppo_sym ppo_asym --seeds 1 2 3 4 5 --train-seed 1
    .venv-agent/bin/python -m experiments.run_all --sim --methods ppo_asym_sim --seeds 1 2 3 4 5
Hasil per run: results/raw/<metode>_s<seed>_<timestamp>/ (steps.csv, urllc_*.csv, salinan config);
dengan --sim: results/sim/raw/... (hanya steps.csv). --realtime menjalankan simulator 1 langkah/detik (demo).
PPO memakai checkpoints/final/ppo_<varian>_s<train-seed>.pt (actor beku, aksi greedy);
ppo_*_sim memakai actor yang dilatih di simulator (agent.train --sim), dijalankan di env mana pun.
"""
import argparse
import os
import time

from agent.run_policy import FrozenPolicy, checkpoint_path
from baselines.greedy import Greedy
from baselines.static_split import StaticSplit
from topology.qos_setup import load_cfg

POLICIES = {
    'static': lambda env, a: StaticSplit(env.agents),
    'greedy': lambda env, a: Greedy(env.agents, env.cfg),
    'ppo_sym': lambda env, a: FrozenPolicy(checkpoint_path('sym', a.train_seed), env),
    'ppo_asym': lambda env, a: FrozenPolicy(checkpoint_path('asym', a.train_seed), env),
    'ppo_sym_sim': lambda env, a: FrozenPolicy(checkpoint_path('sym_sim', a.train_seed), env),
    'ppo_asym_sim': lambda env, a: FrozenPolicy(checkpoint_path('asym_sim', a.train_seed), env),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--methods', nargs='+', choices=list(POLICIES), default=list(POLICIES))
    ap.add_argument('--seeds', nargs='+', type=int, default=[1, 2, 3, 4, 5])
    ap.add_argument('--run-s', type=float, help='durasi per run (default: run_s di config)')
    ap.add_argument('--train-seed', type=int, default=load_cfg()['seed'], help='seed training checkpoint PPO')
    ap.add_argument('--sim', action='store_true', help='jalankan di simulator fluida, bukan emulator')
    ap.add_argument('--realtime', action='store_true', help='(--sim) tunggu step_s per langkah, untuk demo')
    a = ap.parse_args()
    for m in a.methods:  # gagal cepat sebelum Mininet dinyalakan
        if m.startswith('ppo_') and not os.path.exists(checkpoint_path(m[4:], a.train_seed)):
            v = m[4:].replace('_sim', '')
            ap.error('%s belum ada: latih dulu dengan agent.train --variant %s --seed %d%s'
                     % (checkpoint_path(m[4:], a.train_seed), v, a.train_seed, ' --sim' if m.endswith('_sim') else ''))
    if a.sim:
        from agent.sim_env import SimEnv
        env = SimEnv(log=True)
    else:
        from agent.env import SlicingEnv  # butuh Mininet + root
        env = SlicingEnv()
    steps = int((a.run_s or env.cfg['run_s']) / env.cfg['step_s'])
    try:
        for method in a.methods:
            for seed in a.seeds:
                policy = POLICIES[method](env, a)  # baru per run: greedy menyimpan state antar langkah
                obs, info = env.reset(seed, method)
                print('== %s seed %d -> %s' % (method, seed, env.run_dir))
                for _ in range(steps):
                    t = time.perf_counter()
                    act = policy.act(obs, info)
                    ms = (time.perf_counter() - t) * 1000
                    if a.sim and a.realtime:
                        time.sleep(env.cfg['step_s'])
                    obs, rew, info = env.step(act, infer_ms=ms)
    finally:
        env.close()  # selalu bersihkan Mininet + QoS


if __name__ == '__main__':
    main()
