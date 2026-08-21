from fastapi import APIRouter
from fastapi_restful.cbv import cbv
from starlette.status import HTTP_201_CREATED

from app.services.embedded_service import EmbeddedService

embedded_router = APIRouter(prefix="/text-embedded", tags=["Text Embedded"])

@cbv(embedded_router)
class EmbeddedController:
    def __init__(self):
        self.embedded_service = EmbeddedService()

    @embedded_router.post(
        "/",
        status_code=HTTP_201_CREATED,
        summary="Embedding of Text",
        description=""
    )
    def embedd_text(
            self,
            file_id: str
    ):
        print(f"Starting embedding of Text: {file_id}")
        from app.celery_worker.celery_tasks import pdf_embedded_process
        celery_task = pdf_embedded_process.delay(file_id)

        return {"celery_task_id": celery_task.id, "message": "Embedding of text started"}
        # result = self.embedded_service.process_multi_page_pdf(file_id)
        # if result:
        #     return "PDF Document embedded and stored successfully."
        # else:
        #     return "Failed to embedded and store pdf document"