import json
import logging

from app.utils.save_file import get_pages_path, save_json
from app.pageindex import config
from app.pageindex.utils import extract_json, get_page_numbers_from_query_response, llm_completion
from app.config.settings import settings
from app.services.pdf_page_service import PDFPageService

logger = logging.getLogger(__name__)

TOC_CHECK_PAGES = 20
MAX_PAGES_PER_NODE = 10
MAX_TOKENS_PER_NODE = 20000
IF_ADD_NODE_ID = True
IF_ADD_NODE_SUMMARY = True
IF_ADD_DOC_DESCRIPTION = False
IF_ADD_NODE_TEXT = False

class PageIndexService:
    def __init__(self):
        self.pdf_page_service = PDFPageService()
        self.config = config(
            model=settings.PAGE_INDEX_MODEL,
            toc_check_page_num=TOC_CHECK_PAGES,
            max_page_num_each_node=MAX_PAGES_PER_NODE,
            max_token_num_each_node=MAX_TOKENS_PER_NODE,
            if_add_node_id=IF_ADD_NODE_ID,
            if_add_node_summary=IF_ADD_NODE_SUMMARY,
            if_add_doc_description=IF_ADD_DOC_DESCRIPTION,
            if_add_node_text=IF_ADD_NODE_TEXT,
        )

    def ingest(self, pdf_id: str):
        rows = self._load_page_rows(pdf_id)

        from app.pageindex import page_index_main_from_rows
        toc_with_page_number = page_index_main_from_rows(rows, self.config)

        page_path = get_pages_path(pdf_id)
        pageindex_path = page_path / "pageindex.json"
        save_json(pageindex_path, toc_with_page_number)
        print(f"Pageindex stored at: {pageindex_path}")
        return pageindex_path

    def _load_pageindex(self, file_id: str) -> dict | None:
        page_path = get_pages_path(file_id)
        pageindex_path = page_path / "pageindex.json"
        if not pageindex_path.exists():
            logger.warning(f"No pageindex found for {file_id} at {pageindex_path}")
            return None
        return json.loads(pageindex_path.read_text(encoding="utf-8"))

    def _load_page_rows(self, file_id: str) -> list[str]:
        """Re-load the raw page texts so we can pull exact content."""
        all_pages = self.pdf_page_service.get_all_pdf_pages_by_fileid(file_id)
        rows = []
        for page in all_pages:
            if isinstance(page.page_json, dict):
                text = page.page_json.get("extracted_text", "")
            elif isinstance(page.page_json, str):
                text = page.page_json
            else:
                text = ""
            rows.append(text)
        return rows

    def query(self, file_id: str, query: str):
            index = self._load_pageindex(file_id=file_id)

            prompt = f"""
            You are given a query and the tree structure of a document.
            You need to find all nodes that are likely to contain the answer.
        
            Query: {query}
        
            Document tree structure: {index}
        
            Reply in the following JSON format:
            {{
              "thinking": <your reasoning about which nodes are relevant>,
              "node_list": [{{"node": <node_id>, "pages": <start_index>-<end_index>}}, ...]
        
            }}
            """
            response = llm_completion(model=settings.PAGE_INDEX_MODEL, prompt=prompt)
            response = extract_json(response)
            response['unique_page_numbers'] = get_page_numbers_from_query_response(response)
            return response
