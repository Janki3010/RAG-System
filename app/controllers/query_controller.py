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
            file_id: str
    ):
        result = self.query_service.process_query(query, file_id)
        if result:
            return result.get("answer")
        return None