"""Ringkasan + grafik dari hasil run. Tidak butuh Mininet/root (cukup bisa membaca results/).

    .venv-agent/bin/python -m analysis.plots
    .venv-agent/bin/python -m analysis.plots --methods static greedy      # sebelum PPO dilatih

Masukan : results/raw/<metode>_s<seed>_<ts>/{steps.csv, urllc_*.csv}  (run terbaru per metode+seed)
          results/train/<varian>_s<seed>.csv                            (kurva reward training)
Keluaran: results/tables/runs.csv       metrik per run
          results/tables/summary.csv    rata-rata dan std antar seed per metode (+ summary.md)
          results/figures/urllc_cdf.png, metrics.png, training.png
"""
import argparse
import glob
import os
import re

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from topology.qos_setup import ROOT, load_cfg  # noqa: E402

METHODS = ['static', 'greedy', 'ppo_sym', 'ppo_asym', 'ppo_sym_sim', 'ppo_asym_sim']
# urutan warna tetap per metode (palet kategorikal tervalidasi CVD, slot 1-6); varian training ikut warna metodenya
COLOR = {'static': '#257de0', 'greedy': '#f47230', 'ppo_sym': '#00b894', 'ppo_asym': '#f2a600',
         'ppo_sym_sim': '#ee7fac', 'ppo_asym_sim': '#008a17'}
LABEL = {'static': 'Static', 'greedy': 'Greedy', 'ppo_sym': 'PPO simetris', 'ppo_asym': 'PPO asimetris',
         'ppo_sym_sim': 'PPO sim. (latih di sim)', 'ppo_asym_sim': 'PPO asim. (latih di sim)'}
RUN_RE = re.compile(r'^(?P<method>.+)_s(?P<seed>\d+)_(?P<ts>\d{8}-\d{6})$')
# (kolom, judul, satuan, lebih besar lebih baik)
METRICS = [('embb_sat', 'Kepuasan eMBB (thr/demand)', '', True),
           ('urllc_p99_ms', 'P99 delay URLLC', 'ms', False),
           ('viol_rate', 'Langkah P99 > ambang', '', False),
           ('drop_rate', 'Drop rate', '', False)]


def latest_runs(raw_dir, methods):
    """{(metode, seed): path} hanya run terbaru per pasangan (run ulang menimpa yang lama)."""
    runs = {}
    for d in sorted(glob.glob(os.path.join(raw_dir, '*', 'steps.csv'))):
        m = RUN_RE.match(os.path.basename(os.path.dirname(d)))
        if m and m['method'] in methods:
            runs[(m['method'], int(m['seed']))] = os.path.dirname(d)  # sorted -> ts terbaru menang
    return runs


def run_metrics(run_dir, p99_thr, step_s):
    st = pd.read_csv(os.path.join(run_dir, 'steps.csv'))
    st['urllc_p99_ms'] = st['urllc_p99_ms'].astype(float)  # 'inf' = tak ada probe tiba dalam 1 langkah
    act = st[st['step'] > 0]  # langkah 0 = pengukuran saat reset (masih split statis)
    t0, t1 = st['t'].min() - step_s, st['t'].max()
    delays, lost, sent = [], 0, 0
    for f in glob.glob(os.path.join(run_dir, 'urllc_*.csv')):
        u = pd.read_csv(f)
        u = u[(u['t'] >= t0) & (u['t'] <= t1)]
        delays.append(u['delay_ms'].to_numpy())
        for _, g in u.groupby('src'):  # loss dari celah nomor urut probe per pengirim
            n = int(g['seq'].max() - g['seq'].min() + 1)
            sent, lost = sent + n, lost + n - g['seq'].nunique()
    d = np.concatenate(delays) if delays else np.array([])
    return dict(
        steps=len(act['step'].unique()),
        reward=act['reward'].mean(),
        embb_sat=np.minimum(1.0, act['embb_thr_bps'] / act['embb_demand_bps'].clip(lower=1)).mean(),
        viol_rate=(act['urllc_p99_ms'] > p99_thr).mean(),
        drop_rate=act['drop_rate'].mean(),
        urllc_p50_ms=np.percentile(d, 50) if len(d) else np.nan,
        urllc_p99_ms=np.percentile(d, 99) if len(d) else np.nan,
        urllc_loss=lost / sent if sent else np.nan,
        infer_ms_mean=act['infer_ms'].mean(),
        infer_ms_p99=act['infer_ms'].quantile(0.99),
    ), d


def style(ax):
    ax.spines[['top', 'right']].set_visible(False)
    ax.spines[['left', 'bottom']].set_color('#9c9c9c')
    ax.tick_params(colors='#5c5c5c')
    ax.grid(axis='y', color='#e5e5e5', linewidth=0.8)
    ax.set_axisbelow(True)


def plot_cdf(delays, p99_thr, path):
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for m, d in delays.items():
        if len(d):
            x = np.sort(d)
            ax.plot(x, np.arange(1, len(x) + 1) / len(x), color=COLOR[m], lw=2, label=LABEL[m])
    ax.axvline(p99_thr, color='#5c5c5c', lw=1, ls='--')
    ax.text(p99_thr, 0.02, ' ambang %g ms' % p99_thr, color='#5c5c5c', fontsize=9)
    ax.set_xscale('log')
    ax.set_xlabel('One-way delay probe URLLC (ms, skala log)')
    ax.set_ylabel('CDF')
    ax.set_ylim(0, 1.01)
    ax.set_title('CDF delay URLLC, semua seed digabung', loc='left')
    style(ax)
    ax.grid(axis='x', color='#e5e5e5', linewidth=0.8)
    ax.legend(frameon=False, loc='lower right')
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_metrics(summary, path):
    fig, axes = plt.subplots(1, len(METRICS), figsize=(3.2 * len(METRICS), 3.6))
    for ax, (col, title, unit, higher) in zip(axes, METRICS):
        ms = [m for m in summary.index if not np.isnan(summary.loc[m, (col, 'mean')])]
        mean = [summary.loc[m, (col, 'mean')] for m in ms]
        std = [np.nan_to_num(summary.loc[m, (col, 'std')]) for m in ms]
        x = np.arange(len(ms))
        ax.bar(x, mean, width=0.6, color=[COLOR[m] for m in ms], edgecolor='white', linewidth=2,
               yerr=std, error_kw=dict(ecolor='#5c5c5c', elinewidth=1, capsize=3))
        top = max([v + s for v, s in zip(mean, std)] + [1e-9])
        for xi, v in zip(x, mean):
            ax.text(xi, top * 1.04, '%.3g' % v, ha='center', va='bottom', fontsize=8, color='#333333')
        ax.set_ylim(0, top * 1.2)
        ax.set_xticks(x, [LABEL[m] for m in ms], rotation=30, ha='right', fontsize=8)
        ax.set_title('%s%s\n(%s lebih baik)' % (title, ' (%s)' % unit if unit else '',
                                                'tinggi' if higher else 'rendah'), fontsize=9, loc='left')
        style(ax)
    fig.suptitle('Rata-rata antar seed, garis = std', x=0.01, ha='left', fontsize=9, color='#5c5c5c')
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_training(train_dir, path, window=5):
    curves = {}
    for f in sorted(glob.glob(os.path.join(train_dir, '*_s*.csv'))):
        m = re.match(r'^((?:asym|sym)(?:_sim)?)_s(\d+)\.csv$', os.path.basename(f))
        if m:
            r = pd.read_csv(f).set_index('episode')['return_mean']
            curves.setdefault('ppo_' + m[1], []).append(r.rolling(window, min_periods=1).mean())
    if not curves:
        return False
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for m in ('ppo_sym', 'ppo_asym', 'ppo_sym_sim', 'ppo_asym_sim'):
        if m not in curves:
            continue
        df = pd.concat(curves[m], axis=1)
        mu = df.mean(axis=1)
        ax.plot(mu.index, mu, color=COLOR[m], lw=2, label='%s (%d seed)' % (LABEL[m], df.shape[1]))
        if df.shape[1] > 1:
            ax.fill_between(mu.index, df.min(axis=1), df.max(axis=1), color=COLOR[m], alpha=0.15, lw=0)
    ax.set_xlabel('Episode')
    ax.set_ylabel('Return per episode (rata-rata agen)')
    ax.set_title('Kurva training, rata-rata bergerak %d episode%s' % (
        window, '; pita = min-max antar seed' if any(len(v) > 1 for v in curves.values()) else ''), loc='left')
    style(ax)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--methods', nargs='+', choices=METHODS, default=METHODS)
    ap.add_argument('--results', default=os.path.join(ROOT, 'results'), help='folder results/')
    a = ap.parse_args()
    cfg = load_cfg()
    p99_thr = cfg['reward']['urllc_p99_ms']
    fig_dir, tab_dir = os.path.join(a.results, 'figures'), os.path.join(a.results, 'tables')
    for d in (fig_dir, tab_dir):
        os.makedirs(d, exist_ok=True)

    runs = latest_runs(os.path.join(a.results, 'raw'), a.methods)
    rows, delays = [], {m: [] for m in a.methods}
    for (m, seed), path in sorted(runs.items(), key=lambda kv: (METHODS.index(kv[0][0]), kv[0][1])):
        met, d = run_metrics(path, p99_thr, cfg['step_s'])
        rows.append(dict(method=m, seed=seed, run=os.path.basename(path), **met))
        delays[m].append(d)
    if rows:
        per_run = pd.DataFrame(rows)
        per_run.to_csv(os.path.join(tab_dir, 'runs.csv'), index=False, float_format='%.5g')
        cols = [c for c in per_run.columns if c not in ('method', 'seed', 'run')]
        summary = per_run.groupby('method', sort=False)[cols].agg(['mean', 'std'])
        summary.insert(0, ('n_seed', ''), per_run.groupby('method', sort=False)['seed'].count())
        summary.to_csv(os.path.join(tab_dir, 'summary.csv'), float_format='%.5g')
        md = ['| Metode | n | ' + ' | '.join(cols) + ' |', '|---' * (len(cols) + 2) + '|']
        for m in summary.index:
            md.append('| %s | %d | ' % (LABEL[m], summary.loc[m, ('n_seed', '')]) + ' | '.join(
                '%.4g ± %.2g' % (summary.loc[m, (c, 'mean')], np.nan_to_num(summary.loc[m, (c, 'std')]))
                for c in cols) + ' |')
        with open(os.path.join(tab_dir, 'summary.md'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(md) + '\n')
        print('\n'.join(md))
        plot_cdf({m: np.concatenate(v) for m, v in delays.items() if v}, p99_thr,
                 os.path.join(fig_dir, 'urllc_cdf.png'))
        plot_metrics(summary, os.path.join(fig_dir, 'metrics.png'))
        missing = [m for m in a.methods if m not in summary.index]
        if missing:
            print('belum ada run untuk: %s' % ', '.join(missing))
    else:
        print('tidak ada run di %s untuk %s' % (os.path.join(a.results, 'raw'), a.methods))
    if plot_training(os.path.join(a.results, 'train'), os.path.join(fig_dir, 'training.png')):
        print('kurva training -> %s' % os.path.join(fig_dir, 'training.png'))
    print('tabel -> %s, grafik -> %s' % (tab_dir, fig_dir))


if __name__ == '__main__':
    main()
