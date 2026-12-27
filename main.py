"""Jembatan sandbox untuk entry Meridian FX Mean Reversion.

Sandbox make.fun hanya menjalankan berkas ini, sedangkan bot forex
yang sesungguhnya hidup sebagai proses terpisah di python/bot.py.
Tugas modul ini sempit dan disengaja: memindahkan tanda terima
pengikatan PREDICTED.json ke direktori keluaran sandbox, supaya
penilai dapat membaca identitas agent yang sudah terdaftar.
"""

import json, os, shutil, sys
from pathlib import Path

RECEIPT_NAME = "PREDICTED.json"
FALLBACK_RECEIPT = Path("/bot") / RECEIPT_NAME
DEFAULT_OUTPUT = Path("/output")


def locate_bind_receipt() -> Path | None:
    """Cari tanda terima di samping berkas ini, lalu di /bot."""
    beside_this_file = Path(__file__).resolve().parent / RECEIPT_NAME
    for candidate in (beside_this_file, FALLBACK_RECEIPT):
        if candidate.is_file():
            return candidate
    return None


def publish_receipt(source: Path) -> Path:
    """Salin tanda terima ke OUTPUT_DIR (atau /output) apa adanya."""
    destination_dir = Path(os.environ.get("OUTPUT_DIR") or DEFAULT_OUTPUT)
    destination_dir.mkdir(parents=True, exist_ok=True)
    published = destination_dir / RECEIPT_NAME
    shutil.copyfile(source, published)
    return published


def stage_receipt_for_sandbox() -> int:
    receipt = locate_bind_receipt()
    if receipt is None:
        print(f"tanda terima {RECEIPT_NAME} tidak ditemukan", file=sys.stderr)
        return 1
    try:
        json.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as problem:
        print(f"tanda terima {receipt} bukan JSON valid: {problem}", file=sys.stderr)
        return 1
    publish_receipt(receipt)
    return 0


if __name__ == "__main__":
    raise SystemExit(stage_receipt_for_sandbox())
