# Contributing to AtMem

Thanks for helping. AtMem does three jobs: better recall, stopping poisoned
memory, and keeping every agent under your control. Changes that make one of
those better are the most welcome.

## Report a bug or ask for a feature

Open an [issue](https://github.com/aetna000/atmem/issues/new/choose) and pick
the bug or feature template. For a security problem, don't open an issue;
follow [SECURITY.md](SECURITY.md).

## Rust engine development

Starting with 2.9.6b2, implement new AtMem features in Rust under `native/src/`. The existing Python implementation is in maintenance mode. Use thin bindings to expose native functionality through the Python SDK, CLI, MCP and existing integrations. Preserve the stable interfaces and the existing Home format when porting a feature.

Install the Rust toolchain for your build machine before an editable install. Run `cargo fmt --check --manifest-path native/Cargo.toml`, rebuild with `python -m pip install -e .`, then run `python -m pytest -q tests/broker`. Published platform wheels include the compiled engine. The release checks exercise the installed wheels on Windows, Linux and macOS.

## Set up

```bash
git clone https://github.com/aetna000/atmem.git
cd atmem
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -e '.[dev]'
python -m pytest -q
```

AtMem supports Python 3.10 to 3.15 on macOS, Linux and Windows. Some tests
need optional extras; install them with
`python -m pip install -e '.[dev,code,encrypted,post-quantum,context-retrieval]'`.

## Make a change

1. Branch from `main`.
2. Keep the change focused on one thing.
3. Add or update tests. New behaviour needs a test that fails without it.
4. Run `python -m pytest -q` and make sure it passes.
5. Update the docs if users will notice the change, and add a line to the
   next release notes in `docs/releases/`.
6. Open a pull request and fill in the template.

Larger features follow the spec-driven workflow in
[docs/spec-kit.md](docs/spec-kit.md). Open an issue first so we can agree on
the approach.

## Ground rules

- Don't add required dependencies without asking in an issue first. Most new
  packages belong in an optional extra.
- Code must work on macOS, Linux and Windows.
- Use synthetic data in tests and examples, never real personal data.
- Never commit keys, tokens or credentials.

By contributing, you agree that your contributions are licensed under the
[Apache License 2.0](LICENSE), and you agree to follow our
[Code of Conduct](CODE_OF_CONDUCT.md).
