"""Simulator antrian fluida (Opsi B): antarmuka sama dengan agent/env.py, tanpa Mininet/root.

Jadwal trafik identik dengan emulator (RateSchedule, seed per host sama), port bottleneck dimodelkan
sebagai antrian HTB strict per kelas: tiap dt, beban masuk ke antrian kelasnya, dilayani sebesar
jatah x kapasitas, kelebihan di atas 1000 paket dibuang. Delay probe URLLC = isi antrian / laju layanan.
Observasi, reward, dan info sama persis dengan env.py, jadi actor hasil training di sini bisa
langsung dijalankan di emulator (sim-to-real). Satu episode 30 langkah < 0,1 detik.

    from agent.sim_env import SimEnv
    env = SimEnv(); obs, info = env.reset(seed=1); obs, rew, info = env.step({'agg1': 2, 'agg2': 1})
Parameter kalibrasi di config/experiment.yaml bagian sim (dibandingkan dengan analysis/sim_check.py).
"""
import csv
import os
import shutil
import time

import numpy as np

from agent.common import BACKLOG_NORM, COLUMNS, OBS_VERSION, backlog_feat
from topology.qos_setup import ROOT, load_cfg, load_profiles
from traffic.scheduler import RateSchedule


class SimEnv:
    def __init__(self, cfg=None, log=False):
        self.cfg = cfg or load_cfg()
        self.prof = load_profiles()
        self.sc = self.cfg['sim']
        self.agents = sorted(self.cfg['agents'])
        self.Q = self.cfg['queues']
        self.n_actions = len(self.prof['profiles'])
        self.obs_version = OBS_VERSION
        self.obs_dim = 3 * len(self.Q) + self.n_actions
        self.global_dim = len(self.agents) * self.obs_dim + 1
        self.log_enabled, self.log_file = log, None
        self.rng = np.random.default_rng()

    # ---------- siklus episode ----------
    def reset(self, seed, method='sim'):
        self.close()
        c, tr = self.cfg, self.cfg['traffic']
        self.seed, self.method, self.n = seed, method, 0
        self.rng = np.random.default_rng(seed)
        hosts = sorted(c['flows'])  # indeks host & seed jadwal sama dengan env._start_traffic
        self.sched = {h: RateSchedule(seed=seed * 100 + i, **tr['embb']) for i, h in enumerate(hosts)}
        self.uload = {h: RateSchedule(seed=seed * 100 + i + 50, **tr['urllc_load']) for i, h in enumerate(hosts)}
        self.lag = self.rng.uniform(0, self.sc['start_jitter_s'])  # sender mulai sedikit setelah env
        self.t = 0.0
        self.q = {a: {'urllc': 0.0, 'embb': 0.0} for a in self.agents}  # isi antrian (byte)
        self.last = {}
        if self.log_enabled:
            self._open_log()
        static = self.prof['static_split']
        self.shares = {a: static for a in self.agents}
        self._advance(1.0)  # env.reset: trafik jalan 1 detik dulu sebelum snapshot
        stats = self._advance(self.sc['step_period_s'])
        obs, _, info = self._measure(stats)
        return obs, info

    def step(self, actions, infer_ms=0.0):
        for a, act in actions.items():
            self.shares[a] = act if isinstance(act, dict) else self.prof['profiles'][int(act)]
            self.last[a] = act
        stats = self._advance(self.sc['step_period_s'])
        self.n += 1
        return self._measure(stats, infer_ms)

    def close(self):
        if self.log_file:
            self.log_file.close()
            self.log_file = None

    # ---------- model antrian ----------
    def _advance(self, dur):
        """Simulasikan dur detik. Kembalikan statistik per agen selama interval itu."""
        c, tr, sc = self.cfg, self.cfg['traffic'], self.sc
        dt, hdr, cap = sc['dt_s'], sc['hdr_bytes'], c['capacity_bps'] / 8  # byte/s
        n_sub = max(1, int(round(dur / dt)))
        e_sz, u_sz, p_sz = tr['embb']['size'], tr['urllc_load']['size'], tr['probe']['size']
        probe_pps = 1000.0 / tr['probe']['interval_ms']
        out = {}
        for a in self.agents:
            hosts = c['agents'][a]['hosts']
            sh = self.shares[a]
            rate = {k: sh[k] / 100 * cap for k in ('urllc', 'embb', 'be')}
            noise = max(0.0, 1 + self.rng.normal(0, sc['rate_noise']))  # satu faktor per langkah
            st = dict(sent={k: 0.0 for k in ('urllc', 'embb', 'be')}, drop={k: 0.0 for k in ('urllc', 'embb', 'be')},
                      bytes={k: 0.0 for k in ('urllc', 'embb', 'be')}, delays=[], cross=0.0)
            q = self.q[a]
            for k in range(n_sub):
                ts = max(0.0, self.t + k * dt - self.lag)
                e_host = [self.sched[h].mbps(ts) * 1e6 / 8 * noise for h in hosts]    # byte payload/s
                u_host = [self.uload[h].mbps(ts) * 1e6 / 8 * noise for h in hosts]
                e_pk = sum(e_host) * dt / e_sz
                u_pk = sum(u_host) * dt / u_sz + probe_pps * len(hosts) * dt
                arr = {'embb': (e_pk * (e_sz + hdr), e_pk),
                       'urllc': (sum(u_host) * dt / u_sz * (u_sz + hdr) + probe_pps * len(hosts) * dt * (p_sz + hdr), u_pk)}
                for cls in ('urllc', 'embb'):
                    b_in, p_in = arr[cls]
                    pkt = b_in / p_in if p_in else (u_sz + hdr if cls == 'urllc' else e_sz + hdr)
                    q[cls] += b_in
                    served = min(q[cls], rate[cls] * dt)
                    q[cls] -= served
                    over = max(0.0, q[cls] - BACKLOG_NORM * pkt)
                    q[cls] -= over
                    st['bytes'][cls] += served
                    st['sent'][cls] += served / pkt
                    st['drop'][cls] += over / pkt
                # probe tiba di belakang antrian URLLC: tunggu isi antrian dilayani
                st['delays'].append(q['urllc'] / rate['urllc'] * 1000 + sc['base_delay_ms'] if rate['urllc'] else np.inf)
                # BE = TCP BBR: selalu mengisi jatahnya, antrian kecil, praktis tanpa drop
                st['bytes']['be'] += rate['be'] * dt
                st['sent']['be'] += rate['be'] * dt / sc['be_pkt_bytes']
                frac = sum(e for h, e in zip(hosts, e_host) if h in sc['cross_hosts']) / max(1e-9, sum(e_host))
                st['cross'] += frac * (rate['embb'] * dt if q['embb'] > 0 else min(rate['embb'] * dt, arr['embb'][0])) \
                    + 0.5 * min(rate['urllc'] * dt, arr['urllc'][0])
            st['pkt_u'] = (u_sz + hdr)
            st['dur'] = n_sub * dt
            out[a] = st
        self.t += n_sub * dt
        return out

    # ---------- pengukuran (format sama dengan env._measure) ----------
    def _measure(self, stats, infer_ms=0.0):
        c, R, Q = self.cfg, self.cfg['reward'], self.Q
        order = sorted(Q, key=Q.get)  # urutan kelas sesuai indeks queue (be, urllc, embb)
        ts = max(0.0, self.t - self.lag)
        core_util = sum(stats[a]['cross'] for a in self.agents) * 8 / stats[self.agents[0]]['dur'] / c['core_link_bps']
        obs, rew, info = {}, {}, {'core_util': core_util}
        for a in self.agents:
            st, q = stats[a], self.q[a]
            dur = st['dur']
            thr = [st['bytes'][k] * 8 / dur for k in order]
            sent_q = [st['sent'][k] for k in order]
            drops_q = [st['drop'][k] for k in order]
            drop_q = [d / max(1, s + d) for s, d in zip(sent_q, drops_q)]
            drop_rate = sum(drops_q) / max(1, sum(sent_q) + sum(drops_q))
            backlog_cls = {'be': self.sc['be_backlog_pkts'], 'urllc': q['urllc'] / st['pkt_u'],
                           'embb': q['embb'] / (c['traffic']['embb']['size'] + self.sc['hdr_bytes'])}
            backlog = [int(round(backlog_cls[k])) for k in order]
            p99 = float(np.percentile(st['delays'], 99))
            demand = sum(self.sched[h].mbps(ts) for h in c['agents'][a]['hosts']) * 1e6
            embb = thr[Q['embb']]
            rew[a] = (R['w1'] * min(1.0, embb / demand)
                      - R['w2'] * float(p99 > R['urllc_p99_ms'])
                      - R['w3'] * drop_rate)
            onehot = np.zeros(self.n_actions)
            last = self.last.get(a)
            if not isinstance(last, dict) and last is not None:
                onehot[int(last)] = 1
            obs[a] = np.concatenate([backlog_feat(backlog), np.array(thr) / c['capacity_bps'],
                                     drop_q, onehot]).astype(np.float32)
            info[a] = dict(backlog=backlog, thr=thr, drop_rate=drop_rate, urllc_p99_ms=p99,
                           urllc_n=len(st['delays']), embb_thr=embb, embb_demand=demand)
            if self.log_file:
                self.log.writerow(['%.3f' % (self.t0_wall + self.t), self.method, self.seed, self.n, a,
                                   'shares' if isinstance(last, dict) or last is None else last,
                                   '%.3f' % infer_ms, '%.4f' % rew[a], int(embb), int(demand), '%.3f' % p99,
                                   len(st['delays']), '%.4f' % drop_rate, *backlog, *(int(x) for x in thr),
                                   '%.4f' % core_util])
        info['global'] = np.concatenate([obs[a] for a in self.agents] + [[core_util]]).astype(np.float32)
        if self.log_file:
            self.log_file.flush()  # dashboard live membaca steps.csv selagi run berjalan
        return obs, rew, info

    def _open_log(self):
        self.run_dir = os.path.join(ROOT, 'results', 'sim', 'raw', '%s_s%d_%s' % (
            self.method, self.seed, time.strftime('%Y%m%d-%H%M%S')))
        os.makedirs(self.run_dir, exist_ok=True)
        for name in ('experiment.yaml', 'profiles.yaml'):
            shutil.copy(os.path.join(ROOT, 'config', name), self.run_dir)
        self.log_file = open(os.path.join(self.run_dir, 'steps.csv'), 'w', newline='')
        self.log = csv.writer(self.log_file)
        self.log.writerow(COLUMNS)
        self.t0_wall = time.time()
