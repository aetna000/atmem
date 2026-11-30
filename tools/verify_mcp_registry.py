#!/usr/bin/env python3
"""Verify the exact public MCP Registry release, not just a successful upload."""
import argparse
import json
from pathlib import Path
import time
from urllib.parse import quote
from urllib.request import urlopen
from urllib.error import HTTPError


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--check-existing',action='store_true');args=parser.parse_args()
    manifest=json.loads((Path(__file__).resolve().parents[1]/'server.json').read_text())
    url='https://registry.modelcontextprotocol.io/v0.1/servers/'+quote(manifest['name'],safe='')+'/versions/'+quote(manifest['version'],safe='')
    for attempt in range(12):
        try:
            with urlopen(url,timeout=20) as response:payload=json.load(response)
            server=payload['server']
            assert server['name']==manifest['name'] and server['version']==manifest['version']
            assert server['repository']['url']==manifest['repository']['url']
            actual,=server['packages'];expected,=manifest['packages']
            for field in ['identifier','version','registryType','runtimeHint','transport','packageArguments']:
                assert actual[field]==expected[field],field
            assert payload['_meta']['io.modelcontextprotocol.registry/official']['status']=='active'
            if args.check_existing:
                print('exists=true');return
            print(json.dumps({'registry':url,'name':server['name'],'version':server['version'],'status':'active','launchConfigurationVerified':True}))
            return
        except HTTPError as error:
            if args.check_existing and error.code==404:
                print('exists=false');return
            if args.check_existing or attempt==11:raise
            time.sleep(5)
        except (OSError,ValueError,KeyError,AssertionError):
            if args.check_existing:raise
            if attempt==11:raise
            time.sleep(5)


if __name__=='__main__':main()
