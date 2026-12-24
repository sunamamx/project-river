"""Batch ingest local PDF / Word (.docx) / Markdown / TXT files into PG + Milvus.

Usage:
    python -m scripts.ingest_files <file_or_dir> --shop-id INTERNAL --doc-type company_policy
    python -m scripts.ingest_files data/company_kb --auto-classify
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.container import AppContainer
from app.services.ingest import ALLOWED_KB_DOC_TYPES, IngestService
from app.services.kb.parser import SUPPORTED_EXTENSIONS

# Optional folder-name convention when --auto-classify is enabled:
#   company_profile/ -> shop_id=GLOBAL,   doc_type=company_profile
#   company_policy/  -> shop_id=INTERNAL, doc_type=company_policy
#   campaign_plan/   -> shop_id=INTERNAL, doc_type=campaign_plan
#   staff_directory/ -> shop_id=INTERNAL, doc_type=staff_directory
AUTO_CLASSIFY_MAP: dict[str, tuple[str, str]] = {
    "company_profile": ("GLOBAL", "company_profile"),
    "company_policy": ("INTERNAL", "company_policy"),
    "campaign_plan": ("INTERNAL", "campaign_plan"),
    "staff_directory": ("INTERNAL", "staff_directory"),
    "policy": ("GLOBAL", "policy"),
    "logistics": ("GLOBAL", "logistics"),
    "faq": ("GLOBAL", "faq"),
}


def discover_files(target: Path) -> list[Path]:
    """Return sorted list of supported document files under target."""
    if target.is_file():
        if target.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported file extension: {target.suffix}")
        return [target]
    if target.is_dir():
        return sorted(
            p
            for p in target.rglob("*")
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        )
    raise FileNotFoundError(f"Path not found: {target}")


def resolve_classification(
    file_path: Path,
    default_shop_id: str,
    default_doc_type: str,
    auto_classify: bool,
) -> tuple[str, str]:
    """Infer (shop_id, doc_type) from parent folder name if --auto-classify is set."""
    if auto_classify:
        for parent in file_path.parents:
            key = parent.name.strip().lower()
            if key in AUTO_CLASSIFY_MAP:
                return AUTO_CLASSIFY_MAP[key]
    return default_shop_id, default_doc_type


async def ingest_path(
    target: Path,
    *,
    shop_id: str = "INTERNAL",
    doc_type: str = "company_policy",
    auto_classify: bool = False,
    force_sync: bool = False,
) -> dict[str, Any]:
    files = discover_files(target)
    if not files:
        return {"total": 0, "synced": 0, "skipped": 0, "failed": 0, "total_chars": 0, "results": []}

    settings = get_settings()
    container = AppContainer.from_settings(settings)
    try:
        await container.milvus.ensure_collections()
        service = IngestService(container)
        synced = 0
        skipped = 0
        failed = 0
        total_chars = 0
        total_chunks = 0
        results: list[dict[str, Any]] = []

        for file_path in files:
            resolved_shop, resolved_type = resolve_classification(
                file_path, shop_id, doc_type, auto_classify
            )
            raw_bytes = file_path.read_bytes()
            try:
                res = await service.ingest_kb_file(
                    file_name=file_path.name,
                    raw_bytes=raw_bytes,
                    shop_id=resolved_shop,
                    doc_type=resolved_type,
                    force_sync=force_sync,
                )
                total_chars += res.get("char_count", 0)
                total_chunks += res.get("chunk_count", 0)
                if res["status"] == "synced":
                    synced += 1
                elif res["status"] == "skipped":
                    skipped += 1
                else:
                    failed += 1
                results.append(res)
            except Exception as exc:
                failed += 1
                results.append(
                    {
                        "file_name": file_path.name,
                        "shop_id": resolved_shop,
                        "doc_type": resolved_type,
                        "status": "failed",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

        return {
            "total": len(files),
            "synced": synced,
            "skipped": skipped,
            "failed": failed,
            "total_chars": total_chars,
            "total_chunks": total_chunks,
            "results": results,
        }
    finally:
        await container.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Parse and ingest PDF/DOCX/MD/TXT files into PG + Milvus KB."
    )
    parser.add_argument("path", type=Path, help="Single file or directory path")
    parser.add_argument(
        "--shop-id",
        default="INTERNAL",
        help="Default shop_id (GLOBAL/INTERNAL/shop)",
    )
    parser.add_argument(
        "--doc-type",
        default="company_policy",
        choices=sorted(ALLOWED_KB_DOC_TYPES),
        help="Default doc_type",
    )
    parser.add_argument(
        "--auto-classify",
        action="store_true",
        help="Infer shop_id and doc_type from subfolder names (company_policy, etc.)",
    )
    parser.add_argument("--force", action="store_true", help="Force re-sync even if hash unchanged")
    args = parser.parse_args()

    summary = asyncio.run(
        ingest_path(
            args.path,
            shop_id=args.shop_id,
            doc_type=args.doc_type,
            auto_classify=args.auto_classify,
            force_sync=args.force,
        )
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["failed"] > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
