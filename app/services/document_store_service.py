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
            file_id: str,
            pdf_page_ids: List[str] = None,
            table_name: str = "haystack_pdf_documents",
            top_k: int = 2,
    ) -> List:

        if not settings.USE_PAGE_INDEX or self._pageindex_service is None:
            logger.info(
                "PageIndex retrieval disabled or PageIndex service is unavailable"
            )
            return []

        try:
            from psycopg2 import connect
            from psycopg2.extras import RealDictCursor
            from haystack import Document

            documents = []

            if pdf_page_ids:
                page_reference_file_ids = pdf_page_ids
            else:
                page_reference_file_ids = [file_id]

            page_reference_file_ids = [
                str(pid).strip()
                for pid in (page_reference_file_ids or [])
                if pid is not None and str(pid).strip() != ""
            ]

            if not page_reference_file_ids:
                logger.info("PageIndex retrieval: no PDF IDs provided")
                return []

            logger.info(
                f"PageIndex retrieval started: "
                f"query={query!r}, "
                f"pdf_ids={page_reference_file_ids}, "
                f"top_k={top_k}"
            )

            conn = connect(os.getenv("PG_CONN_STR"))
            cursor = conn.cursor(cursor_factory=RealDictCursor)

            try:
                for pdf_id in page_reference_file_ids:
                    logger.info(
                        f"PageIndex: querying PDF {pdf_id} for query: {query!r}"
                    )

                    try:
                        result = self._pageindex_service.query(
                            file_id,
                            query
                        )
                        print(f"pageindex result: {result}")
                    except Exception as e:
                        logger.error(
                            f"PageIndex query failed for PDF {pdf_id}: {e}"
                        )
                        logger.error(traceback.format_exc())
                        continue

                    if not result:
                        logger.info(
                            f"PageIndex {pdf_id}: no result returned"
                        )
                        continue

                    page_numbers = result.get(
                        "unique_page_numbers",
                        []
                    )

                    if not page_numbers:
                        logger.info(
                            f"PageIndex {pdf_id}: "
                            f"no relevant pages identified"
                        )
                        continue

                    normalized_page_numbers = []

                    for page_number in page_numbers:
                        try:
                            normalized_page_numbers.append(
                                int(page_number)
                            )
                        except (TypeError, ValueError):
                            logger.warning(
                                f"PageIndex {pdf_id}: "
                                f"invalid page number: {page_number}"
                            )

                    if not normalized_page_numbers:
                        logger.info(
                            f"PageIndex {pdf_id}: "
                            f"no valid page numbers after normalization"
                        )
                        continue

                    normalized_page_numbers = list(
                        dict.fromkeys(normalized_page_numbers)
                    )
                    print(f"Normalized page numbers: {normalized_page_numbers}")

                    logger.info(
                        f"PageIndex {pdf_id}: "
                        f"identified pages -> {normalized_page_numbers}"
                    )


                    placeholders = ", ".join(
                        ["%s"] * len(normalized_page_numbers)
                    )

                    sql_query = f"""
                        SELECT
                            id,
                            content,
                            meta
                        FROM {table_name}
                        WHERE meta->>'is_text' = 'true'
                          AND meta->>'file_id' = %s
                          AND meta->>'page_number' IN ({placeholders})
                    """

                    sql_params = [
                        pdf_id,
                        *[str(page) for page in normalized_page_numbers]
                    ]

                    logger.debug(
                        f"PageIndex SQL for PDF {pdf_id}: "
                        f"{sql_query}"
                    )

                    try:
                        cursor.execute(
                            sql_query,
                            sql_params
                        )

                        results = cursor.fetchall()
                        print(f"sql result: {results}")
                    except Exception as e:
                        logger.error(
                            f"Database error while fetching "
                            f"PageIndex pages for PDF {pdf_id}: {e}"
                        )
                        logger.error(traceback.format_exc())
                        continue

                    logger.info(
                        f"PageIndex {pdf_id}: "
                        f"fetched {len(results)} documents "
                        f"from PostgreSQL"
                    )

                    if not results:
                        logger.info(
                            f"PageIndex {pdf_id}: "
                            f"PageIndex identified pages "
                            f"{normalized_page_numbers}, "
                            f"but no matching documents were found "
                            f"in PostgreSQL"
                        )
                        continue


                    ref_candidates = []

                    for row in results:
                        row_meta = row.get("meta") or {}
                        if not isinstance(row_meta, dict):
                            row_meta = {}
                        page_number = row_meta.get("page_number")
                        try:
                            page_number_int = int(page_number)
                        except (TypeError, ValueError):
                            logger.warning(
                                f"Document {row.get('id')} has invalid "
                                f"page_number={page_number}"
                            )
                            continue

                        pageindex_rank, pageindex_rank_score = (
                            self._compute_pageindex_rank_score(
                                page_number=page_number_int,
                                ordered_pages=normalized_page_numbers,
                            )
                        )

                        pageindex_score = float(
                            pageindex_rank_score or 0.0
                        )

                        row_meta["pageindex_rank"] = pageindex_rank
                        row_meta["pageindex_rank_score"] = pageindex_score
                        row_meta["pageindex_score"] = pageindex_score

                        row_meta["pageindex_query"] = query

                        logger.debug(
                            f"PageIndex document: "
                            f"id={row.get('id')}, "
                            f"page={page_number_int}, "
                            f"rank={pageindex_rank}, "
                            f"score={pageindex_score}"
                        )

                        doc = Document(
                            id=str(row["id"]),
                            content=row["content"],
                            meta=row_meta,
                            score=pageindex_score,
                        )

                        ref_candidates.append(doc)

                    ref_candidates.sort(
                        key=lambda d: d.score or 0.0,
                        reverse=True
                    )

                    top_docs = ref_candidates[:top_k]

                    documents.extend(top_docs)

                    logger.info(
                        f"PageIndex {pdf_id}: "
                        f"{len(ref_candidates)} candidates -> "
                        f"top {len(top_docs)} selected"
                    )

            finally:
                cursor.close()
                conn.close()

            logger.info(
                f"PageIndex final: "
                f"{len(documents)} documents from "
                f"{len(page_reference_file_ids)} PDF(s), "
                f"top_k={top_k} per PDF"
            )
            return documents

        except Exception as e:
            logger.error(
                f"Error in retrieve_documents_with_page_index: {e}"
            )
            logger.error(traceback.format_exc())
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
            file_id: str ,
            pdf_id: str = None,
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

            # keyword_docs = self.retrieve_documents_with_paradedb(
            #     query=query_string,
            #     pdf_id=pdf_id,
            #     file_id=file_id,
            #     pdf_page_ids=pdf_page_ids,
            #     top_k=3
            # )
            # print(f"keyword_docs: {keyword_docs}")

            pageindex_docs = self.retrieve_documents_with_page_index(
                query=query_string,
                pdf_page_ids=pdf_page_ids,
                file_id=file_id,
            )
            print(f"pageindex_docs: {pageindex_docs}")

            all_doc_lists = [embedding_docs]

            # if keyword_docs:
            #     all_doc_lists.append(keyword_docs)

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
