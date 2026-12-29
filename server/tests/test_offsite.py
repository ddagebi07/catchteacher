"""서버 밖 백업(app/offsite.py). 실제 S3가 아니라 가짜 클라이언트로 확인한다."""

import pytest
from botocore.exceptions import ClientError

from app import cli, offsite


class FakeS3:
    def __init__(self):
        self.files, self.extra, self.fail, self.truncate = {}, None, False, False

    def upload_file(self, path, bucket, key, ExtraArgs):  # noqa: N803
        if self.fail:
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "PutObject")
        data = open(path, "rb").read()
        self.files[(bucket, key)] = data[:-1] if self.truncate else data
        self.extra = ExtraArgs

    def head_object(self, Bucket, Key):  # noqa: N803
        return {"ContentLength": len(self.files[(Bucket, Key)])}

    def download_file(self, bucket, key, dest):
        if (bucket, key) not in self.files:
            raise ClientError({"Error": {"Code": "404", "Message": "no"}}, "GetObject")
        open(dest, "wb").write(self.files[(bucket, key)])


@pytest.fixture
def s3(monkeypatch, settings):
    fake = FakeS3()
    monkeypatch.setattr(offsite, "_client", lambda _region: fake)
    return fake


def test_upload_then_download_round_trip(s3, tmp_path):
    src, back = tmp_path / "a.db.gz", tmp_path / "b.db.gz"
    src.write_bytes(b"backup")
    assert cli.main(["offsite", "upload", str(src), "s3://bucket/teachercall/"]) == 0
    assert s3.extra == {"ServerSideEncryption": "AES256"} and ("bucket", "teachercall/a.db.gz") in s3.files
    assert cli.main(["offsite", "download", "s3://bucket/teachercall/a.db.gz", str(back)]) == 0
    assert back.read_bytes() == b"backup"


def test_failures_return_nonzero(s3, tmp_path, capsys):
    src = tmp_path / "a.db.gz"
    src.write_bytes(b"backup")
    s3.truncate = True
    assert cli.main(["offsite", "upload", str(src), "s3://bucket"]) == 1
    s3.fail = True
    assert cli.main(["offsite", "upload", str(src), "s3://bucket"]) == 1
    assert cli.main(["offsite", "upload", str(src), "bucket"]) == 1
    assert cli.main(["offsite", "download", "s3://bucket/none", str(tmp_path / "x")]) == 1
    assert "실패" in capsys.readouterr().err
