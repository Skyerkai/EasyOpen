from __future__ import annotations

from dataclasses import dataclass


@dataclass
class AppServices:
    config_manager: object = None
    metadata_service: object = None
    resource_service: object = None
    file_service: object = None
    folder_service: object = None
    clipboard_manager: object = None
    file_index_service: object = None
    file_task_queue: object = None
    auto_organize_rule_service: object = None
    open_with_service: object = None
    navigation_service: object = None
    metrics: object = None
    icon_theme: object = None
    i18n: object = None
    license_service: object = None
    feature_gate_service: object = None
    main_window: object = None

    def bind_ui(self, main_window=None):
        self.main_window = main_window
        return self
