from app.services.document_store_service import DocumentStoreService
from app.utils.save_file import get_temporary_local_storage_path

import fitz
from PIL import Image
import io
import pytesseract
from haystack import Document

class EmbeddedService:
    def __init__(self):
        self.document_store_service = DocumentStoreService()

    def process_pdf_page(self,pdf_id, pdf_file_path):
      try:
            page_document = []
            extracted_text = self.extract_text_from_pdf(pdf_file_path)
            if extracted_text.strip():
                # Create Haystack Document with extracted text
                page_doc = self.create_document(
                    content=extracted_text,
                    pdf_id=pdf_id,
                    is_text=True,
                )
                if page_doc:
                    page_document.append(page_doc)
                    print(f"pdf {pdf_file_path} processed successfully")
                else:
                    print(f"Failed to create document for {pdf_file_path}")
            else:
                print(f"No text extracted for {pdf_file_path}")
            return page_document
      except Exception as e:
          print(e)
          return None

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
            is_text: bool = False
    ) -> Document:
        try:
            clean_content = content.replace("\x00", "")
            return Document(
                content=clean_content,
                meta={
                    "pdf_id": pdf_id,
                    "is_text": is_text
                }
            )
        except Exception as e:
            print(e)
            return None

    def process_pdf(self, pdf_id):
        try:
            pdf_file_path, pdf_file = None, None
            if pdf_id:
                pdf_dir = get_temporary_local_storage_path() / "pdf" / pdf_id
                if pdf_dir.exists() and any(pdf_dir.iterdir()):
                    pdf_file = list(pdf_dir.glob("*.pdf"))

                    if not pdf_file:
                        raise FileNotFoundError(f"No PDF file found in {pdf_dir}")

                    pdf_file_path = pdf_file[0]  # Take the first PDF file
                page_documents = self.process_pdf_page(pdf_id, pdf_file_path)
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
                else:
                    return False
            return True
        except Exception as e:
            print(f"Failed to process pdf :{str(e)}")
            return False
