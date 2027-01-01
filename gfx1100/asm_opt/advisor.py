from .core import read, require


class RecordedAdvisor:
    """Replay proposals from an external advisor, never execute generated code."""

    def __init__(self, path):
        self.records = read(path)
        require(isinstance(self.records, list), "expected array of proposals")

    def propose(self, context):
        return self.records
