from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from utils.runtime_paths import logs_dir


@dataclass
class LogConfig:
    """日志配置定义。"""

    log_level: str = "INFO"
    log_file_path: str = ""
    log_file_max_size: int = 10 * 1024 * 1024
    log_file_backup_count: int = 5
    log_format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    date_format: str = "%Y-%m-%d %H:%M:%S"
    console_output: bool = True
    file_output: bool = True

    def __post_init__(self) -> None:
        if not self.log_file_path:
            path = logs_dir()
            path.mkdir(parents=True, exist_ok=True)
            self.log_file_path = str(path / "app.log")

    def log_file(self) -> Path:
        return Path(self.log_file_path).expanduser()

    def get_log_level(self) -> int:
        level_map = {
            "DEBUG": 10,
            "INFO": 20,
            "WARNING": 30,
            "ERROR": 40,
            "CRITICAL": 50,
        }
        return level_map.get(self.log_level.upper(), 20)

    def is_valid(self) -> bool:
        valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.log_level.upper() not in valid_levels:
            return False
        if self.log_file_max_size < 1024:
            return False
        if not (1 <= self.log_file_backup_count <= 20):
            return False
        return True
