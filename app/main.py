from fastapi import FastAPI

from app.channels import whatsapp

app = FastAPI(title="SafarSaathi")
app.include_router(whatsapp.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
