import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from models.resource_record import ResourceRecord
from utils.runtime_paths import legacy_user_data_dir, metadata_dir

DEFAULT_BUNDLE_TYPES = {
    "generic_bundle": {
        "type_id": "generic_bundle",
        "type_name": "通用包",
        "description": "一个通用的结构化属性包。",
        "builtin": True,
        "layout_columns": 1,
        "fields": [
            {"field_key": "title", "field_name": "标题", "field_type": "text", "required": False, "default_value": "", "options": [], "group": "基础", "visible": True, "field_description": "包的标题。"},
            {"field_key": "summary", "field_name": "摘要", "field_type": "multiline", "required": True, "default_value": "", "options": [], "group": "基础", "visible": True, "field_description": "必填。该内容会显示在右侧属性面板的包摘要区域。"},
        ],
    },
    "case": {
        "type_id": "case",
        "type_name": "算例",
        "description": "系统预置的算例包类型。",
        "builtin": True,
        "layout_columns": 2,
        "fields": [
            {"field_key": "case_name", "field_name": "算例名称", "field_type": "text", "required": False, "default_value": "", "options": [], "group": "基础", "visible": True, "field_description": "算例名称。"},
            {"field_key": "summary", "field_name": "摘要", "field_type": "multiline", "required": True, "default_value": "", "options": [], "group": "基础", "visible": True, "field_description": "必填。该内容会显示在右侧属性面板的包摘要区域。"},
            {"field_key": "condition", "field_name": "工况说明", "field_type": "multiline", "required": False, "default_value": "", "options": [], "group": "工况", "visible": True, "field_description": "工况或参数说明。"},
        ],
    },
}

DEFAULT_PROJECT_CATEGORIES = {
    "⭐⭐⭐": {"name": "⭐⭐⭐", "color": "#fff3bf", "order": 0},
    "⭐⭐": {"name": "⭐⭐", "color": "#dbeafe", "order": 1},
    "⭐": {"name": "⭐", "color": "#e5e7eb", "order": 2},
}


class ResourceMetadataService:
    """工作区级资源元数据服务。"""

    def __init__(self, metadata_file: str = "resource_metadata.json"):
        self.metadata_file = metadata_file
        self._legacy_metadata_dir = self._get_appdata_dir()
        self.workspace_root = ""
        self.metadata_dir = self._legacy_metadata_dir
        self.metadata_path = os.path.join(self.metadata_dir, self.metadata_file)
        self._records_by_id: Dict[str, ResourceRecord] = {}
        self._path_index: Dict[str, str] = {}
        self._bundle_type_registry: Dict[str, Dict[str, Any]] = {}
        self._tag_registry: Dict[str, Dict[str, Any]] = {}
        self._project_category_registry: Dict[str, Dict[str, Any]] = {}
        self._suppress_save = False
        self._dirty = False
        self._load()
        self._ensure_default_bundle_types()
        self._ensure_default_project_categories()

    def _get_appdata_dir(self) -> str:
        target_dir = metadata_dir()
        legacy_path = legacy_user_data_dir() / self.metadata_file
        target_path = target_dir / self.metadata_file
        if legacy_path.exists() and not target_path.exists():
            try:
                shutil.copy2(legacy_path, target_path)
            except Exception:
                pass
        return str(target_dir)

    def _build_workspace_dir(self, workspace_root: str) -> str:
        return self._legacy_metadata_dir

    def set_workspace_root(self, workspace_root: str):
        workspace_root = os.path.abspath(workspace_root) if workspace_root else ""
        self.workspace_root = workspace_root
        self.metadata_dir = self._legacy_metadata_dir
        self.metadata_path = os.path.join(self.metadata_dir, self.metadata_file)
        if os.path.exists(self.metadata_path):
            self._load()
        self._migrate_from_legacy_if_needed()
        self._migrate_workspace_metadata_if_needed(workspace_root)
        self._ensure_default_bundle_types()
        self._ensure_default_project_categories()
        # Pruning checks every recorded path and can block startup on slow,
        # offline, or removable drives. Keep startup read-only and prune only
        # from explicit maintenance flows.

    def _merge_metadata_payload(self, data: dict):
        changed = False
        for oid, rec_data in data.get("records", {}).items():
            try:
                rec = ResourceRecord.from_dict(rec_data)
            except Exception:
                continue
            normalized = self._normalize_path(rec.real_path)
            existing_id = self._path_index.get(normalized)
            if existing_id and existing_id in self._records_by_id:
                continue
            self._records_by_id[oid] = rec
            self._path_index[normalized] = oid
            changed = True
        for key, value in data.get("bundle_type_registry", {}).items():
            if key not in self._bundle_type_registry:
                self._bundle_type_registry[key] = value
                changed = True
        for key, value in data.get("tag_registry", {}).items():
            if key not in self._tag_registry:
                self._tag_registry[key] = value
                changed = True
        for key, value in data.get("project_category_registry", {}).items():
            if key not in self._project_category_registry:
                self._project_category_registry[key] = value
                changed = True
        if changed:
            self._save()

    def _migrate_workspace_metadata_if_needed(self, workspace_root: str):
        if not workspace_root:
            return
        legacy_path = os.path.join(workspace_root, ".open_localmanager", self.metadata_file)
        if not os.path.exists(legacy_path):
            return
        try:
            with open(legacy_path, "r", encoding="utf-8") as f:
                self._merge_metadata_payload(json.load(f))
        except Exception:
            pass

    def _migrate_from_legacy_if_needed(self):
        legacy_path = os.path.join(legacy_user_data_dir(), self.metadata_file)
        if not os.path.exists(legacy_path):
            return
        try:
            with open(legacy_path, "r", encoding="utf-8") as f:
                self._merge_metadata_payload(json.load(f))
        except Exception:
            pass

    def _normalize_path(self, path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def _load(self):
        if not os.path.exists(self.metadata_path):
            return
        try:
            with open(self.metadata_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._records_by_id = {oid: ResourceRecord.from_dict(rec) for oid, rec in data.get("records", {}).items()}
            self._path_index = {self._normalize_path(path): oid for path, oid in data.get("path_index", {}).items()}
            self._bundle_type_registry = dict(data.get("bundle_type_registry", {}))
            self._tag_registry = dict(data.get("tag_registry", {}))
            self._project_category_registry = dict(data.get("project_category_registry", {}))
        except Exception:
            self._records_by_id = {}
            self._path_index = {}
            self._bundle_type_registry = {}
            self._tag_registry = {}
            self._project_category_registry = {}

    def _ensure_default_bundle_types(self):
        changed = False
        for type_id, definition in DEFAULT_BUNDLE_TYPES.items():
            if type_id not in self._bundle_type_registry:
                self._bundle_type_registry[type_id] = dict(definition)
                changed = True
        if changed:
            self._save()

    def _ensure_default_project_categories(self):
        changed = False
        for name, definition in DEFAULT_PROJECT_CATEGORIES.items():
            if name not in self._project_category_registry:
                self._project_category_registry[name] = dict(definition)
                changed = True
        if changed:
            self._save()

    def _save(self):
        if self._suppress_save:
            self._dirty = True
            return
        os.makedirs(self.metadata_dir, exist_ok=True)
        self._path_index = {self._normalize_path(record.real_path): oid for oid, record in self._records_by_id.items() if record.real_path}
        data = {
            "version": "0.3.6",
            "workspace_root": self.workspace_root,
            "records": {oid: rec.to_dict() for oid, rec in self._records_by_id.items()},
            "path_index": {self._records_by_id[oid].real_path: oid for oid in self._records_by_id if self._records_by_id[oid].real_path},
            "bundle_type_registry": self._bundle_type_registry,
            "tag_registry": self._tag_registry,
            "project_category_registry": self._project_category_registry,
        }
        try:
            with open(self.metadata_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def begin_bulk_update(self):
        self._suppress_save = True
        self._dirty = False

    def end_bulk_update(self):
        self._suppress_save = False
        if self._dirty:
            self._dirty = False
            self._save()

    def get_project_categories(self) -> Dict[str, Dict[str, Any]]:
        self._ensure_default_project_categories()
        return dict(sorted(self._project_category_registry.items(), key=lambda item: item[1].get("order", 999)))

    def save_project_category(self, name: str, color: str = ""):
        name = (name or "").strip()
        if not name:
            return
        existing = self._project_category_registry.get(name, {"name": name, "color": "", "order": len(self._project_category_registry)})
        if color:
            existing["color"] = color
        self._project_category_registry[name] = existing
        self._save()

    def set_project_categories(self, categories):
        registry = {}
        for index, item in enumerate(categories or []):
            name = (item.get("name") or "").strip()
            if not name:
                continue
            registry[name] = {"name": name, "color": item.get("color", ""), "order": index}
        if not registry:
            registry = dict(DEFAULT_PROJECT_CATEGORIES)
        self._project_category_registry = registry
        self._save()

    def prune_missing_records(self):
        remove_ids = [oid for oid, rec in self._records_by_id.items() if rec.real_path and not os.path.exists(rec.real_path)]
        for oid in remove_ids:
            self._records_by_id.pop(oid, None)
        self._save()

    def get_bundle_type_registry(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._bundle_type_registry)

    def get_bundle_type_definition(self, type_id: str) -> Optional[Dict[str, Any]]:
        return self._bundle_type_registry.get(type_id)

    def save_bundle_type_definition(self, type_id: str, definition: Dict[str, Any]):
        merged = dict(definition)
        merged["type_id"] = type_id
        merged.setdefault("fields", [])
        merged.setdefault("builtin", False)
        merged.setdefault("layout_columns", 1)
        self._bundle_type_registry[type_id] = merged
        self._save()

    def delete_bundle_type_definition(self, type_id: str):
        definition = self._bundle_type_registry.get(type_id)
        if not definition or definition.get("builtin", False):
            return
        self._bundle_type_registry.pop(type_id, None)
        for record in self._records_by_id.values():
            if record.bundle_type == type_id:
                record.bundle_enabled = False
                record.bundle_type = ""
                record.bundle_payload = {}
        self._save()

    def export_bundle_types(self, target_path: str) -> bool:
        try:
            with open(target_path, 'w', encoding='utf-8') as f:
                json.dump(self._bundle_type_registry, f, indent=2, ensure_ascii=False)
            return True
        except Exception:
            return False

    def import_bundle_types(self, source_path: str) -> bool:
        try:
            with open(source_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                for type_id, definition in data.items():
                    self.save_bundle_type_definition(type_id, definition)
                return True
            return False
        except Exception:
            return False

    def get_tag_registry(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._tag_registry)

    def save_tag_definition(self, tag_name: str, color: str = ""):
        tag_name = tag_name.strip()
        if not tag_name:
            return
        existing = self._tag_registry.get(tag_name, {"name": tag_name, "color": ""})
        if color:
            existing["color"] = color
        self._tag_registry[tag_name] = existing
        self._save()

    def rename_tag_definition(self, old_name: str, new_name: str):
        old_name = old_name.strip()
        new_name = new_name.strip()
        if not old_name or not new_name or old_name == new_name or old_name not in self._tag_registry:
            return
        definition = dict(self._tag_registry.pop(old_name))
        definition['name'] = new_name
        self._tag_registry[new_name] = definition
        for record in self._records_by_id.values():
            record.tags = [new_name if tag == old_name else tag for tag in record.tags]
            if record.primary_tag == old_name:
                record.primary_tag = new_name
        self._save()

    def delete_tag_definition(self, tag_name: str):
        self._tag_registry.pop(tag_name, None)
        for record in self._records_by_id.values():
            if tag_name in record.tags:
                record.tags = [tag for tag in record.tags if tag != tag_name]
                if record.primary_tag == tag_name:
                    record.primary_tag = record.tags[0] if record.tags else ""
        self._save()

    def get_tag_tree(self) -> Dict[str, Any]:
        tree: Dict[str, Any] = {}
        for tag in sorted(self._tag_registry.keys()):
            node = tree
            for part in tag.split('/'):
                node = node.setdefault(part, {})
        return tree

    def rename_tag_subtree(self, old_prefix: str, new_prefix: str):
        old_prefix = old_prefix.strip()
        new_prefix = new_prefix.strip()
        if not old_prefix or not new_prefix or old_prefix == new_prefix:
            return
        affected = [name for name in self._tag_registry.keys() if name == old_prefix or name.startswith(old_prefix + '/')]
        if not affected:
            return
        new_registry = dict(self._tag_registry)
        for old_name in sorted(affected, key=len):
            definition = dict(new_registry.pop(old_name, {'name': old_name, 'color': ''}))
            suffix = old_name[len(old_prefix):]
            renamed = new_prefix + suffix
            definition['name'] = renamed
            new_registry[renamed] = definition
        self._tag_registry = new_registry
        for record in self._records_by_id.values():
            updated_tags = []
            for tag in record.tags:
                if tag == old_prefix or tag.startswith(old_prefix + '/'):
                    updated_tags.append(new_prefix + tag[len(old_prefix):])
                else:
                    updated_tags.append(tag)
            record.tags = updated_tags
            if record.primary_tag == old_prefix or record.primary_tag.startswith(old_prefix + '/'):
                record.primary_tag = new_prefix + record.primary_tag[len(old_prefix):]
        self._save()

    def list_records(self):
        return list(self._records_by_id.values())

    def assign_tag_to_paths(self, tag_name: str, paths):
        tag_name = (tag_name or '').strip()
        if not tag_name:
            return
        self.save_tag_definition(tag_name, self._tag_registry.get(tag_name, {}).get('color', ''))
        for path in paths:
            record = self.get_record(path, create=os.path.exists(path))
            if record is None:
                continue
            if tag_name not in record.tags:
                record.tags.append(tag_name)
            if not record.primary_tag:
                record.primary_tag = tag_name
        self._save()

    def set_primary_tag_for_paths(self, tag_name: str, paths):
        tag_name = (tag_name or '').strip()
        if not tag_name:
            return
        self.save_tag_definition(tag_name, self._tag_registry.get(tag_name, {}).get('color', ''))
        for path in paths:
            record = self.get_record(path, create=os.path.exists(path))
            if record is None:
                continue
            if tag_name not in record.tags:
                record.tags.append(tag_name)
            record.primary_tag = tag_name
        self._save()

    def get_records_under_root(self, root_path: str):
        root_abs = os.path.abspath(root_path)
        result = []
        for record in self._records_by_id.values():
            try:
                real_abs = os.path.abspath(record.real_path)
                if real_abs == root_abs or real_abs.startswith(root_abs + os.sep):
                    result.append(record)
            except Exception:
                pass
        return result

    def ensure_record(self, real_path: str, is_folder: Optional[bool] = None) -> ResourceRecord:
        normalized = self._normalize_path(real_path)
        object_id = self._path_index.get(normalized)
        if object_id and object_id in self._records_by_id:
            record = self._records_by_id[object_id]
            if record.real_path != real_path:
                record.real_path = real_path
                self._save()
            return record
        path_obj = Path(real_path)
        record = ResourceRecord(
            object_id=str(uuid.uuid4()),
            real_path=real_path,
            display_name=path_obj.name or str(path_obj),
            is_folder=path_obj.is_dir() if is_folder is None else bool(is_folder),
        )
        self._records_by_id[record.object_id] = record
        self._save()
        return record

    def get_record(self, real_path: str, create: bool = True) -> Optional[ResourceRecord]:
        normalized = self._normalize_path(real_path)
        object_id = self._path_index.get(normalized)
        if object_id and object_id in self._records_by_id:
            return self._records_by_id[object_id]
        if create and os.path.exists(real_path):
            return self.ensure_record(real_path)
        return None

    def get_display_name(self, real_path: str) -> str:
        record = self.get_record(real_path, create=False)
        if record:
            return record.display_name or (Path(real_path).name or real_path)
        return Path(real_path).name or real_path

    def get_effective_tag_color(self, record: ResourceRecord) -> str:
        tag = record.primary_tag
        while tag:
            if tag in self._tag_registry:
                color = self._tag_registry[tag].get("color", "")
                if color:
                    return color
            if '/' not in tag:
                break
            tag = tag.rsplit('/', 1)[0]
        return record.tag_color

    def update_record(self, real_path: str, display_name=None, custom_properties=None, tags=None, primary_tag=None, tag_color=None, bundle_enabled=None, bundle_type=None, bundle_payload=None):
        record = self.ensure_record(real_path)
        if display_name is not None:
            record.display_name = display_name.strip() or (Path(real_path).name or real_path)
        if custom_properties is not None:
            record.custom_properties = dict(custom_properties)
        if tags is not None:
            record.tags = list(tags)
        if primary_tag is not None:
            record.primary_tag = primary_tag if primary_tag in record.tags else (record.tags[0] if record.tags else "")
        if tag_color is not None:
            record.tag_color = tag_color
        for tag in record.tags:
            if tag not in self._tag_registry:
                self.save_tag_definition(tag, "")
        if bundle_enabled is not None:
            record.bundle_enabled = bool(bundle_enabled)
            if not record.bundle_enabled:
                record.bundle_type = ""
                record.bundle_payload = {}
        if bundle_type is not None:
            record.bundle_type = bundle_type
        if bundle_payload is not None:
            record.bundle_payload = dict(bundle_payload)
        self._save()

    def update_subtree_paths(self, old_root_path: str, new_root_path: str):
        old_root_norm = self._normalize_path(old_root_path)
        old_basename = Path(old_root_path.rstrip(os.sep)).name
        new_basename = Path(new_root_path.rstrip(os.sep)).name
        for record in self._records_by_id.values():
            record_norm = self._normalize_path(record.real_path)
            if record_norm == old_root_norm or record_norm.startswith(old_root_norm + os.sep):
                relative_part = os.path.relpath(record.real_path, old_root_path)
                record.real_path = new_root_path if relative_part == '.' else os.path.join(new_root_path, relative_part)
        # 被重命名的文件/文件夹根记录：若 display_name 仍为旧磁盘名，则与真实名一致
        new_root_norm = self._normalize_path(new_root_path)
        for record in self._records_by_id.values():
            if self._normalize_path(record.real_path) != new_root_norm:
                continue
            dn = (record.display_name or "").strip()
            if not old_basename:
                break
            if dn == old_basename or dn == "":
                record.display_name = new_basename or Path(new_root_path.rstrip(os.sep)).name
            break
        self._save()

    def remove_path(self, real_path: str):
        target_norm = self._normalize_path(real_path)
        remove_ids = [oid for oid, rec in self._records_by_id.items() if self._normalize_path(rec.real_path) == target_norm or self._normalize_path(rec.real_path).startswith(target_norm + os.sep)]
        for oid in remove_ids:
            self._records_by_id.pop(oid, None)
        self._save()

    def backup_metadata(self) -> str:
        if not os.path.exists(self.metadata_path):
            return ""
        backup_path = self.metadata_path + ".bak"
        try:
            shutil.copy2(self.metadata_path, backup_path)
            return backup_path
        except Exception:
            return ""

    def export_metadata(self, target_path: str) -> bool:
        if not os.path.exists(self.metadata_path):
            return False
        shutil.copy2(self.metadata_path, target_path)
        return True

    def import_metadata(self, source_path: str) -> bool:
        if not os.path.exists(source_path):
            return False
        shutil.copy2(source_path, self.metadata_path)
        self._records_by_id = {}
        self._path_index = {}
        self._bundle_type_registry = {}
        self._tag_registry = {}
        self._load()
        self._ensure_default_bundle_types()
        return True

    def get_metadata_path(self) -> str:
        return self.metadata_path
