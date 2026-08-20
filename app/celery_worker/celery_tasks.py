import logging

from app.celery_worker.celery_config import celery_app
from app.utils.save_file import remove_pdf_and_pages

logger = logging.getLogger(__name__)

@celery_app.task(bind=True, soft_time_limit=600, time_limit=660)
def pdf_embedded_process(self, pdf_id: str):
    logger.info(f"pdf_embedded_process started for {pdf_id}")
    try:
        from app.services.embedded_service import EmbeddedService
        embedding_service = EmbeddedService()
        embedding_service.process_multi_page_pdf(pdf_id)
    except Exception as e:
        logger.error(f"Getting an error at a time of embedding: {str(e)}")
    # finally:
        # remove_pdf_and_pages(pdf_id)

