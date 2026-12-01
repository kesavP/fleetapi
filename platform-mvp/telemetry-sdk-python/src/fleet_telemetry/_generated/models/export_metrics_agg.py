from enum import StrEnum


class ExportMetricsAgg(StrEnum):
    AVG = "avg"
    LAST = "last"
    MAX = "max"
    MIN = "min"

    def __str__(self) -> str:
        return str(self.value)
