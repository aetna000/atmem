# AtBot

AtBot is an optional helper for [AtMem](https://github.com/aetna000/atmem). It uses a model to suggest what to remember,
find people and things and how they relate, widen a search, and rank the results. AtMem checks each suggestion and decides
what is stored.

It works with models on your computer and with hosted providers. You choose the provider, and nothing is sent to a hosted
one until you do.

```bash
python -m pip install "atmem[atbot]"
atmem atbot setup
```

The package on PyPI is `atmem-atbot`. It installs the `atbot` command:

```bash
python -m pip install atmem-atbot==0.1.3
atbot --version
```

You use AtBot through AtMem: its command line, MCP server or dashboard. AtBot 0.1.3 works with AtMem 2.9.4b2. It can also
review actions, check quoted sources, and call a command you provide.

## Companion development

During joint development, install both packages editable:

```bash
python -m pip install -e ".[dev]" -e ../..
```

Start the headless local companion:

```bash
atbot serve
```

Then open the AtMem dashboard. AtMem discovers the companion and uses it for
searching, extracting and ranking memory. If AtBot is not running, AtMem continues without it.

Run the suites from the AtMem repository root:

```bash
python -m pytest -q
python -m pytest -q packages/atbot/tests
```

See the current [architecture](docs/architecture.md) and repository
[implementation status](../../docs/current-status.md). Maintainers publish this
distribution through AtMem's
[AtBot release procedure](https://github.com/aetna000/atmem/blob/main/docs/atbot-release.md).

## License

AtBot is licensed under the [Apache License 2.0](LICENSE). It permits
commercial and internal enterprise use, modification, and distribution,
subject to the license terms. Apache-2.0 also provides an explicit contributor
patent grant and does not require an organization to publish private changes
merely because it runs the software as a service.
