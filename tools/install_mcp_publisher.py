#!/usr/bin/env python3
"""Install the checksum-pinned official Linux publisher in a CI temporary directory."""
import argparse
import hashlib
import os
from pathlib import Path
import tarfile
import tempfile
from urllib.request import urlopen

VERSION = '1.8.21'
SHA256 = 'ca2e5b24e8fc2718be4bb58ab086b39b7d60c79840c24b2057bc3f36d6ab2a59'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path)
    args=parser.parse_args()
    args.destination.mkdir(parents=True,exist_ok=True)
    url=f'https://github.com/modelcontextprotocol/registry/releases/download/v{VERSION}/mcp-publisher_linux_amd64.tar.gz'
    with tempfile.TemporaryDirectory(dir=args.destination) as temporary:
        archive=Path(temporary)/'publisher.tar.gz'
        with urlopen(url,timeout=60) as response:
            body=response.read(32*1024*1024+1)
        if len(body)>32*1024*1024 or hashlib.sha256(body).hexdigest()!=SHA256:
            raise RuntimeError('official publisher checksum or size mismatch')
        archive.write_bytes(body)
        with tarfile.open(archive) as source:
            member=source.getmember('mcp-publisher')
            if not member.isfile():raise RuntimeError('publisher must be a regular file')
            stream=source.extractfile(member)
            target=args.destination/'mcp-publisher'
            target.write_bytes(stream.read())
            os.chmod(target,0o700)
    print(target)


if __name__=='__main__':main()
