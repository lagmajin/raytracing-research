"""Session-local progressive display scheduling. No scene or adapter lookup."""
from statistics import median


class DisplaySchedule:
    def __init__(self, ahead):
        self.preferred = ahead
        self.rechecks = 0
        self.restart()

    def restart(self):
        self.rows = {False: [], True: []}
        self.plan = [self.preferred, not self.preferred, not self.preferred, self.preferred] * 2
        self.slow = self.age = 0

    def next_mode(self):
        return self.plan[0] if self.plan else self.preferred

    def observe(self, ahead, wall, gpu):
        if wall <= 0 or gpu <= 0 or ahead != self.next_mode():
            return
        if self.plan:
            self.plan.pop(0)
            self.rows[ahead].append((wall, gpu))
            if self.plan:
                return
            def score(mode):
                times = [t for t, _ in self.rows[mode]]
                return .75 * median(times) + .25 * max(times)
            if score(not ahead) < .97 * score(ahead):
                self.preferred = not ahead
            self.target = median(g for _, g in self.rows[self.preferred])
            self.latency = median(t for t, _ in self.rows[self.preferred])
            return
        self.age += 1
        changed = gpu > self.target * 1.30 or gpu < self.target * .70 or wall > self.latency * 1.35
        self.slow = self.slow+1 if changed else 0
        if self.slow >= 2 and self.age >= 4:
            self.rechecks += 1
            self.restart()
