"""Revalidate access before reusing immutable, device-cached previews."""
import hashlib
import io
import os
from contextlib import closing
from functools import lru_cache

from botocore.exceptions import ClientError
from fastapi import HTTPException, Response
from PIL import Image

from . import cloud, store


def cached_image(request, version, load):
    # Only call after checking that the viewer may still access this image.
    tag = '"' + hashlib.sha256(version.encode()).hexdigest() + '"'
    headers = {'Cache-Control': 'private, no-cache', 'ETag': tag}
    validators = request.headers.get('if-none-match', '').split(',')
    if any(v.strip().removeprefix('W/') in (tag, '*') for v in validators):
        return Response(status_code=304, headers=headers)
    return Response(load(), media_type='image/webp', headers=headers)


@lru_cache(maxsize=64)
def _webp(bucket, key):
    if bucket:
        try:
            obj = cloud.client('s3').get_object(Bucket=bucket, Key=key)
            with closing(obj['Body']) as stream:
                source = io.BytesIO(stream.read())
        except ClientError as exc:
            if exc.response['Error']['Code'] in ('NoSuchKey', '404'):
                raise HTTPException(404, 'image_missing') from None
            raise HTTPException(503, 'image_unavailable') from None
    else:
        source = key
    try:
        with Image.open(source) as image:
            image.thumbnail((512, 512))
            result = io.BytesIO()
            image.save(result, 'WEBP', quality=88, method=3)
            return result.getvalue()
    except FileNotFoundError:
        raise HTTPException(404, 'image_missing') from None


def preview(request, job):
    # Completed job IDs are immutable. Never put a signed URL or session in a tag.
    def load():
        if cloud.enabled():
            return _webp(os.environ['PUBLISHED_BUCKET'], cloud.image_key(job))
        return _webp(None, store.DATA / 'images' / (job + '.png'))
    return cached_image(request, 'webp-v1/' + job, load)
