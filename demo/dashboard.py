"""Dashboard GUI untuk demo: keputusan slicing tiap agen per detik, dibaca dari steps.csv run terbaru.

Tidak mengganggu CLI: run_all tetap jalan dan mencetak seperti biasa, dashboard hanya membaca file.
Hanya stdlib Python, tanpa internet/CDN. Jalankan di server, buka lewat tunnel SSH dari laptop:

    .venv-agent/bin/python -m demo.dashboard --method ppo_asym_sim             # live: ikuti run yang sedang jalan
    .venv-agent/bin/python -m demo.dashboard --method greedy --replay          # putar ulang run terakhir, 1 detik/langkah
    .venv-agent/bin/python -m demo.dashboard --method ppo_asym_sim --results results/sim   # run simulator
    # di laptop:  ssh -N -L 8050:127.0.0.1:8050 sdn-vps    lalu buka http://localhost:8050
"""
import argparse
import csv
import glob
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import yaml

from topology.qos_setup import ROOT

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = {'step': int, 'agent': str, 'action': str, 'infer_ms': float, 'reward': float,
          'embb_thr_bps': float, 'embb_demand_bps': float, 'urllc_p99_ms': float, 'drop_rate': float,
          'backlog_q0': int, 'backlog_q1': int, 'backlog_q2': int, 'thr_q0_bps': float, 'thr_q1_bps': float, 'thr_q2_bps': float}


class State:
    def __init__(self, a):
        self.a, self.t0 = a, time.time()
        self.raw = os.path.join(a.results if os.path.isabs(a.results) else os.path.join(ROOT, a.results), 'raw')
        self.fixed = self._latest() if a.replay else None  # replay: kunci run terakhir saat start

    def _latest(self):
        runs = sorted(d for d in glob.glob(os.path.join(self.raw, '%s_s*_*' % self.a.method))
                      if os.path.exists(os.path.join(d, 'steps.csv')))
        return runs[-1] if runs else None

    def restart(self):
        self.t0 = time.time()

    def snapshot(self):
        run = self.fixed or self._latest()
        out = dict(method=self.a.method, mode='replay' if self.a.replay else 'live', run=None, rows=[])
        if not run:
            return out
        with open(os.path.join(run, 'profiles.yaml')) as f:
            prof = yaml.safe_load(f)
        with open(os.path.join(run, 'experiment.yaml')) as f:
            cfg = yaml.safe_load(f)
        rows = []
        with open(os.path.join(run, 'steps.csv'), newline='') as f:
            for r in csv.DictReader(f):
                try:
                    rows.append({k: t(r[k]) for k, t in FIELDS.items()})
                except (ValueError, KeyError, TypeError):
                    break  # baris terakhir mungkin sedang ditulis
        total = max([r['step'] for r in rows], default=-1)
        if self.a.replay:
            shown = int((time.time() - self.t0) / cfg['step_s'])
            rows = [r for r in rows if r['step'] <= shown]
            out['done'] = shown >= total
        else:
            age = time.time() - os.path.getmtime(os.path.join(run, 'steps.csv'))
            out['done'] = age > 5 * cfg['step_s']  # tidak ada langkah baru: run selesai/berhenti
        out.update(run=os.path.basename(run), rows=rows, total_steps=int(cfg['run_s'] / cfg['step_s']),
                   profiles=prof['profiles'], static_split=prof['static_split'],
                   p99_ms=cfg['reward']['urllc_p99_ms'], capacity_mbps=cfg['capacity_bps'] / 1e6,
                   agents=sorted(cfg['agents']))
        return out


def handler(state):
    class H(BaseHTTPRequestHandler):
        def _send(self, body, ctype, code=200):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path in ('/', '/index.html'):
                with open(os.path.join(HERE, 'dashboard.html'), 'rb') as f:
                    self._send(f.read(), 'text/html; charset=utf-8')
            elif path == '/api/state':
                self._send(json.dumps(state.snapshot()).encode(), 'application/json')
            else:
                self._send(b'not found', 'text/plain', 404)

        def do_POST(self):
            if urlsplit(self.path).path == '/api/restart':
                state.restart()
                self._send(b'{}', 'application/json')
            else:
                self._send(b'not found', 'text/plain', 404)

        def log_message(self, *_):  # jangan mengotori terminal demo
            pass
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--method', default='ppo_asym_sim', help='metode yang ditampilkan (nama folder run)')
    ap.add_argument('--replay', action='store_true', help='putar ulang run terakhir metode ini, 1 langkah/detik')
    ap.add_argument('--results', default='results', help='results (emulator) atau results/sim (simulator)')
    ap.add_argument('--host', default='127.0.0.1', help='127.0.0.1 = hanya lewat tunnel SSH')
    ap.add_argument('--port', type=int, default=8050)
    a = ap.parse_args()
    state = State(a)
    print('dashboard %s (%s) di http://%s:%d  -  Ctrl+C untuk berhenti'
          % (a.method, 'replay' if a.replay else 'live', a.host, a.port), flush=True)
    ThreadingHTTPServer((a.host, a.port), handler(state)).serve_forever()


if __name__ == '__main__':
    main()
