import hashlib
import json
import sys

from qcloud_cos import CosConfig, CosS3Client


def main():
    mode, bucket, key = sys.argv[1:]
    with open("/cos.json") as stream:
        auth = json.load(stream)
    client = CosS3Client(CosConfig(
        Region="eu-frankfurt", SecretId=auth["SecretId"], SecretKey=auth["SecretKey"],
        Scheme="https", Timeout=60, AllowRedirects=False, VerifySSL=True,
    ))
    args = dict(Bucket=bucket, Key=key)
    if mode == "put":
        payload = sys.stdin.buffer.read()
        client.put_object(**args, Body=payload, EnableMD5=True)
    body = client.get_object(**args)["Body"].get_raw_stream()
    digest = hashlib.sha256()
    while block := body.read(1024 * 1024):
        if mode == "get":
            sys.stdout.buffer.write(block)
        digest.update(block)
    if mode == "put" and hashlib.sha256(payload).digest() != digest.digest():
        raise ValueError("回读不一致")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(type(error).__name__, file=sys.stderr)
        sys.exit(1)
