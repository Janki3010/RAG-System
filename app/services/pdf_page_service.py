from app.models.pdf_file_pages import PDFFilePages
from app.repository.pdf_page_repository import PDFPageRepository

from uuid import UUID

class PDFPageService:
    def __init__(self):
        self.pdf_page_repository = PDFPageRepository()

    def get_all_pdf_pages(self):
        return self.pdf_page_repository.get_all_pages()

    def get_all_pdf_pages_by_fileid(self, fileId: str):
        return self.pdf_page_repository.get_all(filters={"file_id": fileId})

    def create_multiple_file_pages(self, file_page_data: list[dict]) -> list[PDFFilePages]:
        return self.pdf_page_repository.create_many(file_page_data)

    def update_file_page(self, file_page_id: str, update_data: dict):
        return self.pdf_page_repository.update(file_page_id, update_data)

    def get_all_pdf_page_by_id(self, pdf_id: str):
        return self.pdf_page_repository.get_by_id(pdf_id)