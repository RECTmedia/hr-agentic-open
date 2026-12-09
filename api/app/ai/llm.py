import base64

from langchain_openai import ChatOpenAI

from app.config import settings

def get_llm() -> ChatOpenAI:
    """Reads the model and key at every call: HR can change them in Pengaturan (app/ai_settings.py)."""
    return ChatOpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=settings.openrouter_api_key,
        model=settings.llm_model,
        temperature=0,
        timeout=120,
    )


def structured(schema):
    """The model with structured output. Use function_calling (Pengaturan, or LLM_STRUCTURED_METHOD) when the
    chosen model rejects json_schema."""
    return get_llm().with_structured_output(schema, method=settings.llm_structured_method)


def cv_content_block(data: bytes, mime: str) -> dict:
    b64 = base64.b64encode(data).decode()
    if mime == "application/pdf":
        return {
            "type": "file",
            "file": {"filename": "cv.pdf", "file_data": f"data:{mime};base64,{b64}"},
        }
    if mime in ("image/png", "image/jpeg", "image/webp"):
        return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
    raise ValueError(f"unsupported CV mime type: {mime}")
