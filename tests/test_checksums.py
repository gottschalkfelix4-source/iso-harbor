from pathlib import Path

from app.checksums import parse_checksum, sha256_file

HASH = "a" * 64
OTHER = "b" * 64


def test_gnu_format():
    text = f"{HASH} *debian-13.8.0-amd64-netinst.iso\n{OTHER}  SHA256SUMS\n"
    assert parse_checksum(text, "debian-13.8.0-amd64-netinst.iso") == HASH
    assert parse_checksum(text, "./debian-13.8.0-amd64-netinst.iso") == HASH
    assert parse_checksum(text, "missing.iso") is None


def test_bsd_format():
    text = (
        "untrusted comment: verify with openbsd-80-base.pub\n"
        "RWSMSt0erHTctebQBysAd716ujOWFlYKNvttQUpS82PPBqdQYcjHIZWL8Ms3RGpHy10SACFHdtSJMQdaiaL+T4VJGzCGsnvxVA8=\n"
        f"SHA256 (BOOTX64.EFI) = {OTHER}\n"
        f"SHA256 (install80.iso) = {HASH}\n"
    )
    assert parse_checksum(text, "install80.iso") == HASH
    assert parse_checksum(text, "BOOTX64.EFI") == OTHER


def test_almalinux_clearsigned():
    text = (
        "-----BEGIN PGP SIGNED MESSAGE-----\n"
        "Hash: SHA256\n\n"
        "# AlmaLinux-9.9-x86_64-minimal.iso: 123 bytes\n"
        f"SHA256 (AlmaLinux-9.9-x86_64-minimal.iso) = {HASH}\n"
        f"SHA256 (AlmaLinux-9-latest-x86_64-minimal.iso) = {OTHER}\n"
    )
    assert parse_checksum(text, "AlmaLinux-9.9-x86_64-minimal.iso") == HASH


def test_single_hash_file():
    assert parse_checksum(HASH + "\n", "whatever.iso") == HASH


def test_qubes_digests_choose_sha256():
    text = f"{HASH} *Qubes-R4.3.2-x86_64.iso\n{'c' * 128} *Qubes-R4.3.2-x86_64.iso\n"
    assert parse_checksum(text, "Qubes-R4.3.2-x86_64.iso") == HASH


def test_multiple_hashes_without_filename_are_ambiguous():
    text = f"{HASH}\n{OTHER}\n"
    assert parse_checksum(text, "unknown.iso") is None


def test_sha256_file(tmp_path: Path):
    target = tmp_path / "payload.bin"
    target.write_bytes(b"ISO Harbor\n")
    assert sha256_file(target) == "906079ef98c3828cd2507c9587e04ed37c5200c76af904f7a81ee13b27d20a98"
