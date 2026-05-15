from __future__ import annotations

from dataclasses import dataclass


APP_ID = "openlm.local-resource-manager"
APP_NAME = "Open资料助手"
APP_VERSION = "1.0"
APP_BUILD = "local-dev"
APP_ORGANIZATION = "OpenLM"
APP_COPYRIGHT = "Copyright (c) OpenLM contributors"
APP_WEBSITE = "https://example.com/openlm"


@dataclass(frozen=True)
class AppInfo:
    app_id: str = APP_ID
    name: str = APP_NAME
    version: str = APP_VERSION
    build: str = APP_BUILD
    organization: str = APP_ORGANIZATION
    copyright: str = APP_COPYRIGHT
    website: str = APP_WEBSITE


def current_app_info() -> AppInfo:
    return AppInfo()
