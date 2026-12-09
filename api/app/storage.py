import asyncio

from app.auth import supabase

# CVs live in the private `cvs` bucket at "{job_id}/{application_id}"; the SDK is sync, so each call runs in a thread.


def _bucket():
    return supabase().storage.from_("cvs")


async def upload_cv(path: str, data: bytes, mime: str) -> None:
    await asyncio.to_thread(_bucket().upload, path, data, {"content-type": mime, "upsert": "true"})


async def remove_cv(path: str) -> None:
    await asyncio.to_thread(_bucket().remove, [path])


async def download_cv(path: str) -> bytes:
    return await asyncio.to_thread(_bucket().download, path)


async def signed_cv_url(path: str, seconds: int = 300) -> str:
    return (await asyncio.to_thread(_bucket().create_signed_url, path, seconds))["signedURL"]
