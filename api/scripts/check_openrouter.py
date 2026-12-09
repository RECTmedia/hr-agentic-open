"""Live check: uv run python scripts/check_openrouter.py <cv.pdf>"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langchain_core.messages import HumanMessage  # noqa: E402

from app.ai.llm import cv_content_block, structured  # noqa: E402
from app.ai.schemas import Contact  # noqa: E402
from app.config import settings  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: uv run python scripts/check_openrouter.py <cv.pdf>")
    if not settings.openrouter_api_key:
        sys.exit("OPENROUTER_API_KEY is empty; set it in api/.env first")
    data = Path(sys.argv[1]).read_bytes()
    msg = HumanMessage(
        content=[
            {"type": "text", "text": "Extract the candidate's contact details"},
            cv_content_block(data, "application/pdf"),
        ]
    )
    llm = structured(Contact)
    print(llm.invoke([msg]))


if __name__ == "__main__":
    main()
