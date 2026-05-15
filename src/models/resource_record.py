from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List


@dataclass
class ResourceRecord:
    object_id: str
    real_path: str
    display_name: str
    is_folder: bool
    custom_properties: Dict[str, Any] = field(default_factory=dict)
    bundle_enabled: bool = False
    bundle_type: str = ""
    bundle_payload: Dict[str, Any] = field(default_factory=dict)
    tags: List[str] = field(default_factory=list)
    primary_tag: str = ""
    tag_color: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ResourceRecord":
        bundle_enabled = bool(data.get("bundle_enabled", False))
        bundle_type = data.get("bundle_type", "")
        bundle_payload = dict(data.get("bundle_payload", {}))
        if data.get("is_case", False):
            bundle_enabled = True
            bundle_type = bundle_type or "case"
            if not bundle_payload:
                bundle_payload = dict(data.get("case_meta", {}))
        tags = list(data.get("tags", []))
        primary_tag = data.get("primary_tag", "")
        if not primary_tag and tags:
            primary_tag = tags[0]
        return cls(
            object_id=data["object_id"],
            real_path=data["real_path"],
            display_name=data.get("display_name", ""),
            is_folder=bool(data.get("is_folder", False)),
            custom_properties=dict(data.get("custom_properties", {})),
            bundle_enabled=bundle_enabled,
            bundle_type=bundle_type,
            bundle_payload=bundle_payload,
            tags=tags,
            primary_tag=primary_tag,
            tag_color=data.get("tag_color", ""),
        )
