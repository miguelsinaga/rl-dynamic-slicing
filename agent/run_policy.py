"""Actor PPO beku untuk evaluasi: muat checkpoint final, aksi greedy (argmax), tanpa critic.

Dipakai experiments/run_all.py (metode ppo_asym / ppo_sym); waktu inferensi diukur di sana.
    checkpoints/final/ppo_<varian>_s<seed_training>.pt   (hasil agent/train.py)
"""
import os

from agent.ppo import PPO
from topology.qos_setup import ROOT


def checkpoint_path(variant, train_seed):
    return os.path.join(ROOT, 'checkpoints', 'final', 'ppo_%s_s%d.pt' % (variant, train_seed))


class FrozenPolicy:
    def __init__(self, path, env):
        if not os.path.exists(path):
            raise FileNotFoundError('%s belum ada: jalankan agent.train dulu' % path)
        self.ppo = PPO.load(path)
        # checkpoint harus cocok dengan env sekarang (jumlah agen, profil, dimensi observasi)
        want = dict(obs_dim=env.obs_dim, n_actions=env.n_actions, global_dim=env.global_dim)
        if self.ppo.agents != list(env.agents) or self.ppo.dims != want:
            raise ValueError('%s dilatih untuk agen %s %s, env sekarang %s %s'
                             % (path, self.ppo.agents, self.ppo.dims, list(env.agents), want))
        got = self.ppo.hp.get('obs_version', 1)
        if got != env.obs_version:
            raise ValueError('%s dilatih dengan observasi versi %d, env sekarang versi %d (lihat agent/common.py): latih ulang'
                             % (path, got, env.obs_version))
        self.ppo.actors.eval()

    def act(self, obs, info):
        return self.ppo.act(obs, greedy=True)[0]
