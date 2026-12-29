"""백업 파일을 서버 밖(S3)에 두고 가져오기. deploy/backup.sh와 restore.sh가 CLI로 부른다.

자격 증명은 EC2 인스턴스 역할만 쓴다(키를 설정 파일에 두지 않는다). 버킷은 사용자가 만든다(deploy/README.md).
"""

from __future__ import annotations

from pathlib import Path


class OffsiteError(Exception):
    """사용자에게 보여 줄 한국어 메시지."""


def _split(uri: str) -> tuple[str, str]:
    if not uri.startswith("s3://"):
        raise OffsiteError(f"s3://버킷/경로 형식이 아닙니다: {uri}")
    bucket, _, key = uri[len("s3://"):].partition("/")
    if not bucket:
        raise OffsiteError("버킷 이름이 없습니다.")
    return bucket, key.strip("/")


def _client(region: str):  # noqa: ANN202
    import boto3

    return boto3.client("s3", region_name=region)


def upload(path: Path, base_uri: str, region: str) -> str:
    """base_uri 아래에 올리고, 올라간 크기가 같은지 확인한 뒤 전체 주소를 돌려준다."""
    from boto3.exceptions import S3UploadFailedError
    from botocore.exceptions import BotoCoreError, ClientError

    bucket, prefix = _split(base_uri)
    key = f"{prefix}/{path.name}" if prefix else path.name
    try:
        s3 = _client(region)
        s3.upload_file(str(path), bucket, key, ExtraArgs={"ServerSideEncryption": "AES256"})
        size = s3.head_object(Bucket=bucket, Key=key)["ContentLength"]
    except (BotoCoreError, ClientError, S3UploadFailedError) as e:
        raise OffsiteError(f"올리지 못했습니다: {e}") from e
    if size != path.stat().st_size:
        raise OffsiteError(f"올라간 크기가 다릅니다({size}).")
    return f"s3://{bucket}/{key}"


def download(uri: str, dest: Path, region: str) -> None:
    from botocore.exceptions import BotoCoreError, ClientError

    bucket, key = _split(uri)
    if not key:
        raise OffsiteError("파일 경로가 없습니다.")
    try:
        _client(region).download_file(bucket, key, str(dest))
    except (BotoCoreError, ClientError) as e:
        raise OffsiteError(f"받지 못했습니다: {e}") from e
