import importlib.util
import os
from pathlib import Path
from typing import List, Optional, Type

from PySide6.QtWidgets import QWidget

from .audio_previewer import AudioPreviewer
from .base_previewer import BasePreviewer
from .code_previewer import CodePreviewer
from .image_previewer import ImagePreviewer
from .markdown_previewer import MarkdownPreviewer
from .office_previewer import OfficePreviewer
from .pdf_previewer import PDFPreviewer
from .text_previewer import TextPreviewer
from .video_previewer import VideoPreviewer


_GLOBAL_CONTRIBUTION_REGISTRY = None


def set_preview_contribution_registry(registry) -> None:
    global _GLOBAL_CONTRIBUTION_REGISTRY
    _GLOBAL_CONTRIBUTION_REGISTRY = registry


class PreviewerPluginRegistry:
    """Plugin registry for built-in and external previewers.

    External plugins can be placed in ``src/previewers/plugins`` or in paths
    listed by ``OPENLOCAL_PREVIEWER_PLUGIN_PATH``. A plugin module may expose
    either ``register_previewers(parent)`` returning instances, or a
    ``PREVIEWER_CLASSES`` list containing BasePreviewer subclasses.
    """

    BUILTIN_CLASSES: List[Type[BasePreviewer]] = [
        MarkdownPreviewer,
        CodePreviewer,
        OfficePreviewer,
        TextPreviewer,
        ImagePreviewer,
        VideoPreviewer,
        AudioPreviewer,
        PDFPreviewer,
    ]

    def __init__(self, parent: Optional[QWidget] = None, contribution_registry=None):
        self.parent = parent
        self.contribution_registry = contribution_registry or _GLOBAL_CONTRIBUTION_REGISTRY

    def build_previewers(self) -> List[BasePreviewer]:
        previewers = [previewer_class(self.parent) for previewer_class in self.BUILTIN_CLASSES]
        previewers.extend(self._load_contributed_previewers())
        previewers.extend(self._load_external_previewers())
        return previewers

    def _load_contributed_previewers(self):
        result = []
        registry = self.contribution_registry
        if registry is None:
            return result
        for contribution in registry.list("previewer"):
            previewer_class = contribution.get("class")
            factory = contribution.get("factory")
            try:
                if factory is not None:
                    item = factory(self.parent)
                    if isinstance(item, BasePreviewer):
                        result.append(item)
                    continue
                if isinstance(previewer_class, type) and issubclass(previewer_class, BasePreviewer):
                    result.append(previewer_class(self.parent))
            except Exception:
                continue
        return result

    def _plugin_dirs(self):
        dirs = [Path(__file__).parent / "plugins"]
        env_value = os.environ.get("OPENLOCAL_PREVIEWER_PLUGIN_PATH", "")
        for raw_path in env_value.split(os.pathsep):
            if raw_path.strip():
                dirs.append(Path(raw_path.strip()))
        return dirs

    def _load_external_previewers(self):
        previewers = []
        for plugin_dir in self._plugin_dirs():
            if not plugin_dir.exists():
                continue
            for file_path in sorted(plugin_dir.glob("*.py")):
                if file_path.name.startswith("_"):
                    continue
                previewers.extend(self._load_plugin_file(file_path))
        return previewers

    def _load_plugin_file(self, file_path: Path):
        module_name = f"openlocal_previewer_plugin_{file_path.stem}_{abs(hash(str(file_path)))}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, file_path)
            if spec is None or spec.loader is None:
                return []
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if hasattr(module, "register_previewers"):
                return [item for item in module.register_previewers(self.parent) if isinstance(item, BasePreviewer)]
            classes = getattr(module, "PREVIEWER_CLASSES", [])
            result = []
            for previewer_class in classes:
                if isinstance(previewer_class, type) and issubclass(previewer_class, BasePreviewer):
                    result.append(previewer_class(self.parent))
            return result
        except Exception:
            return []
