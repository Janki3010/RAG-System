from typing import List

from app.services.document_store_service import DocumentStoreService


class QueryService:
    def __init__(self):
        self.document_service = DocumentStoreService()

    def process_query(self, query, pdf_page_ids: List[str] = None) -> dict:
       try:
            result = None
            res = self.document_service.retrieve_documents(
                query_string=query,
                pdf_page_ids=pdf_page_ids,
                table_name="haystack_pdf_documents",
                hnsw_index_name="pdf_hnsw_index",
                keyword_index_name="pdf_keyword_index",
            )

            if res and res.get("retrieved_documents"):
                retrieved_documents = res["retrieved_documents"]

                if retrieved_documents:
                    result = self.document_service.retrieve_result(
                        query_string=query,
                        documents=retrieved_documents
                    )
                    if not result:
                        return None
            return result
       except Exception as e:
           print(f"Error at time of retrieving result: {str(e)}")
           return None
