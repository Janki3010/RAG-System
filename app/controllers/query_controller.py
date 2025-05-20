from fastapi import APIRouter
from fastapi_restful.cbv import cbv
from starlette.status import HTTP_200_OK

from app.services.query_service import QueryService

query_router = APIRouter(prefix="/query", tags=["Query"])

@cbv(query_router)
class QueryController:
    def __init__(self):
        self.query_service = QueryService()

    @query_router.post(
        "/",
        status_code=HTTP_200_OK,
        summary="Ask Query",
        description="Ask your query here!!!"
    )
    def process_query(
            self,
            query: str
    ):
        result = self.query_service.process_query(query)
        if result:
            return result.get("answer")
        return None