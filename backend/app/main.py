from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import database
from app.config import settings
from app.database import engine
from app.documents.upload_limits import DocumentUploadBodyLimitMiddleware
from app.security.rate_limit import close_redis_client


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    from app.rollback_schema import require_rollback_schema

    await require_rollback_schema()
    if not settings.DOCUMENT_VISION_ENABLED:
        from app.documents.processing_policy import set_vision_policy

        async with database.async_session_factory() as db, db.begin():
            await set_vision_policy(db, enabled=False, performed_by="system")
    else:
        from app.documents.processing_policy import reconcile_vision_policy_configuration
        from app.documents.vision_config import get_vision_config

        async with database.async_session_factory() as db, db.begin():
            await reconcile_vision_policy_configuration(db, config=get_vision_config(settings))
    yield
    await close_redis_client()
    await engine.dispose()


app = FastAPI(
    title="Personal Advisor API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(DocumentUploadBodyLimitMiddleware)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "environment": settings.ENVIRONMENT}


from app.advisor.ai_settings_router import router as advisor_settings_router
from app.advisor.router import router as advisor_router
from app.audit import models as _audit_models  # noqa: F401 - register audit_events metadata
from app.documents import job_models as _document_job_models  # noqa: F401 - register job metadata
from app.documents import models as _document_models  # noqa: F401 - register document metadata
from app.documents.review_router import router as document_review_router
from app.documents.router import router as documents_router
from app.finance import models as _finance_models  # noqa: F401 - register finance metadata
from app.finance.router import router as finance_router
from app.identity.router import router as identity_router
from app.inbox.router import router as inbox_router
from app.security.csrf import require_csrf
from app.work.router import router as work_router

csrf_dependency = [Depends(require_csrf)]

app.include_router(
    identity_router, prefix="/api/auth", tags=["identity"], dependencies=csrf_dependency
)
app.include_router(
    finance_router, prefix="/api/finance", tags=["finance"], dependencies=csrf_dependency
)
app.include_router(work_router, prefix="/api/work", tags=["work"], dependencies=csrf_dependency)
app.include_router(inbox_router, prefix="/api/inbox", tags=["inbox"], dependencies=csrf_dependency)
app.include_router(
    advisor_router, prefix="/api/advisor", tags=["advisor"], dependencies=csrf_dependency
)
app.include_router(
    advisor_settings_router, prefix="/api/advisor", tags=["advisor"], dependencies=csrf_dependency
)
app.include_router(
    documents_router, prefix="/api/documents", tags=["documents"], dependencies=csrf_dependency
)
app.include_router(
    document_review_router,
    prefix="/api/documents",
    tags=["documents"],
    dependencies=csrf_dependency,
)
