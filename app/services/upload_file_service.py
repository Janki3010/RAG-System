from fastapi import UploadFile
from app.repository.upload_file_repository import UploadFileRepository
from app.utils.save_file import save_pdf_file

class UploadFileService:
    def __init__(self):
        self.upload_file_repository = UploadFileRepository()

    def upload_pdf_file(self, file: UploadFile):
        upload_entry = self.upload_file_repository.create_file_upload_entry()
        file_path = save_pdf_file(str(upload_entry.id), file)
        self.upload_file_repository.update_file_path(upload_entry.id, file_path)
        return upload_entry.id

    def get_file_path_by_file_id(self, file_id):
        data = self.upload_file_repository.get_by_id(file_id)
        if data:
            return data.file_path
        return ''