"""Bound the expensive probes while preserving the mandatory tool set."""
from .visibility import ProbeFirewall


class Rev9ProbeFirewall(ProbeFirewall):
    LIMITS = {'validation_aggregate': 2, 'training_replay': 1, 'training_fix_probe': 3,
              'training_ablate': 1, 'training_substitute': 1}

    def accept(self, name, arguments):
        with self.lock:
            if name in self.LIMITS and sum(row['name'] == name for row in self.calls) >= self.LIMITS[name]:
                raise PermissionError('Per-round probe limit reached: ' + name)
            return super().accept(name, arguments)
