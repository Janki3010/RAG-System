import json
from typing import List, Dict, Any
from haystack.components.embedders import OpenAIDocumentEmbedder
from haystack.components.generators import OpenAIGenerator
from haystack.utils import Secret
from haystack import Document
from haystack_integrations.components.retrievers.pgvector import PgvectorEmbeddingRetriever
from haystack_integrations.document_stores.pgvector import PgvectorDocumentStore
from haystack.components.writers import DocumentWriter

from app.config.prompt import Prompts


class DocumentStoreService:
    def __init__(self):
        self.prompt = Prompts()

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

    def retrieve_documents(
            self,
            query_string,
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

            retriever = PgvectorEmbeddingRetriever(document_store=document_store)
            retrieved = retriever.run(
                query_embedding=query_embedding,
                top_k=top_k
            )

            related_docs = retrieved.get("documents", [])
            print(f"related_docs: {related_docs}")

            if not related_docs:
                print(f"No documents found fo query: {query_string}")
                return {
                    "retrieved_documents": []
                }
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
