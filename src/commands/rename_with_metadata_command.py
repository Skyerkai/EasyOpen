import os
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))
from commands.base_command import BaseCommand
from services.file_service import FileService
from services.folder_service import FolderService


class RenameWithMetadataCommand(BaseCommand):
    """重命名磁盘路径并同步元数据路径索引，供撤销栈使用。"""

    def __init__(self, old_path: str, new_path: str, metadata_service, file_service=None, folder_service=None):
        super().__init__()
        self.old_path = os.path.abspath(old_path)
        self.new_path = os.path.abspath(new_path)
        self.metadata_service = metadata_service
        self.file_service = file_service or FileService()
        self.folder_service = folder_service or FolderService()
        self.is_folder = os.path.isdir(old_path)

    def execute(self) -> bool:
        try:
            if self.is_folder:
                self.folder_service.rename_folder(self.old_path, self.new_path, overwrite=False)
            else:
                self.file_service.rename_file(self.old_path, self.new_path, overwrite=False)
            self.metadata_service.update_subtree_paths(self.old_path, self.new_path)
            self._set_executed(True)
            return True
        except Exception:
            return False

    def undo(self) -> bool:
        if not self.is_executed():
            return False
        try:
            if not os.path.exists(self.new_path):
                return False
            if self.is_folder:
                self.folder_service.rename_folder(self.new_path, self.old_path, overwrite=True)
            else:
                self.file_service.rename_file(self.new_path, self.old_path, overwrite=True)
            self.metadata_service.update_subtree_paths(self.new_path, self.old_path)
            self._set_executed(False)
            return True
        except Exception:
            return False

    def redo(self) -> bool:
        return self.execute()

    def get_description(self) -> str:
        return f"重命名: {os.path.basename(self.old_path)} → {os.path.basename(self.new_path)}"
