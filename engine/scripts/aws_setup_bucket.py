"""Cria o bucket S3 dos originais (uma vez, com uma credencial de setup).

Uso:
    python scripts/aws_setup_bucket.py --profile lcb-setup [--env dev] [--region sa-east-1]
        [--retention-days 1] [--dry-run]

O que é criado:
- bucket `lcb-originals-<env>-<account_id>` na região escolhida;
- Object Lock ligado (liga também o versionamento) com retenção padrão GOVERNANCE;
- bloqueio total de acesso público e ACLs desativadas (BucketOwnerEnforced);
- criptografia padrão SSE-S3;
- política do bucket que recusa conexões sem TLS.

Gera também `scripts/out/lcb-app-policy-<env>.json`: a política IAM mínima do app
(ler/gravar originais, sem apagar). Não cria usuários nem chaves de acesso.
Idempotente: se o bucket já existe na sua conta, só reaplica as configurações.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def app_policy(bucket: str) -> dict:
    return {
        "Version": "2012-10-17",
        "Statement": [
            {"Sid": "ListBucketForExistsChecks", "Effect": "Allow",
             "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
             "Resource": f"arn:aws:s3:::{bucket}"},
            {"Sid": "ReadWriteOriginalsNoDelete", "Effect": "Allow",
             "Action": ["s3:GetObject", "s3:PutObject"],
             "Resource": f"arn:aws:s3:::{bucket}/originals/*"},
            {"Sid": "HealthcheckProbe", "Effect": "Allow",
             "Action": ["s3:GetObject", "s3:PutObject"],
             "Resource": f"arn:aws:s3:::{bucket}/healthcheck/*"},
        ],
    }


def bucket_policy(bucket: str) -> dict:
    return {
        "Version": "2012-10-17",
        "Statement": [{
            "Sid": "DenyInsecureTransport", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
            "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"],
            "Condition": {"Bool": {"aws:SecureTransport": "false"}},
        }],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--env", default="dev")
    ap.add_argument("--region", default="sa-east-1")
    ap.add_argument("--retention-days", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    import boto3
    from botocore.exceptions import ClientError

    session = boto3.Session(profile_name=a.profile, region_name=a.region)
    account = session.client("sts").get_caller_identity()["Account"]
    bucket = f"lcb-originals-{a.env}-{account}"
    print(f"conta={account} região={a.region} bucket={bucket} retenção={a.retention_days}d GOVERNANCE")

    out = Path(__file__).parent / "out"
    out.mkdir(exist_ok=True)
    policy_file = out / f"lcb-app-policy-{a.env}.json"
    policy_file.write_text(json.dumps(app_policy(bucket), indent=2), encoding="utf-8")
    print(f"política do app gravada em {policy_file}")
    if a.dry_run:
        print("dry-run: nada foi criado na AWS")
        return 0

    s3 = session.client("s3")
    try:
        # em us-east-1 a API recusa CreateBucketConfiguration; nas demais regiões ele é obrigatório
        location = {} if a.region == "us-east-1" else {
            "CreateBucketConfiguration": {"LocationConstraint": a.region}}
        s3.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True,
                         ObjectOwnership="BucketOwnerEnforced", **location)
        print("bucket criado")
    except ClientError as e:
        if e.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
            raise
        print("bucket já existia na sua conta; reaplicando configurações")

    s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True,
        "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    s3.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration={
        "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]})
    s3.put_object_lock_configuration(Bucket=bucket, ObjectLockConfiguration={
        "ObjectLockEnabled": "Enabled",
        "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Days": a.retention_days}}})
    s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(bucket_policy(bucket)))

    versioning = s3.get_bucket_versioning(Bucket=bucket).get("Status")
    lock = s3.get_object_lock_configuration(Bucket=bucket)["ObjectLockConfiguration"]
    print(f"versionamento={versioning} object_lock={lock}")
    print()
    print("Para o .env:")
    print("LCB_OBJECTS=s3")
    print(f"AWS_PROFILE={a.profile}")
    print(f"S3_BUCKET={bucket}")
    print(f"S3_REGION={a.region}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
