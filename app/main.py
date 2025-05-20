from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from app.config.settings import settings
from app.controllers.authentication_controller import auth_router
from app.controllers.embedded_controller import embedded_router
from app.controllers.query_controller import query_router
from app.controllers.upload_file_controller import upload_router
from app.middleware.auth_middleware import AuthMiddleware
from app.middleware.custom_openapi import CustomOpenAPI

limiter = Limiter(key_func=get_remote_address, default_limits=["1/seconds"])

app = FastAPI(title="RAG")

app.state.limiter = limiter

app.add_middleware(AuthMiddleware)

# Add SlowAPI middleware
app.add_middleware(SlowAPIMiddleware)

origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(upload_router)
app.include_router(embedded_router)
app.include_router(query_router)

# Initialize and set custom OpenAPI
custom_openapi = CustomOpenAPI(app)
app.openapi = custom_openapi.generate_openapi


@app.exception_handler(RateLimitExceeded)
def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": "Rate limit exceeded. Try again later."},
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(settings.PORT), reload=True)