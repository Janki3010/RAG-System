from fastapi import APIRouter, File, UploadFile
from fastapi_restful.cbv import cbv
from starlette.responses import JSONResponse
from starlette.status import HTTP_201_CREATED
from app.schemas.file import FileValidator
from app.services.upload_file_service import UploadFileService

upload_router = APIRouter(prefix="/upload-file", tags=["Upload"])

@cbv(upload_router)
class UploadFileController:
    def __init__(self):
        self.upload_service = UploadFileService()

    @upload_router.post(
        "/upload_pdf",
        status_code=HTTP_201_CREATED,
        summary="Upload PDF File",
        description="Uploads a pdf file and returns its UID."
    )
    def upload_pdf_file(
            self,
            file: UploadFile = File(...)
    ):
        validation_errors = FileValidator.validate_pdf_file(file)
        if validation_errors:
            return JSONResponse(status_code=400, content={"success": False, "errors": validation_errors})
        file_id = self.upload_service.upload_pdf_file(file)

        # from app.celery_worker.celery_tasks import pdf_embedded_process
        # task = pdf_embedded_process.delay(str(file_id))
        #
        # response = {
        #     "message": f"Embedding started for pdf {str(file_id)}",
        #     "file_id": str(file_id),
        #     "task_id": task.task_id
        # }
        #
        # return response
        return file_id