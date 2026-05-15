from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List


@dataclass
class FileItem:
    path: str
    name: str
    size: int
    modified_time: datetime
    is_folder: bool
    file_type: str
    created_time: datetime = None
    real_name: str = ""
    display_name: str = ""
    object_id: str = ""
    custom_properties: Dict[str, Any] = field(default_factory=dict)
    tags: List[str] = field(default_factory=list)
    primary_tag: str = ""
    tag_color: str = ""
    bundle_enabled: bool = False
    bundle_type: str = ""
    bundle_payload: Dict[str, Any] = field(default_factory=dict)
    is_project_favorite: bool = False
    in_favorite_project_scope: bool = False
    accessed_time: datetime = None
    item_count: int = -1  # 仅对文件夹有意义；-1 表示尚未统计
    shell_type_desc: str = ""  # Windows Shell 类型描述（如 "Word 文档"）

    virtual_kind: str = ""
    group_id: str = ""
    group_label: str = ""
    drive_total: int = 0
    drive_free: int = 0
    drive_used_ratio: float = 0.0
    shell_icon_key: str = ""
    navigation_node_id: str = ""

    def __post_init__(self):
        if not self.display_name:
            self.display_name = self.name
        if not self.real_name:
            self.real_name = self.name
        if not self.primary_tag and self.tags:
            self.primary_tag = self.tags[0]
        self.name = self.display_name

    def get_size_str(self) -> str:
        value = float(self.size)
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if value < 1024.0:
                return f"{value:.2f} {unit}"
            value /= 1024.0
        return f"{value:.2f} PB"

    def get_modified_time_str(self) -> str:
        if isinstance(self.modified_time, datetime):
            return self.modified_time.strftime("%Y-%m-%d %H:%M:%S")
        return str(self.modified_time)

    def get_created_time_str(self) -> str:
        if isinstance(self.created_time, datetime):
            return self.created_time.strftime("%Y-%m-%d %H:%M:%S")
        return ""

    def get_accessed_time_str(self) -> str:
        if isinstance(self.accessed_time, datetime):
            return self.accessed_time.strftime("%Y-%m-%d %H:%M:%S")
        return ""

    def get_item_count_str(self) -> str:
        if not self.is_folder:
            return ""
        if self.item_count is None or self.item_count < 0:
            return ""
        return f"{self.item_count} 项"
