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

`demo/dashboard.py` menampilkan keputusan agen per detik di browser. Isinya:
- **Pipa bottleneck 20 Mbps (animasi).** Tebal jalur = jatah slice, titik = paket lewat, tumpukan kiri = antrean, titik merah jatuh = drop.
- **Tile ringkasan:** reward, % detik P99 URLLC > 5 ms, dan kepuasan eMBB.
- **Grafik 60 detik terakhir:** pembagian slice, eMBB lewat vs permintaan, dan P99 URLLC.

Dashboard membaca `steps.csv` yang sama dengan output CLI, jadi output terminal `run_all` tetap ada.
Server dashboard hanya mendengarkan di 127.0.0.1 (tanpa login), jadi dibuka lewat SSH tunnel.

| Opsi `demo.dashboard` | Arti |
|---|---|
| `--method <m>` | metode yang ditampilkan: `static`, `greedy`, `ppo_sym_sim`, `ppo_asym_sim`, ... (default `ppo_asym_sim`) |
| *(tanpa `--replay`)* | live: mengikuti run terbaru metode itu, termasuk run yang baru dimulai setelah dashboard jalan |
| `--replay` | putar ulang run terakhir metode itu, 1 langkah per detik, tanpa menjalankan apa pun |
| `--results results/sim` | baca run simulator, bukan emulator (default `results`) |
| `--port <n>` | port dashboard (default 8050) |

#### Langkah demo

**1. Pilih skenario demo.**

| Skenario | Butuh Ryu/Mininet? | Kapan dipakai |
|---|---|---|
| A. Putar ulang run emulator | tidak | presentasi (paling aman): data asli emulator, tanpa risiko run gagal |
| B. Live di simulator | tidak | menunjukkan agen mengambil keputusan saat itu juga, tanpa Mininet |
| C. Live di emulator | ya | demo penuh SDN; ± 3 menit per run, hanya satu Mininet boleh jalan |

**2. Terminal 1, SSH ke server, jalankan dashboard.**

```bash
ssh <host>
cd ~/rl-dynamic-slicing
# A. putar ulang run emulator PPO simetris
.venv-agent/bin/python -m demo.dashboard --method ppo_sym_sim --replay
# B. live di simulator
.venv-agent/bin/python -m demo.dashboard --method ppo_sym_sim --results results/sim
# C. live di emulator
.venv-agent/bin/python -m demo.dashboard --method ppo_sym_sim
```

Tunggu baris `dashboard ppo_sym_sim (...) di http://127.0.0.1:8050`. Untuk skenario A, langsung ke langkah 4.

**3. (B dan C saja) Terminal 2, SSH ke server, jalankan agen.** Output CLI per langkah tetap muncul di terminal ini.

```bash
ssh <host>
cd ~/rl-dynamic-slicing
# B. simulator, 150 langkah x 1 detik
.venv-agent/bin/python -m experiments.run_all --sim --realtime --methods ppo_sym_sim --seeds 1
# C. emulator; Ryu harus sudah jalan (lihat awal bagian 3) dan tidak ada run Mininet lain
sudo .venv-agent/bin/python -m experiments.run_all --methods ppo_sym_sim --seeds 1
```

**4. Terminal laptop, buat SSH tunnel.** Biarkan jendela ini terbuka selama demo; perintahnya memang tidak mencetak apa-apa.

```bash
ssh -N -L 8050:127.0.0.1:8050 <host>
```

**5. Buka browser di laptop:** `http://localhost:8050`.
Untuk proyektor pakai tema terang, `http://localhost:8050/?theme=light`, atau tema gelap, `?theme=dark`.
Tekan F11 untuk layar penuh.

**6. Saat demo:**
- Status di header: `LIVE` (titik merah berdenyut), `REPLAY`, atau `selesai`, beserta detik ke berapa.
- Tunjukkan agg2 saat lonjakan URLLC: titik merah di grafik P99 muncul → satu detik kemudian chip profil berubah
  ke `profil 4` dan jalur URLLC di pipa melebar (muncul label "Agen pindah: ..."). Saat URLLC sepi, agen kembali
  ke `profil 1`.
- Arahkan mouse ke grafik (atau fokus grafik lalu tekan panah kiri/kanan) untuk melihat angka per detik.
- `Jeda animasi` membekukan pipa; `Putar ulang` (mode replay) mengulang dari detik 0.
- `Lihat tabel 15 detik terakhir` menampilkan angka yang sama dalam bentuk tabel.
- Untuk membandingkan dengan baseline, hentikan dashboard (Ctrl+C) lalu jalankan lagi dengan `--method greedy`
  atau `--method static`.

**7. Selesai:** Ctrl+C di terminal dashboard dan di terminal tunnel. Kalau run emulator dihentikan paksa,
jalankan `sudo bash scripts/cleanup.sh`.

#### Masalah umum

| Gejala | Penyebab / solusi |
|---|---|
| `Address already in use` | dashboard lain masih jalan; pakai `--port 8051` dan tunnel `-L 8051:127.0.0.1:8051` |
| Browser: "tidak dapat terhubung" | tunnel belum jalan atau port tunnel beda dengan `--port` dashboard |
| Header: "koneksi ke server dashboard terputus" | dashboard di server berhenti atau SSH tunnel putus; jalankan lagi lalu muat ulang halaman |
| "Menunggu run ... dimulai" | mode live belum menemukan run metode itu; jalankan langkah 3, atau cek `--method` dan `--results` |
| "Belum ada run untuk ..." | mode replay butuh run yang sudah ada; jalankan evaluasi metode itu dulu |
| Checkpoint ditolak (`obs_version`) | checkpoint dilatih dengan versi observasi lama; latih ulang dengan `agent.train --sim` |
| Tampilan belum berubah setelah update kode | jalankan ulang dashboard, lalu Ctrl+F5 di browser |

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
