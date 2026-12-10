"""Konstanta & fitur observasi bersama env.py (emulator) dan sim_env.py (simulator). Tanpa dependensi Mininet."""
import numpy as np

BACKLOG_NORM = 1000.0  # = txqueuelen default, batas antrian leaf HTB
COLUMNS = ['t', 'method', 'seed', 'step', 'agent', 'action', 'infer_ms', 'reward',
           'embb_thr_bps', 'embb_demand_bps', 'urllc_p99_ms', 'urllc_n', 'drop_rate',
           'backlog_q0', 'backlog_q1', 'backlog_q2', 'thr_q0_bps', 'thr_q1_bps', 'thr_q2_bps', 'core_util']

# Versi format observasi actor. Naikkan bila arti fitur berubah: checkpoint lama ditolak FrozenPolicy.
#   1: backlog / 1000 (linear)
#   2: backlog skala log, log(1 + paket) / log(1 + 1000): 20 paket -> 0,44 (linear hanya 0,02)
OBS_VERSION = 2


def backlog_feat(backlog):
    return np.log1p(np.asarray(backlog, dtype=float)) / np.log1p(BACKLOG_NORM)
