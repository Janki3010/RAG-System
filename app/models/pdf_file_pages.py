import uuid
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy import Column, String, Integer, ForeignKey, JSON
from app.models.base import BaseModel

class PDFFilePages(BaseModel):
    __tablename__ = 'pdf_file_pages'

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    file_id = Column(UUID(as_uuid=True), ForeignKey('upload_file.id'), nullable=False)
    page_filepath = Column(String, nullable=False)
    page_number = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default='pending')
    page_json = Column(JSON, nullable=True)

    def __repr__(self):
        return f"<PDFFilePages(id={self.id}, page_number={self.page_number}, status='{self.status}')>"