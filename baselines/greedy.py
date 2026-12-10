"""Baseline: heuristik greedy per port, memakai metrik mentah dari env (info).

URLLC tertekan (backlog tinggi / P99 lewat ambang) -> profil URLLC, ditahan hold_steps langkah
supaya tidak bolak-balik tiap detik. Selain itu pilih profil dengan jatah eMBB terbesar yang
masih menyisakan ruang URLLC >= urllc_headroom x throughput URLLC saat ini.
Objek ini menyimpan state (hold): buat baru untuk tiap run.
"""
from topology.qos_setup import load_profiles


class Greedy:
    def __init__(self, agents, cfg):
        self.agents, self.q, self.g = agents, cfg['queues'], cfg['greedy']
        self.p99_ms = cfg['reward']['urllc_p99_ms']
        self.cap = cfg['capacity_bps']
        self.profs = load_profiles()['profiles']
        self.by_embb = sorted(range(len(self.profs)), key=lambda i: (-self.profs[i]['embb'], -self.profs[i]['urllc']))
        self.hold = {a: 0 for a in agents}

    def act(self, obs, info):
        out = {}
        for a in self.agents:
            m = info[a]
            if m['backlog'][self.q['urllc']] > self.g['urllc_backlog_high'] or m['urllc_p99_ms'] > self.p99_ms:
                self.hold[a] = self.g['hold_steps']
            if self.hold[a] > 0:
                self.hold[a] -= 1
                out[a] = self.g['urllc_profile']
                continue
            need = m['thr'][self.q['urllc']] * self.g['urllc_headroom']
            out[a] = next((i for i in self.by_embb if self.profs[i]['urllc'] / 100 * self.cap >= need),
                          self.g['urllc_profile'])
        return out
