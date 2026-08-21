from uuid import UUID
import gc
import fitz
from PIL import Image
import io
from io import BytesIO
import pytesseract
from pathlib import Path
from typing import Any, Dict, List
from haystack import Document
import logging

from app.services.upload_file_service import UploadFileService
from app.config.constants import ProcessingStatusConstants
from app.config.settings import settings
from app.services.document_store_service import DocumentStoreService
from app.services.pdf_page_service import PDFPageService
from app.utils.save_file import get_temporary_local_storage_path, get_pages_path, get_full_filepath, \
    get_relative_path

logger = logging.getLogger(__name__)

class EmbeddedService:
    def __init__(self):
        self.pdf_page_service = PDFPageService()
        self.document_store_service = DocumentStoreService()
        self.upload_file_service = UploadFileService()

    def process_pdf_page(self, pdf_id: str, pdf_file_path: str, file_id: str, page_number: str):
      try:
            page_document = []
            extracted_text = self.extract_text_from_pdf(pdf_file_path)
            if extracted_text.strip():
                # Create Haystack Document with extracted text
                page_doc = self.create_document(
                    content=extracted_text,
                    pdf_id=pdf_id,
                    file_id=file_id,
                    page_number=page_number,
                    is_text=True,
                )
                if page_doc:
                    page_document.append(page_doc)
                    print(f"pdf {pdf_file_path} processed successfully")

                    page_json = {"extracted_text": extracted_text}
                    update_page = (
                        self.pdf_page_service.update_file_page(
                            pdf_id,
                            {"page_json": page_json}
                        )
                    )
                    if update_page:
                        print(f"Added pdf_json for {pdf_id}")
                else:
                    print(f"Failed to create document for {pdf_file_path}")
            else:
                print(f"No text extracted for {pdf_file_path}")
            return page_document
      except Exception as e:
          print(e)
          return False

    def extract_text_from_pdf(self, pdf_file_path):
        text_content = ""
        pages_content = []
        try:
            with fitz.open(pdf_file_path) as doc:
                for page in doc:
                    pdf_text = page.get_text().strip() + "\n"

                # Only use OCR if PDF text extraction returned little or no text
                if not pdf_text or len(pdf_text) < 300:
                    # Render full page to image and perform OCR
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
                    img_data = pix.tobytes("png")

                    with Image.open(io.BytesIO(img_data)) as img:
                        image_text = pytesseract.image_to_string(
                            img,
                            lang='eng',
                            config='--psm 3 --oem 3'
                        ).strip()

                    page_text = image_text if image_text else "[No text extracted]"
                else:
                    page_text = pdf_text

                # Add simple page separator
                pages_content.append(f"\n--- Page {page.number + 1} ---\n{page_text}")

            full_text = "\n".join(pages_content)
            print(f"Extraction complete. Returning extracted content.")
            return full_text
        except Exception as e:
            print(f"Error extracting text from {pdf_file_path}: {str(e)}")
            return ""

    def create_document(
            self,
            content: str,
            pdf_id: str,
            file_id: str,
            page_number: str,
            is_text: bool = False
    ) -> Document | None:
        try:
            clean_content = content.replace("\x00", "")
            return Document(
                content=clean_content,
                meta={
                    "pdf_id": pdf_id,
                    "file_id": file_id,
                    "is_text": is_text,
                    "page_number": page_number,
                }
            )
        except Exception as e:
            print(e)
            return None

    def process_pdf(self, pdf_id: str, pdf_file_path: str, file_id: str, page_number: str):
        try:
            page_documents = self.process_pdf_page(str(pdf_id), str(pdf_file_path), str(file_id), str(page_number))
            if page_documents:
                success = self.document_store_service.embedded_and_store_documents(
                    page_documents,
                    table_name="haystack_pdf_documents",
                    hnsw_index_name="pdf_hnsw_index",
                    keyword_index_name="pdf_keyword_index",
                )
                if not success:
                    print("FAILED to embed and store document")
                    return False
                return True
            return False
        except Exception as e:
            print(f"Failed to process pdf :{str(e)}")
            return False

    def get_file_path(self, pdf_id: str, file_name: str):
        pdf_dir = None
        if pdf_id:
            pdf_dir = get_temporary_local_storage_path() / "pdf" / pdf_id / file_name
        return pdf_dir

    def write(self, path: str, contents: str, options: Dict[str, Any] = None):
        binary_mode = options.get("binary", False) if options else False
        mode = "wb" if binary_mode else "w"
        encoding = None if options.get("binary", False) else options.get("encoding", "utf-8")
        with Path(path).open(mode, encoding=encoding) as wfile:
            wfile.write(contents)

    def process_single_page(self, page, file_id: str):
        try:
            update_page = (
                self.pdf_page_service.update_file_page(
                    page.id,
                    {"status": ProcessingStatusConstants.PROCESSING}
                )
            )
            if update_page:
                print("Update pdf file page status to PROCESSING")

            page_full_path = get_full_filepath(page.page_filepath)
            success = self.process_pdf(page.id, page_full_path, file_id, page.page_number)
            if not success:
                update_page = (
                    self.pdf_page_service.update_file_page(
                        page.id,
                        {"status": ProcessingStatusConstants.FAILED}
                    )
                )
                if update_page:
                    print("Update pdf file page status to FAILED")
                print("FAILED to process_pdf")
                return False
            update_page = (
                self.pdf_page_service.update_file_page(
                    page.id,
                    {"status": ProcessingStatusConstants.COMPLETED}
                )
            )
            if update_page:
                print("Update pdf file page status to COMPLETED")
            return True
        except Exception as e:
            print(f"Getting an Error at time of process_single_page {str(e)}")
            return False

    def proces_multiple_pages(self, page_to_process: List, file_id: str):
        print("process multiple pages")
        pdf_processing_failed = False
        for page in page_to_process:
            single_page_failed = not self.process_single_page(page, file_id)
            if single_page_failed:
                pdf_processing_failed = True

            gc.collect()
        return pdf_processing_failed

    def create_pages_from_pdf(self, pdf_path: str, output_dir: str, file_id: str):
        page_records = []
        print(f"pdf path: {pdf_path}")
        print(f"output dir path: {output_dir}")
        with fitz.open(pdf_path) as pdf_document:
            for page_num in range(len(pdf_document)):
                try:
                     print(f"Processing page {page_num + 1}")
                     with fitz.open() as new_pdf:
                         new_pdf.insert_pdf(
                             pdf_document,
                             from_page=page_num,
                             to_page=page_num,
                             links=False,
                             annots=False
                         )

                         pdf_filename = f"{page_num + 1}.pdf"
                         page_pdf_path = f"{output_dir}/{pdf_filename}"

                         with BytesIO() as pdf_bytes:
                             new_pdf.save(pdf_bytes)
                             self.write(
                                 page_pdf_path, pdf_bytes.getvalue(), options={"binary": True}
                             )

                         page_record = {
                            "page_number": page_num + 1,
                            "file_id": file_id,
                            "page_filepath": get_relative_path(page_pdf_path),
                            "status": ProcessingStatusConstants.PENDING
                        }
                         page_records.append(page_record)
                         gc.collect()

                except Exception as e:
                   print(f"❌ Error processing page {page_num + 1}: {e}")

        return (
            self.pdf_page_service.create_multiple_file_pages(page_records)
        )

    def process_multi_page_pdf(self, file_id: str):
        try:
            file_path = self.upload_file_service.get_file_path_by_file_id(file_id)
            existing_pages = self.pdf_page_service.get_all_pdf_pages_by_fileid(file_id)
            is_retry = any(
                page.status == ProcessingStatusConstants.FAILED
                for page in existing_pages
            )
            if not is_retry:
                pdf_path = self.get_file_path(file_id, Path(file_path).name)
                pdf_file_pages_dir = get_pages_path(file_id)
                page_to_process = self.create_pages_from_pdf(
                    str(pdf_path), str(pdf_file_pages_dir), file_id
                )
            else:
                page_to_process = [
                    page
                    for page in existing_pages
                    if page.status == ProcessingStatusConstants.FAILED
                ]

            pdf_processing_failed = self.proces_multiple_pages(
                page_to_process, file_id
            )
            if pdf_processing_failed:
                return False
            else:
                if settings.USE_PAGE_INDEX:
                    try:
                        from app.services.page_index_service import PageIndexService
                        logger.info(f"In process_pdf --> starting page index ingestion")
                        page_index_service = PageIndexService()
                        page_index_service.ingest(file_id)
                    except Exception as e:
                        logger.error(f"process_pdf --> Page index ingestion failed for {file_id} : {str(e)}")

            return True
        except Exception as e:
            print(f"Getting an error at time of process_multi_pae_pdf: {str(e)}")
            return False