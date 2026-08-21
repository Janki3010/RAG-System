import json
import os.path
import shutil
from typing import LiteralString, Any

from pathlib import Path

from app.services.pdf_page_service import PDFPageService


def get_project_root() -> Path:
    current_file = Path(__file__).resolve()
    return current_file.parent.parent.parent

def get_temporary_local_storage_path() -> Path:
    root_dir = get_project_root()
    return root_dir / "storage_files"

def get_path(file_id: str) -> Path:
    storage_root = get_temporary_local_storage_path()
    storage_path = storage_root / "pdf" / file_id
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path

def save_pdf_file(file_id: str, pdf_file) -> LiteralString | bytes | str:
    storage_path = get_path(file_id)

    # Save pdf file
    pdf_path = storage_path / pdf_file.filename
    with open(pdf_path, 'wb') as f:
        content = pdf_file.file.read()
        f.write(content)

    relative_pdf_path = get_relative_path(pdf_path)
    return relative_pdf_path

def save_json(file_path: str, data: Any) -> Path:
    file_path.parent.mkdir(parents=True, exist_ok=True)

    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    return file_path

def file_exists(file_path: Path) -> bool:
    return file_path.exists() and file_path.is_file()

def read(file_path: str, binary: bool = False):
    mode = "rb" if binary else "r"

    with open(file_path, mode) as f:
        content = f.read()

    if binary:
        return content.decode("utf-8")

    return content

def get_pages_path(pdf_id):
    storage_root = get_temporary_local_storage_path()
    storage_path = storage_root / "pages" / pdf_id
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path

def get_relative_path(path: str) -> LiteralString | bytes | str:
    return os.path.relpath(path, get_temporary_local_storage_path())

def get_full_filepath(path):
    return get_temporary_local_storage_path() / path

def remove_pdf_and_pages(pdf_id):
    storage_path = get_temporary_local_storage_path()
    from app.services.upload_file_service import UploadFileService
    upload_file_service = UploadFileService()
    file_path = upload_file_service.get_file_path_by_file_id(pdf_id)
    full_path = storage_path / file_path
    if full_path and os.path.exists(full_path):
        if os.path.exists(full_path):
            os.remove(full_path)
            print("[WORKER] file deleted | path=%s", full_path)
        else:
            print("[WORKER] file not found | path=%s", full_path)

    # folder_path = full_path.parent
    #
    # if folder_path.exists() and folder_path.is_dir():
    #     try:
    #         shutil.rmtree(folder_path)
    #         print("[WORKER] folder deleted | path=%s" % folder_path)
    #     except OSError:
    #         print("[WORKER] folder not empty, skipping | path=%s" % folder_path)

    pdf_page_service = PDFPageService()
    pages = pdf_page_service.get_all_pdf_pages_by_fileid(pdf_id)

    for page in pages:
        full_path = storage_path / page.page_filepath
        if os.path.exists(full_path):
            os.remove(full_path)
            print("[WORKER] page deleted | path=%s", full_path)
        else:
            print("[WORKER] page not found | path=%s", full_path)