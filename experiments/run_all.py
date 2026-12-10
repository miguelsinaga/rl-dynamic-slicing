"""Jalankan metode x seed di emulator. Ryu harus sudah jalan.

    sudo .venv-agent/bin/python -m experiments.run_all --methods static greedy --seeds 1 2 3 4 5
    sudo .venv-agent/bin/python -m experiments.run_all --methods ppo_sym ppo_asym --seeds 1 2 3 4 5 --train-seed 1
Hasil per run: results/raw/<metode>_s<seed>_<timestamp>/ (steps.csv, urllc_*.csv, salinan config).
PPO memakai checkpoints/final/ppo_<varian>_s<train-seed>.pt (actor beku, aksi greedy).
"""
import argparse
import os
import time

from agent.env import SlicingEnv
from agent.run_policy import FrozenPolicy, checkpoint_path
from baselines.greedy import Greedy
from baselines.static_split import StaticSplit
from topology.qos_setup import load_cfg

POLICIES = {
    'static': lambda env, a: StaticSplit(env.agents),
    'greedy': lambda env, a: Greedy(env.agents, env.cfg),
    'ppo_sym': lambda env, a: FrozenPolicy(checkpoint_path('sym', a.train_seed), env),
    'ppo_asym': lambda env, a: FrozenPolicy(checkpoint_path('asym', a.train_seed), env),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--methods', nargs='+', choices=list(POLICIES), default=list(POLICIES))
    ap.add_argument('--seeds', nargs='+', type=int, default=[1, 2, 3, 4, 5])
    ap.add_argument('--run-s', type=float, help='durasi per run (default: run_s di config)')
    ap.add_argument('--train-seed', type=int, default=load_cfg()['seed'], help='seed training checkpoint PPO')
    a = ap.parse_args()
    for m in a.methods:  # gagal cepat sebelum Mininet dinyalakan
        if m.startswith('ppo_') and not os.path.exists(checkpoint_path(m[4:], a.train_seed)):
            ap.error('%s belum ada: latih dulu dengan agent.train --variant %s --seed %d'
                     % (checkpoint_path(m[4:], a.train_seed), m[4:], a.train_seed))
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
                    obs, rew, info = env.step(act, infer_ms=ms)
    finally:
        env.close()  # selalu bersihkan Mininet + QoS


if __name__ == '__main__':
    main()
