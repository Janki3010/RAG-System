from app.models.pdf_file_pages import PDFFilePages
from app.repository.base_repository import BaseRepository

from uuid import UUID

class PDFPageRepository(BaseRepository):
    def __init__(self):
        super().__init__(PDFFilePages)

    def get_all_pages(self):
        return self.get_all()

    def create_many(self, file_pages_data: list[dict]) -> list[PDFFilePages]:
        file_pages = [PDFFilePages(**data) for data in file_pages_data]
        return self.save_all(file_pages)

    def update(self, file_page_id: UUID, update_data: dict):
        return self.update_by_id(file_page_id, update_data)