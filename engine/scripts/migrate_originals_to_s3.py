"""Copia os originais da pasta local para o S3 e confere o SHA-256 relendo do bucket. Não apaga nada.

Uso (na raiz do projeto): python -m scripts.migrate_originals_to_s3
"""
from lcb.config import Settings, load_env_files
from lcb.storage.objects import LocalObjectStore, S3ObjectStore, sha256_hex


def main() -> int:
    load_env_files()
    s = Settings.from_env()
    local, s3 = LocalObjectStore(s.local_dir), S3ObjectStore(s.s3_bucket, s.s3_region)
    failed = total = 0
    for path in sorted((local.root / "originals").rglob("*")):
        if not path.is_file() or path.suffix == ".tmp":
            continue
        total += 1
        key = path.relative_to(local.root).as_posix()
        data = path.read_bytes()
        if sha256_hex(data) != path.name:
            print(f"[FALHA] original local adulterado: {key}")
            failed += 1
            continue
        s3.put(key, data, "application/pdf")
        if sha256_hex(s3.get(key)) != path.name:
            print(f"[FALHA] hash diferente no S3: {key}")
            failed += 1
    print(f"{total - failed}/{total} originais conferidos no S3")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
