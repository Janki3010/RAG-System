import uuid
from sqlalchemy import Column, String
from sqlalchemy.dialects.postgresql import UUID

from app.models.base import BaseModel

class UploadFile(BaseModel):
    __tablename__ = 'upload_file'

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    file_path = Column(String, nullable=False)

    def __repr__(self):
        return f"<UploadFile(id={self.id}, file_path='{self.file_path})>"