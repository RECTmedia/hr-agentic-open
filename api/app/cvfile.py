"""What counts as a CV file: a PDF or an image, at most 10 MB. Shared by uploads, /karir, the portal and CVs sent by
WhatsApp or email."""

MAX_CV_BYTES = 10 * 1024 * 1024


def detect_cv_mime(data: bytes) -> str | None:
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None
