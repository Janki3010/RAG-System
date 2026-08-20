from fastapi import APIRouter
from fastapi_restful.cbv import cbv
from starlette.status import HTTP_200_OK

from app.services.pdf_page_service import PDFPageService
from app.services.query_service import QueryService

query_router = APIRouter(prefix="/query", tags=["Query"])

@cbv(query_router)
class QueryController:
    def __init__(self):
        self.query_service = QueryService()
        self.pdf_page_service = PDFPageService()

    @query_router.post(
        "/",
        status_code=HTTP_200_OK,
        summary="Ask Query",
        description="Ask your query here!!!"
    )
    def process_query(
            self,
            query: str,
            file_id: str=None,
    ):
        pdf_page_ids = []
        all_pages = self.pdf_page_service.get_all_pdf_pages_by_fileid(file_id)
        for page in all_pages:
            pdf_page_ids.append(str(page.id))
        result = self.query_service.process_query(query, pdf_page_ids)
        if result:
            return result.get("answer")
        return None