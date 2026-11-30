"""Fetch the two frozen pilot recordings out of their Zenodo ZIPs by HTTP range.

Only the named direct-input members are transferred (about 20 MB each); the
archives are about 450 MB of mostly microphone audio. Each member must match its
frozen size, CRC-32 and SHA-256. The whole-archive MD5 is therefore not checked.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import time
import urllib.request
import zipfile

LOCK = Path(__file__).with_name("stimuli.json")
PREFIX = "https://zenodo.org/api/records/14963133/files/"


class RangeFile(io.RawIOBase):
    def __init__(self, url, size, deadline):
        self.url, self.size, self.deadline, self.position = url, size, deadline, 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = offset + (0, self.position, self.size)[whence]
        return self.position

    def readinto(self, buffer):
        length = min(len(buffer), self.size - self.position)
        if length <= 0:
            return 0
        if time.monotonic() >= self.deadline:
            raise TimeoutError("stimulus acquisition deadline")
        last = self.position + length - 1
        request = urllib.request.Request(self.url, headers={
            "Range": f"bytes={self.position}-{last}", "Accept-Encoding": "identity",
            "User-Agent": "ToneScope-public-regression/1"})
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status != 206 or response.headers.get("Content-Range") != f"bytes {self.position}-{last}/{self.size}":
                raise ValueError("server did not honor the byte range")
            data = response.read(length + 1)
        if len(data) != length:
            raise ValueError("truncated range response")
        buffer[:length] = data
        self.position += length
        return length


def verify(data, record):
    if len(data) != record["bytes"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError(f"Recording differs from the stimulus lock: {record['member']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="Directory for the verified recordings")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 900
    for record in json.loads(LOCK.read_text(encoding="utf-8"))["records"]:
        target = args.output / record["file"]
        if target.exists():
            verify(target.read_bytes(), record)
            print(f"verified cache {target}")
            continue
        if not record["archive_url"].startswith(PREFIX) or record["bytes"] > 100_000_000:
            raise ValueError("unexpected stimulus origin or size")
        remote = RangeFile(record["archive_url"], record["archive_bytes"], deadline)
        with zipfile.ZipFile(io.BufferedReader(remote, 4 << 20)) as archive:
            info = archive.getinfo(record["member"])
            if info.file_size != record["bytes"] or f"{info.CRC:08x}" != record["crc32"]:
                raise ValueError("member metadata differs from the stimulus lock")
            data = archive.read(info)
        verify(data, record)
        with target.open("xb") as stream:
            stream.write(data)
        print(f"downloaded and verified {target}")


if __name__ == "__main__":
    main()
