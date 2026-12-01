from enum import StrEnum


class ExportLogsFormat(StrEnum):
    ARROW = "arrow"
    NDJSON = "ndjson"
    PARQUET = "parquet"

    def __str__(self) -> str:
        return str(self.value)
