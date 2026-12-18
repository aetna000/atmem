# Security policy

## Supported versions

Security fixes go into the latest AtMem release. Upgrade with:

```bash
python -m pip install --upgrade atmem
```

| Version | Supported |
|---|---|
| 2.8.x | Yes |
| 2.7.x | Until 2.9.0 ships |
| Older | No |

## Report a vulnerability

Please don't open a public issue for a security problem.

Report it privately through GitHub:
[Report a vulnerability](https://github.com/aetna000/atmem/security/advisories/new).
You can also email **hello@atmem.ai** with "Security" in the subject.

Include what you found, how to reproduce it, the AtMem version and your
operating system. If you have a proof of concept, attach it.

## What happens next

- We confirm we got your report within 3 business days.
- We tell you whether we can reproduce it and how serious we think it is
  within 10 business days.
- We fix it, release a patched version and publish an advisory. We credit you
  unless you ask us not to.

Please give us a reasonable time to fix the issue before you disclose it
publicly.

## In scope

The `atmem` Python package, the `openclaw-memory-atmem` npm bridge, the
`atmem-atbot` companion and the Claude Code plugin in this repository. For
the hosted service at atmem.ai, use the same channels.
