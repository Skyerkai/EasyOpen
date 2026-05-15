import os
import shutil


class FolderService:
    """简化且稳健的文件夹操作服务（V0.3.21：删除默认优先进入系统回收站）。"""

    @staticmethod
    def _shell_destination_dir(src_path: str, dst_path: str) -> str:
        src_name = os.path.basename(os.path.abspath(src_path))
        dst_abs = os.path.abspath(dst_path)
        if os.path.basename(dst_abs) != src_name:
            return ""
        parent = os.path.dirname(dst_abs)
        return parent if parent and os.path.isdir(parent) else ""

    def _try_shell_copy_or_move(self, src_path: str, dst_path: str, action: str) -> bool:
        destination_dir = self._shell_destination_dir(src_path, dst_path)
        if not destination_dir:
            return False
        try:
            from utils.windows_file_ops import WINDOWS_SHELL_OPS_AVAILABLE, shell_copy, shell_move

            if not WINDOWS_SHELL_OPS_AVAILABLE:
                return False
            op = shell_copy if action == "copy" else shell_move
            ok, aborted, err = op([src_path], destination_dir, confirm=False)
            if ok:
                return True
            if aborted:
                raise RuntimeError(err or "operation canceled")
        except RuntimeError:
            raise
        except Exception:
            return False
        return False

    def create_folder(self, folder_path: str) -> bool:
        os.makedirs(folder_path, exist_ok=False)
        return True

    def delete_folder(self, folder_path: str, use_recycle_bin: bool = True, recursive: bool = False) -> bool:
        if not os.path.exists(folder_path):
            raise FileNotFoundError(folder_path)
        try:
            from utils.windows_file_ops import WINDOWS_SHELL_OPS_AVAILABLE, shell_delete

            if WINDOWS_SHELL_OPS_AVAILABLE:
                ok, aborted, err = shell_delete([folder_path], allow_recycle=bool(use_recycle_bin), confirm=False)
                if ok:
                    return True
                if aborted:
                    return False
        except Exception:
            pass
        if use_recycle_bin:
            try:
                import send2trash
                send2trash.send2trash(folder_path)
                return True
            except Exception:
                pass
        if recursive:
            shutil.rmtree(folder_path)
        else:
            os.rmdir(folder_path)
        return True

    def rename_folder(self, old_path: str, new_path: str, overwrite: bool = False) -> bool:
        if not os.path.exists(old_path):
            raise FileNotFoundError(old_path)
        same_target = os.path.normcase(os.path.abspath(old_path)) == os.path.normcase(os.path.abspath(new_path))
        if os.path.exists(new_path) and not overwrite and not same_target:
            raise FileExistsError(new_path)
        try:
            from utils.windows_file_ops import WINDOWS_SHELL_OPS_AVAILABLE, shell_rename

            if WINDOWS_SHELL_OPS_AVAILABLE:
                ok, aborted, err = shell_rename(old_path, new_path, confirm=False)
                if ok:
                    return True
                if aborted:
                    raise RuntimeError(err or "operation canceled")
        except RuntimeError:
            raise
        except Exception:
            pass
        if same_target and os.path.abspath(old_path) != os.path.abspath(new_path) and os.name == "nt":
            temp_path = self._case_only_temp_path(new_path)
            os.rename(old_path, temp_path)
            os.rename(temp_path, new_path)
            return True
        os.rename(old_path, new_path)
        return True

    @staticmethod
    def _case_only_temp_path(path: str) -> str:
        parent = os.path.dirname(os.path.abspath(path))
        base = os.path.basename(path)
        for idx in range(100):
            candidate = os.path.join(parent, f".openlm_case_{os.getpid()}_{idx}_{base}")
            if not os.path.exists(candidate):
                return candidate
        raise FileExistsError(path)

    def move_folder(self, src_path: str, dst_path: str, overwrite: bool = False) -> bool:
        if not os.path.exists(src_path):
            raise FileNotFoundError(src_path)
        if os.path.isdir(dst_path):
            dst_path = os.path.join(dst_path, os.path.basename(src_path))
        if os.path.exists(dst_path) and not overwrite:
            raise FileExistsError(dst_path)
        if self._try_shell_copy_or_move(src_path, dst_path, "move"):
            return True
        shutil.move(src_path, dst_path)
        return True

    def copy_folder(self, src_path: str, dst_path: str, overwrite: bool = False) -> bool:
        if not os.path.exists(src_path):
            raise FileNotFoundError(src_path)
        if os.path.isdir(dst_path):
            dst_path = os.path.join(dst_path, os.path.basename(src_path))
        if os.path.exists(dst_path) and not overwrite:
            raise FileExistsError(dst_path)
        if self._try_shell_copy_or_move(src_path, dst_path, "copy"):
            return True
        shutil.copytree(src_path, dst_path, dirs_exist_ok=overwrite)
        return True
