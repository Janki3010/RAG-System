from app.models.upload_file import UploadFile
from app.repository.base_repository import BaseRepository

class UploadFileRepository(BaseRepository):
    def __init__(self):
        super().__init__(UploadFile)

    def create_file_upload_entry(self):
        new_entry = UploadFile(file_path="")
        return self.save(new_entry)

    def update_file_path(self, upload_id: str, file_path: str):
        self.update_by_id(upload_id, {"file_path": file_path})