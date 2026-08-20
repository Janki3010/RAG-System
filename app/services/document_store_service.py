import json
import os
import traceback
from typing import List, Dict, Any, Optional, Tuple
from haystack.components.embedders import OpenAIDocumentEmbedder
from haystack.components.generators import OpenAIGenerator
from haystack.utils import Secret
from haystack import Document
from haystack_integrations.components.retrievers.pgvector import PgvectorEmbeddingRetriever
from haystack_integrations.document_stores.pgvector import PgvectorDocumentStore
from haystack.components.writers import DocumentWriter
from haystack.components.joiners.document_joiner import DocumentJoiner
import logging

from app.config.prompt import Prompts
from app.config.settings import settings
from app.services.page_index_service import PageIndexService
from app.services.pdf_page_service import PDFPageService

logger = logging.getLogger(__name__)

class DocumentStoreService:
    PAGEINDEX_BALANCED_BOOST = 0.2

    def __init__(self):
        self.prompt = Prompts()
        self.pdf_page_service = PDFPageService()
        self._pageindex_service = None
        if settings.USE_PAGE_INDEX:
            self._pageindex_service = PageIndexService()

    def _compute_pageindex_rank_score(self, page_number: Any, ordered_pages: List[Any]) -> Tuple[Optional[int], float]:
        """
        Convert pageindex page ordering into a normalized rank score [0, 1].
        Earlier pages in ordered_pages receive higher score.
        """
        if not ordered_pages:
            return None, 0.0

        page_int = int(page_number)
        normalized_pages = [int(p) for p in ordered_pages]
        normalized_pages = [p for p in normalized_pages if p is not None]
        if page_int is None or not normalized_pages:
            return None, 0.0

        try:
            rank = normalized_pages.index(page_int)
        except ValueError:
            return None, 0.0

        max_rank = max(len(normalized_pages) - 1, 1)
        rank_score = 1.0 - (rank / max_rank)
        return rank, rank_score

    def _blend_pageindex_score(self, paradedb_score: float, pageindex_rank_score: float) -> float:
        """
        Balanced blend: keep BM25/ParadeDB score primary, add modest pageindex rank boost.
        """
        return float(paradedb_score) + (
            float(pageindex_rank_score) * self.PAGEINDEX_BALANCED_BOOST
        )

    def embedded_and_store_documents(
            self,
            document: List,
            table_name: str,
            hnsw_index_name: str,
            keyword_index_name: str
    ) -> bool | None:
        try:
            open_ai_document_embedder = OpenAIDocumentEmbedder()
            open_ai_embedd_docs = open_ai_document_embedder.run(documents=document)

            open_ai_embedded_documents = open_ai_embedd_docs["documents"]

            document_store = PgvectorDocumentStore(
                connection_string=Secret.from_env_var("PG_CONN_STR"),
                create_extension=True,
                table_name=table_name,
                embedding_dimension=1536,
                recreate_table=False,
                hnsw_recreate_index_if_exists=False,
                hnsw_index_name=hnsw_index_name,
                keyword_index_name=keyword_index_name
            )

            document_writer = DocumentWriter(document_store=document_store)
            written_document = document_writer.run(open_ai_embedded_documents)
            return True

        except Exception as e:
            print(f"Error embedding and storing documents to {table_name}: {str(e)}")
            return False

    def retrieve_documents_with_page_index(
            self,
            query: str,
            pdf_page_ids: List[str] = None,
            file_id: str = None,
            table_name: str = "haystack_pdf_documents",
            top_k: int = 2,
    ) -> List:
        if not settings.USE_PAGE_INDEX or self._pageindex_service is None:
            return []
        try:
            import psycopg2
            from psycopg2.extras import RealDictCursor
            from haystack import Document

            documents = []
            if pdf_page_ids and len(pdf_page_ids) > 0:
                page_reference_file_ids = pdf_page_ids
            else:
                page_reference_file_ids = [file_id]

            page_reference_file_ids = [
                str(pid) for pid in (page_reference_file_ids or [])
                if pid is not None and str(pid).strip() != ""
            ]
            if not page_reference_file_ids:
                return []

            for pdf_id in page_reference_file_ids:
                result = self._pageindex_service.query(pdf_id, query)
                if result:
                    page_numbers = result.get("unique_page_numbers", [])

                    if len(page_numbers) == 0:
                        logger.info(
                            f"Page-index {pdf_id}: no pages identified, skipping"
                        )
                        continue

                    logger.info(
                        f"Page-index for page {pdf_id}: "
                        f"identified {len(page_numbers)} pages -> {page_numbers}"
                    )

                    try:
                        # Build WHERE conditions
                        where_conditions = ["meta->>'is_text' = 'true'"]

                        where_conditions.append(f"meta->>'pdf_id' = '{pdf_id}'")

                        page_numbers_str = "','".join(str(p) for p in page_numbers)
                        where_conditions.append(f"meta->>'page_number' IN ('{page_numbers_str}')")
                        where_clause = " AND ".join(where_conditions)

                        # ParadeDB BM25 query
                        sql_query = f"""
                            SELECT
                                id,
                                content,
                                meta,
                                paradedb.score(id) as relevance_score
                            FROM {table_name}
                            WHERE id @@@ paradedb.parse('content:' || %s, lenient => true)
                            AND {where_clause}
                            ORDER BY relevance_score DESC;
                        """
                        print(f"sql_query: {sql_query}")
                        # Execute with only query as parameter
                        conn = psycopg2.connect(os.getenv("PG_CONN_STR"))
                        cursor = conn.cursor(cursor_factory=RealDictCursor)
                        cursor.execute(sql_query, (query,))
                        results = cursor.fetchall()
                        cursor.close()
                        conn.close()

                        print(f"len(results): {len(results)}")
                        # Convert to Haystack Documents with blended scores
                        ref_candidates = []
                        for row in results:
                            row_meta = row.get("meta") or {}
                            print(f"row_meta: {row_meta}")
                            if not isinstance(row_meta, dict):
                                row_meta = {}

                            paradedb_score = float(row["relevance_score"]) if row["relevance_score"] else 0.0
                            print(f"paradedb_score: {paradedb_score}")
                            page_number = row_meta.get("page_number")
                            print(f"page_number: {page_number}")
                            pageindex_rank, pageindex_rank_score = self._compute_pageindex_rank_score(
                                page_number=page_number,
                                ordered_pages=page_numbers,
                            )
                            blended_score = self._blend_pageindex_score(
                                paradedb_score=paradedb_score,
                                pageindex_rank_score=pageindex_rank_score,
                            )
                            print(f"pageindex_rank: {pageindex_rank}")
                            print(f"pageindex_rank_score: {pageindex_rank_score}")
                            print(f"blended_score: {blended_score}")
                            row_meta["paradedb_score"] = paradedb_score
                            row_meta["pageindex_rank"] = pageindex_rank
                            row_meta["pageindex_rank_score"] = pageindex_rank_score
                            row_meta["pageindex_boost"] = (
                                    pageindex_rank_score * self.PAGEINDEX_BALANCED_BOOST
                            )
                            row_meta["blended_score"] = blended_score

                            doc = Document(
                                id=str(row['id']),
                                content=row['content'],
                                meta=row_meta,
                                score=blended_score,
                            )
                            ref_candidates.append(doc)

                        # Per reference file: sort by blended_score and take top_k
                        ref_candidates.sort(key=lambda d: d.score or 0.0, reverse=True)
                        top_docs = ref_candidates[:top_k]

                        documents.extend(top_docs)
                        logger.info(
                            f"Page-index for pdf {pdf_id}: "
                            f"{len(results)} BM25 hits -> top {len(top_docs)} selected"
                        )

                    except Exception as e:
                        logger.error(f"Error in retrieve_documents_with_page_index: {str(e)}")
                        logger.error(traceback.format_exc())

            logger.info(
                f"Page-index final: {len(documents)} documents from "
                f"{len(page_reference_file_ids)} ref files "
                f"(top_k={top_k} per file)"
            )

            return documents
        except Exception as e:
            logger.error(f"Error in retrieve_documents_with_page_index: {str(e)}")
            return []

    def retrieve_documents_with_paradedb(
        self,
        query: str,
        pdf_id: str = None,
        file_id: str = None,
        pdf_page_ids: list[str] = None,
        table_name: str = "haystack_pdf_documents",
        top_k: int = 5,
    ) -> List:
        """
        Simple ParadeDB BM25 retrieval.
        Returns Haystack Document objects.
        """
        try:
            import psycopg2
            from psycopg2.extras import RealDictCursor
            from haystack import Document

            # Build WHERE conditions
            where_conditions = ["meta->>'is_text' = 'true'"]

            if pdf_id:
                where_conditions.append(f"meta->>'pdf_id' = '{pdf_id}'")
            if file_id:
                where_conditions.append(f"meta->>'file_id' = '{file_id}'")
            elif pdf_page_ids and len(pdf_page_ids) > 0:
                pdf_ids = "','".join(pdf_page_ids)
                where_conditions.append(f"meta->>'pdf_id' IN ('{pdf_ids}')")


            where_clause = " AND ".join(where_conditions)

            # Simple ParadeDB query
            sql_query = f"""
                SELECT
                    id,
                    content,
                    meta,
                    paradedb.score(id) as relevance_score
                FROM {table_name}
                WHERE id @@@ paradedb.parse('content:' || %s, lenient => true)
                AND {where_clause}
                ORDER BY relevance_score DESC
                LIMIT {top_k};
            """

            # Execute with only query as parameter
            conn = psycopg2.connect(os.getenv("PG_CONN_STR"))
            cursor = conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(sql_query, (query,))
            results = cursor.fetchall()
            cursor.close()
            conn.close()

            # Convert to Haystack Documents
            documents = []
            for row in results:
                doc = Document(
                    id=str(row['id']),
                    content=row['content'],
                    meta=row['meta'],
                    score=float(row['relevance_score']) if row['relevance_score'] else 0.0
                )
                documents.append(doc)

            return documents

        except Exception as e:
            logger.error(f"ParadeDB retrieval error: {str(e)}")
            return []


    def retrieve_documents(
            self,
            query_string,
            pdf_id: str = None,
            file_id: str = None,
            pdf_page_ids: List[str] = None,
            table_name="haystack_pdf_documents",
            hnsw_index_name="pdf_hnsw_index",
            keyword_index_name="pdf_keyword_index",
            top_k: int = 2,
    ):
        try:
            document = Document(content=query_string)
            embedder = OpenAIDocumentEmbedder()
            result = embedder.run(documents=[document])
            query_embedding = result["documents"][0].embedding
            if query_embedding:
                print("Embedding of query_strig is done")

            document_store = PgvectorDocumentStore(
                connection_string=Secret.from_env_var("PG_CONN_STR"),
                create_extension=True,
                table_name=table_name,
                embedding_dimension=1536,
                recreate_table=False,
                hnsw_recreate_index_if_exists=False,
                hnsw_index_name=hnsw_index_name,
                keyword_index_name=keyword_index_name
            )
            metadata_conditions = []
            if pdf_id:
                metadata_conditions.append(
                    {"field": "meta.pdf_id", "operator": "==", "value": pdf_id}
                )
            if file_id:
                metadata_conditions.append(
                    {"field": "meta.file_id", "operator": "==", "value": file_id}
                )
            elif pdf_page_ids:
                pdf_page_conditions = []
                for pdf_id in pdf_page_ids:
                    pdf_page_conditions.append(
                        {"field": "meta.pdf_id", "operator": "==", "value": str(pdf_id)}
                    )

                metadata_conditions.append({
                    "operator": "OR",
                    "conditions": pdf_page_conditions
                })

            metadata_filter = {
                "operator": "AND",
                "conditions": metadata_conditions
            }
            print(f"metadata_filter: {metadata_filter}")

            retriever = PgvectorEmbeddingRetriever(document_store=document_store)
            embedding_results = retriever.run(
                query_embedding=query_embedding,
                filters=metadata_filter,
                top_k=top_k
            )

            embedding_docs = [
                doc for doc in embedding_results.get("documents", [])
                if doc.score is not None and doc.score > 0.7
            ]

            print(f"embedding_docs: {embedding_docs}")

            if not embedding_docs:
                print(f"No documents found fo query: {query_string}")
                return {
                    "retrieved_documents": []
                }

            keyword_docs = self.retrieve_documents_with_paradedb(
                query=query_string,
                pdf_id=pdf_id,
                file_id=file_id,
                pdf_page_ids=pdf_page_ids,
                top_k=3
            )
            print(f"keyword_docs: {keyword_docs}")

            pageindex_docs = self.retrieve_documents_with_page_index(
                query=query_string,
                pdf_page_ids=pdf_page_ids
            )
            print(f"pageindex_docs: {pageindex_docs}")

            all_doc_lists = [embedding_docs]

            if keyword_docs:
                all_doc_lists.append(keyword_docs)

            if pageindex_docs:
                all_doc_lists.append(pageindex_docs)

            joiner = DocumentJoiner(join_mode="merge")
            joined = joiner.run(documents=all_doc_lists)
            related_docs = joined["documents"]

            return {
                "retrieved_documents": [
                    {
                        k: v
                        for k, v in doc.to_dict().items()
                        if k not in ["embedding", "sparse_embedding"]
                    }
                    for doc in related_docs
                ],
            }
        except Exception as e:
            print(f"Error in retrieved_documents: {str(e)}")
            return {
                "retrieved_documents": []
            }

    def retrieve_result(
            self,
            query_string: str,
            documents: List[Dict[str, Any]],
    ):
        try:
            text = "\n\n".join([
                f"\n{doc.get('content', '')}"
                for doc in documents
            ])
            query_prompt = self.prompt.RETRIEVE_RES_PROMPT \
            .replace("{query_string}", query_string) \
            .replace("{text}", text)

            generator = OpenAIGenerator(
                model="gpt-4.1",
                api_key=Secret.from_env_var("OPENAI_API_KEY"),
                generation_kwargs={"temperature": 0.0, "max_tokens": 4096}
            )
            result = generator.run(prompt=query_prompt)
            result_text = result["replies"][0]
            try:
                result_json = json.loads(result_text)
            except json.JSONDecodeError:
                result_json = {"answer": result_text}

            return result_json
        except Exception as e:
            print(f"Error {str(e)}")
            return None
