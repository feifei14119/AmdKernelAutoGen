"""Historical four-wave b128 sensitivity experiment. Never calibrated or ranked."""


class SplitExperiment:
    def __init__(self, waves, groups):
        self.enabled = waves == 4 and groups == 1
        self.previous = self.chunk = 0

    def before(self, unit):
        if unit == "matrix":
            if self.chunk:
                left, right = self.previous, self.chunk
                self.previous, self.chunk = right, 0
                if left and max(left, right) <= 8 and left + right >= 8:
                    return 9
        elif unit not in ("lds_read", "scalar", "branch"):
            self.previous = self.chunk = 0
        return 0

    def memory(self, unit, width, conflict):
        if self.enabled and unit == "lds_read" and width == 16 and conflict == 1:
            self.chunk += 1
        else:
            self.previous = self.chunk = 0
