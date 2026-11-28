from celery_app import celery_app

from api.services import LeiService


@celery_app.task(name="process_upload")
def process_upload(job_id: str, api_key: str | None = None) -> None:
    service = LeiService()
    service.process_upload_job(job_id, api_key=api_key)


@celery_app.task(name="reindex_document")
def reindex_document(user_hash: str, content_hash: str, target_ref: str, api_key: str | None = None) -> None:
    LeiService().reindex_document(user_hash, content_hash, target_ref, api_key=api_key)
