"""File storage and safe archive extraction abstraction."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from backend.app.core.config import get_settings
from shared.exceptions import PathTraversalError, SecurityBoundaryError, ValidationError
from shared.utilities import safe_resolve_path, validate_project_id


class FileStorageService:
    """Manages project workspace directories, safe uploads, and zip extraction."""

    def __init__(self, storage_root: Path | None = None) -> None:
        settings = get_settings()
        self.root = (storage_root or settings.storage_root).resolve()
        self.max_upload_bytes = settings.max_upload_bytes
        for folder in ("uploads", "projects", "reports", "temporary"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)

    def get_project_dir(self, project_id: str) -> Path:
        """Return safe isolated directory for a project workspace."""
        pid = validate_project_id(project_id)
        project_dir = safe_resolve_path(self.root / "projects", pid)
        project_dir.mkdir(parents=True, exist_ok=True)
        return project_dir

    def get_upload_path(self, project_id: str, filename: str) -> Path:
        """Return a safe upload target path preventing traversal."""
        pid = validate_project_id(project_id)
        clean_name = Path(filename).name
        if not clean_name or clean_name in {".", ".."}:
            raise ValidationError("Invalid upload filename.")
        upload_dir = safe_resolve_path(self.root / "uploads", pid)
        upload_dir.mkdir(parents=True, exist_ok=True)
        return safe_resolve_path(upload_dir, clean_name)

    def save_upload_bytes(self, project_id: str, filename: str, content: bytes) -> Path:
        """Persist uploaded file bytes while enforcing configured upload size limits."""
        if len(content) > self.max_upload_bytes:
            raise SecurityBoundaryError(
                f"Upload exceeds maximum allowed size ({self.max_upload_bytes} bytes)."
            )
        target = self.get_upload_path(project_id, filename)
        target.write_bytes(content)
        return target

    def safe_extract_zip(self, archive_path: Path, project_id: str, *, max_files: int = 5000) -> Path:
        """Safely extract a ZIP archive into the project's isolated directory (anti zip-slip)."""
        if not zipfile.is_zipfile(archive_path):
            raise ValidationError(f"File '{archive_path.name}' is not a valid ZIP archive.")

        target_dir = self.get_project_dir(project_id)
        total_uncompressed = 0

        with zipfile.ZipFile(archive_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > max_files:
                raise SecurityBoundaryError(
                    f"Archive contains {len(infos)} entries, exceeding max limit {max_files}."
                )
            destinations: list[tuple[zipfile.ZipInfo, Path]] = []
            seen_paths: set[Path] = set()
            file_paths: set[Path] = set()
            for info in infos:
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise SecurityBoundaryError(
                        f"Archive entry '{info.filename}' is a symbolic link, which is forbidden."
                    )
                if info.flag_bits & 0x1:
                    raise SecurityBoundaryError("Encrypted ZIP entries are not supported.")
                total_uncompressed += info.file_size
                if total_uncompressed > self.max_upload_bytes * 2:
                    raise SecurityBoundaryError("Uncompressed archive exceeds safety limit.")
                dest = safe_resolve_path(target_dir, info.filename)
                normalized_dest = Path(str(dest).casefold())
                if normalized_dest in seen_paths:
                    raise SecurityBoundaryError(
                        f"Archive contains duplicate destination '{info.filename}'."
                    )
                if any(parent in file_paths for parent in normalized_dest.parents):
                    raise SecurityBoundaryError(
                        f"Archive entry '{info.filename}' conflicts with a file path."
                    )
                if not info.is_dir():
                    if any(existing.is_relative_to(normalized_dest) for existing in seen_paths):
                        raise SecurityBoundaryError(
                            f"Archive entry '{info.filename}' conflicts with a directory path."
                        )
                    file_paths.add(normalized_dest)
                seen_paths.add(normalized_dest)
                destinations.append((info, dest))

            corrupted_entry = zf.testzip()
            if corrupted_entry:
                raise ValidationError(
                    f"Archive entry '{corrupted_entry}' failed its integrity check."
                )

            for info, dest in destinations:
                if info.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst)

        return target_dir

    def copy_local_directory(self, source_dir: Path | str, project_id: str) -> Path:
        """Copy an explicitly provided local folder into isolated project storage."""
        src = Path(source_dir).resolve()
        if not src.exists() or not src.is_dir():
            raise ValidationError(f"Local directory does not exist: {source_dir}")
        target_dir = self.get_project_dir(project_id)
        for item in src.rglob("*"):
            if ".git" in item.parts or "node_modules" in item.parts or "__pycache__" in item.parts:
                continue
            if item.is_symlink():
                raise PathTraversalError(f"Symlinks are not permitted during ingestion: {item}")
            rel = item.relative_to(src)
            dest = safe_resolve_path(target_dir, rel)
            if item.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            elif item.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)
        return target_dir

    def delete_project_files(self, project_id: str) -> None:
        """Remove only the validated project's workspace and upload directory."""
        pid = validate_project_id(project_id)
        for folder in ("projects", "uploads", "reports"):
            target = safe_resolve_path(self.root / folder, pid)
            if target.exists():
                shutil.rmtree(target)
