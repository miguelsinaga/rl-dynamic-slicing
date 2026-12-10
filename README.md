# RL-Based Dynamic Slicing (SDN)

Asymmetric actor-critic untuk slicing dinamis (URLLC / eMBB / BE) di Mininet + Open vSwitch + Ryu.

## 1. Siapkan mesin Linux

Pilih salah satu: **1A Huawei Cloud ECS** (utama) atau **1B VM VirtualBox lokal**.
Jangan pakai WSL2 (kernelnya tanpa modul OVS, QoS `linux-htb` tidak bekerja).

### 1A. Huawei Cloud ECS

Ikuti panduan langkah demi langkah di [docs/setup-ecs.md](docs/setup-ecs.md)
(SSH key, free trial, security group, VS Code Remote-SSH, setup, smoke test, troubleshooting).

### 1B. VM VirtualBox lokal

Butuh VirtualBox 7. Skrip membuat VM Ubuntu 22.04 Server (4 vCPU, 6 GB RAM, disk dinamis 25 GB),
mengunduh ISO + cek SHA256, dan meneruskan SSH ke `127.0.0.1:2222`.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\create_vm.ps1
```

Di installer Ubuntu: pilih bahasa/keyboard, buat user, **centang "Install OpenSSH server"**, reboot.
Lalu dari VS Code: Remote-SSH, tambahkan ke `~/.ssh/config`:

```
Host sdn-vm
    HostName 127.0.0.1
    Port 2222
    User <user-vm>
```

## 2. Setup di dalam VM / ECS

```bash
git clone https://github.com/miguelsinaga/rl-dynamic-slicing.git && cd rl-dynamic-slicing
bash scripts/setup_vm.sh      # apt, sysctl (bbr, backlog), .venv-ryu (3.9), .venv-agent (3.10 + torch CPU)
```

## 3. Menjalankan

Semua perintah dari root repo. Terminal 1 (controller, tanpa sudo):

```bash
.venv-ryu/bin/ryu-manager --wsapi-host 127.0.0.1 controller/slicing_app.py
```

Terminal 2, jalankan berurutan. Jalankan run yang lama di dalam `tmux` supaya tidak mati saat SSH putus.
Hanya satu Mininet boleh jalan dalam satu waktu.

```bash
# 1. Smoke test: semua poin harus PASS sebelum lanjut
sudo .venv-agent/bin/python -m experiments.smoke_test

# 2. Baseline (± 2,5 menit per run, 10 run)
sudo .venv-agent/bin/python -m experiments.run_all --methods static greedy --seeds 1 2 3 4 5

# 3. Training (± 50 menit per varian; 80 episode x 30 langkah, lihat config/ppo.yaml)
sudo .venv-agent/bin/python -m agent.train --variant asym --seed 1
sudo .venv-agent/bin/python -m agent.train --variant sym  --seed 1

# 4. Evaluasi actor beku hasil training (memakai checkpoints/final/ppo_<varian>_s1.pt)
sudo .venv-agent/bin/python -m experiments.run_all --methods ppo_sym ppo_asym --seeds 1 2 3 4 5 --train-seed 1

# 5. Tabel + grafik (tanpa sudo)
sudo chown -R $USER results checkpoints
.venv-agent/bin/python -m analysis.plots
.venv-agent/bin/python -m analysis.fluid_check   # model fluida: untung ganti profil vs profil tetap
```

### Simulator (sim-to-real)

`agent/sim_env.py` adalah model fluida antrian HTB per bottleneck dengan observasi, reward, dan format log
yang sama dengan `agent/env.py`, tanpa Mininet (± 0,3 s per episode). Actor dilatih di simulator lalu
dievaluasi di emulator. Checkpoint menyimpan `obs_version`; checkpoint dengan versi observasi lain ditolak.

```bash
# training di simulator (4000 episode, lihat config/ppo.yaml bagian sim) -> checkpoints/final/ppo_<varian>_sim_s1.pt
.venv-agent/bin/python -m agent.train --variant sym  --sim
.venv-agent/bin/python -m agent.train --variant asym --sim

# evaluasi actor hasil simulator di emulator asli (Ryu harus jalan)
sudo .venv-agent/bin/python -m experiments.run_all --methods static greedy ppo_sym_sim ppo_asym_sim

# evaluasi cepat di simulator saja -> results/sim/
.venv-agent/bin/python -m experiments.run_all --sim --methods static greedy ppo_sym_sim ppo_asym_sim
.venv-agent/bin/python -m analysis.plots --results results/sim
.venv-agent/bin/python -m analysis.sim_check     # bandingkan simulator vs run emulator terbaru (seed sama)
```

### Dashboard demo (GUI)

Dashboard membaca `steps.csv` yang sama dengan output CLI, jadi output terminal `run_all` tetap ada.
Server hanya mendengarkan di 127.0.0.1; buka lewat SSH tunnel.

```bash
# di server: ikuti run terbaru metode itu secara live, atau putar ulang run terakhir (1 langkah/detik)
.venv-agent/bin/python -m demo.dashboard --method ppo_sym_sim
.venv-agent/bin/python -m demo.dashboard --method ppo_sym_sim --replay
.venv-agent/bin/python -m demo.dashboard --method ppo_sym_sim --results results/sim   # run simulator

# di laptop
ssh -N -L 8050:127.0.0.1:8050 <host>
# buka http://localhost:8050  (tema terang untuk proyektor: http://localhost:8050/?theme=light)
```

Demo cepat tanpa emulator: jalankan dashboard dengan `--results results/sim`, lalu di terminal lain
`run_all --sim --realtime --methods ppo_sym_sim --seeds 1` (satu langkah per detik).

Lain-lain:

```bash
sudo .venv-agent/bin/python -m topology.topo     # topologi + Mininet CLI untuk eksplorasi manual
sudo bash scripts/cleanup.sh                     # bila ada run yang terhenti paksa
```

Hasil:

| Lokasi | Isi | Masuk git? |
|---|---|---|
| `results/raw/<metode>_s<seed>_<ts>/` | `steps.csv` (metrik per detik per agen), `urllc_<server>.csv` (delay tiap probe), salinan config, log trafik | tidak |
| `results/train/<varian>_s<seed>.csv` | return per episode + loss PPO | ya |
| `checkpoints/final/ppo_<varian>_s<seed>.pt` | actor final (kecil) | ya |
| `results/tables/` | `runs.csv` per run, `summary.csv` / `summary.md` rata-rata ± std antar seed | ya |
| `results/figures/` | `urllc_cdf.png`, `metrics.png`, `training.png` | ya |

`analysis.plots` hanya memakai run **terbaru** per metode+seed, jadi run ulang otomatis menggantikan yang lama.
Run training (`train_asym_*`, `train_sym_*`) tidak ikut tabel perbandingan.

Ganti profil manual (contoh agg1, dpid 3):

```bash
curl -X POST localhost:8080/slice/3/profile -d '{"profile": 4}'
curl -X POST localhost:8080/slice/3/profile -d '{"shares": {"urllc": 30, "embb": 50, "be": 20}, "mode": "borrowing"}'
curl localhost:8080/slice
sudo tc -s class show dev agg1-eth1
```

## 4. Alur data

```
experiments/run_all.py ── policy.act(obs, info) ──> agent/env.py ── REST ──> controller/slicing_app.py
        ^                                              |                         |  OpenFlow 1.3: set_queue
        |                                              |                         |  OVSDB: rate queue
        └── obs, reward, info <── tc -s class (monitor/tc_reader.py) + delay probe (traffic/urllc_probe.py)
```

- Bottleneck: `agg1-eth1` dan `agg2-eth1`, 20 Mbps, HTB queue 0 (BE) / 1 (URLLC, UDP 5001) / 2 (eMBB, UDP 5002).
- Trafik: probe URLLC 100 B tiap 10 ms + beban URLLC + eMBB (sinusoidal + lonjakan Poisson) dari h1–h4,
  TCP iperf3 sebagai BE. Semua nilai di `config/`.

## 5. Status modul

| Modul | Status |
|---|---|
| `topology/`, `controller/`, `traffic/`, `monitor/` | siap, diuji di VPS (Ubuntu 22.04) |
| `agent/env.py`, `baselines/`, `experiments/` | siap, diuji di VPS (Ubuntu 22.04) |
| `agent/ppo.py` | siap, lulus self-test env mainan (`python -m agent.ppo`) |
| `agent/train.py` | siap, diuji di VPS (80 episode per varian) |
| `agent/run_policy.py` | siap, diuji muat checkpoint + aksi greedy (tanpa emulator) |
| `analysis/plots.py` | siap, diuji dengan hasil asli |
| `analysis/fluid_check.py` | siap, tanpa Mininet |
| `agent/sim_env.py` | siap, dikalibrasi terhadap run emulator (`analysis/sim_check.py`) |
| `demo/dashboard.py` | siap, diuji mode live dan putar ulang |
