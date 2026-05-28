#!/usr/bin/env python3
"""Build a raw/sparse SD-card image from an Allwinner/PhoenixSuite Android firmware.

This is for analysis/recovery on Allwinner/PhoenixSuite Android images such as Orange Pi Zero 2W / H618 boards.
It does NOT write to a physical disk. Output is a regular sparse file.
"""
from __future__ import annotations

import argparse
import binascii
import configparser
import os
import shutil
import struct
import subprocess
import tempfile
import uuid
from pathlib import Path

SECTOR = 512
ROOT = Path(__file__).resolve().parents[1]
SUNXI_FW = ROOT / "tools" / "sunxi-fw" / "sunxi-fw"

BOOT_WRITES = [
    # name in firmware, LBA from cardscript.fex
    ("wty:boot0_sdcard.fex", 16),
    ("wty:boot_package.fex", 32800),
]

DOWNLOAD_ALIASES = {
    # sys_partition downloadfile -> wty image part name
    "boot-resource.fex": "wty:boot-resource.fex",
    "env.fex": "wty:env.fex",
    "boot.fex": "wty:boot.fex",
    "vendor_boot.fex": "wty:vendor_boot.fex",
    "super.fex": "wty:super.fex",
    "misc.fex": "wty:misc.fex",
    "vbmeta.fex": "wty:vbmeta.fex",
    "vbmeta_system.fex": "wty:vbmeta_system.fex",
    "vbmeta_vendor.fex": "wty:vbmeta_vendor.fex",
    "dtbo.fex": "wty:dtbo.fex",
}


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def extract_part(fw_img: Path, part_name: str, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    run([str(SUNXI_FW), "extract", "-n", part_name, "-o", str(out), str(fw_img)])
    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError(f"Extraction failed/empty for {part_name} -> {out}")
    return out


def extract_tar_if_needed(input_path: Path, work: Path) -> Path:
    if input_path.suffixes[-2:] == [".tar", ".gz"] or input_path.name.endswith(".tgz"):
        run(["tar", "-xzf", str(input_path), "-C", str(work)])
        imgs = sorted(work.glob("*.img"))
        if not imgs:
            imgs = sorted(work.rglob("*.img"))
        if not imgs:
            raise RuntimeError(f"No .img found inside {input_path}")
        return imgs[0]
    return input_path


def parse_gpt(gpt_blob: bytes):
    if gpt_blob[510:512] != b"\x55\xaa":
        raise RuntimeError("GPT blob has no protective MBR signature")
    header = bytearray(gpt_blob[SECTOR:SECTOR + 92])
    if header[:8] != b"EFI PART":
        raise RuntimeError("GPT blob has no EFI PART header at LBA1")
    cur_lba, backup_lba, first_usable, last_usable = struct.unpack_from("<QQQQ", header, 24)
    entries_lba, num_entries, entry_size, entries_crc = struct.unpack_from("<QIII", header, 72)
    entries_off = entries_lba * SECTOR
    entries_len = num_entries * entry_size
    entries = gpt_blob[entries_off:entries_off + entries_len]
    parts = []
    for i in range(num_entries):
        ent = entries[i * entry_size:(i + 1) * entry_size]
        if ent[:16] == b"\0" * 16:
            continue
        first, last, attrs = struct.unpack_from("<QQQ", ent, 32)
        name = ent[56:128].decode("utf-16le", "ignore").rstrip("\0")
        parts.append({"index": i + 1, "name": name, "first": first, "last": last, "attrs": attrs})
    return {
        "mbr": gpt_blob[:SECTOR],
        "header": bytes(header),
        "entries": entries,
        "cur_lba": cur_lba,
        "backup_lba": backup_lba,
        "first_usable": first_usable,
        "last_usable": last_usable,
        "entries_lba": entries_lba,
        "num_entries": num_entries,
        "entry_size": entry_size,
        "entries_crc": entries_crc,
        "parts": parts,
    }


def build_backup_header(primary_header: bytes, entries: bytes, backup_lba: int, entries_lba_backup: int) -> bytes:
    h = bytearray(primary_header)
    # current_lba <- backup_lba; backup_lba <- 1; partition entries lba <- backup entries
    struct.pack_into("<Q", h, 24, backup_lba)
    struct.pack_into("<Q", h, 32, 1)
    struct.pack_into("<Q", h, 72, entries_lba_backup)
    struct.pack_into("<I", h, 16, 0)
    hdr_size = struct.unpack_from("<I", h, 12)[0]
    crc = binascii.crc32(h[:hdr_size]) & 0xffffffff
    struct.pack_into("<I", h, 16, crc)
    return bytes(h[:SECTOR]).ljust(SECTOR, b"\0")


def parse_sys_partition(sys_partition_path: Path) -> dict[str, str]:
    text = sys_partition_path.read_text(encoding="utf-8", errors="ignore")
    current_name = None
    mapping = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line == "[partition]":
            current_name = None
            continue
        if "=" not in line:
            continue
        k, v = [x.strip() for x in line.split("=", 1)]
        v = v.strip().strip('"')
        if k == "name":
            current_name = v
        elif k == "downloadfile" and current_name:
            mapping[current_name] = v
    return mapping


def is_android_sparse(src: Path) -> bool:
    with src.open("rb") as f:
        return f.read(4) == b"\x3a\xff\x26\xed"


def write_android_sparse_at(outfh, src: Path, lba: int, max_sectors: int | None = None):
    """Expand an Android sparse image into the output file at LBA.

    PhoenixCard expands Android sparse payloads such as super.fex while writing.
    A raw dd-style SD builder must do the same; writing the sparse container bytes
    directly leaves liblp seeing magic 0xed26ff3a instead of valid super metadata.
    """
    outfh.seek(lba * SECTOR)
    with src.open("rb") as f:
        hdr = f.read(28)
        if len(hdr) != 28:
            raise RuntimeError(f"Sparse image too short: {src}")
        magic, major, minor, file_hdr_sz, chunk_hdr_sz, blk_sz, total_blks, total_chunks, checksum = struct.unpack("<IHHHHIIII", hdr)
        if magic != 0xed26ff3a:
            raise RuntimeError(f"Not an Android sparse image: {src}")
        if file_hdr_sz < 28 or chunk_hdr_sz < 12:
            raise RuntimeError(f"Unsupported sparse header sizes in {src}: file={file_hdr_sz}, chunk={chunk_hdr_sz}")
        if file_hdr_sz > 28:
            f.read(file_hdr_sz - 28)
        expanded_size = total_blks * blk_sz
        if max_sectors is not None and expanded_size > max_sectors * SECTOR:
            raise RuntimeError(f"{src.name} expands too large: {expanded_size} > {max_sectors * SECTOR}")
        written = 0
        for _ in range(total_chunks):
            ch = f.read(chunk_hdr_sz)
            if len(ch) != chunk_hdr_sz:
                raise RuntimeError(f"Truncated sparse chunk header in {src}")
            chunk_type, reserved, chunk_blks, total_sz = struct.unpack("<HHII", ch[:12])
            data_sz = total_sz - chunk_hdr_sz
            chunk_bytes = chunk_blks * blk_sz
            if chunk_type == 0xCAC1:  # raw
                if data_sz != chunk_bytes:
                    raise RuntimeError(f"Bad raw sparse chunk size in {src}: {data_sz} != {chunk_bytes}")
                remaining = data_sz
                while remaining:
                    data = f.read(min(8 * 1024 * 1024, remaining))
                    if not data:
                        raise RuntimeError(f"Truncated raw sparse chunk in {src}")
                    outfh.write(data)
                    remaining -= len(data)
            elif chunk_type == 0xCAC2:  # fill
                if data_sz != 4:
                    raise RuntimeError(f"Bad fill sparse chunk size in {src}: {data_sz}")
                fill = f.read(4)
                pattern = fill * (blk_sz // 4)
                remaining = chunk_bytes
                while remaining:
                    data = pattern[:min(len(pattern), remaining)]
                    outfh.write(data)
                    remaining -= len(data)
            elif chunk_type == 0xCAC3:  # don't care: leave hole/zeros
                if data_sz:
                    f.read(data_sz)
                outfh.seek(chunk_bytes, os.SEEK_CUR)
            elif chunk_type == 0xCAC4:  # crc32
                if data_sz:
                    f.read(data_sz)
            else:
                raise RuntimeError(f"Unsupported sparse chunk type 0x{chunk_type:04x} in {src}")
            written += chunk_bytes
        return expanded_size


def write_file_at(outfh, src: Path, lba: int, max_sectors: int | None = None):
    if is_android_sparse(src):
        return write_android_sparse_at(outfh, src, lba, max_sectors=max_sectors)
    size = src.stat().st_size
    if max_sectors is not None and size > max_sectors * SECTOR:
        raise RuntimeError(f"{src.name} too large: {size} > {max_sectors * SECTOR}")
    outfh.seek(lba * SECTOR)
    with src.open("rb") as f:
        shutil.copyfileobj(f, outfh, length=8 * 1024 * 1024)
    return size



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("firmware", type=Path, help="PhoenixSuite .img or official .tar.gz containing it")
    ap.add_argument("output", type=Path, help="Output raw sparse SD image")
    ap.add_argument("--force", action="store_true", help="Overwrite output if it exists")
    args = ap.parse_args()

    if not SUNXI_FW.exists():
        raise SystemExit(f"Missing {SUNXI_FW}; build sunxi-fw first")
    if args.output.exists() and not args.force:
        raise SystemExit(f"Refusing to overwrite {args.output}; pass --force")

    with tempfile.TemporaryDirectory(prefix="opi2w-android-build-") as td:
        work = Path(td)
        fw_img = extract_tar_if_needed(args.firmware.resolve(), work)
        parts_dir = work / "parts"

        sys_partition = extract_part(fw_img, "wty:sys_partition.fex", parts_dir / "sys_partition.fex")
        gpt_blob_path = extract_part(fw_img, "wty:sunxi_gpt.fex", parts_dir / "sunxi_gpt.fex")
        gpt = parse_gpt(gpt_blob_path.read_bytes())
        download_by_partition = parse_sys_partition(sys_partition)

        total_sectors = gpt["backup_lba"] + 1
        backup_entries_sectors = (len(gpt["entries"]) + SECTOR - 1) // SECTOR
        backup_entries_lba = gpt["backup_lba"] - backup_entries_sectors
        backup_header = build_backup_header(gpt["header"], gpt["entries"], gpt["backup_lba"], backup_entries_lba)

        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.output.exists():
            args.output.unlink()

        written = []
        with args.output.open("w+b") as out:
            # Sparse size to official 8GB layout from GPT.
            out.truncate(total_sectors * SECTOR)

            # Protective MBR + primary GPT header + entries from firmware.
            out.seek(0)
            out.write(gpt["mbr"])
            out.seek(SECTOR)
            out.write(gpt["header"][:SECTOR].ljust(SECTOR, b"\0"))
            out.seek(gpt["entries_lba"] * SECTOR)
            out.write(gpt["entries"])

            # Backup GPT entries + header.
            out.seek(backup_entries_lba * SECTOR)
            out.write(gpt["entries"])
            out.seek(gpt["backup_lba"] * SECTOR)
            out.write(backup_header)

            # Allwinner pre-partition boot areas.
            for name, lba in BOOT_WRITES:
                fname = name.split(":", 1)[1]
                src = extract_part(fw_img, name, parts_dir / fname)
                size = write_file_at(out, src, lba)
                written.append((fname, lba, size))

            # Android partition payloads by GPT partition name.
            for part in gpt["parts"]:
                dl = download_by_partition.get(part["name"])
                if not dl:
                    continue
                wty_name = DOWNLOAD_ALIASES.get(dl)
                if not wty_name:
                    raise RuntimeError(f"No alias for downloadfile {dl} partition {part['name']}")
                src = extract_part(fw_img, wty_name, parts_dir / dl)
                max_sectors = part["last"] - part["first"] + 1
                size = write_file_at(out, src, part["first"], max_sectors=max_sectors)
                written.append((part["name"] + ":" + dl, part["first"], size))


        print(f"Built: {args.output}")
        print(f"Virtual size: {total_sectors * SECTOR} bytes ({total_sectors} sectors)")
        print("Wrote:")
        for name, lba, size in written:
            print(f"  LBA {lba:>8}: {name} ({size} bytes)")
        print("\nTo burn later, use a whole disk device only, e.g. /dev/rdiskN, after verifying diskutil list.")
        print(f"Example: sudo dd if={args.output} of=/dev/rdiskN bs=4m conv=sync")


if __name__ == "__main__":
    main()
