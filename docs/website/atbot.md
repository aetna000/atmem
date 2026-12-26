# AtBot

AtBot is an optional helper. It uses a model to suggest what to remember and to rank what was found. AtMem checks each
suggestion and decides what is stored.

## Setup
```bash
python -m pip install "atmem[atbot]==2.9.4b2"
atmem atbot setup
atmem atbot --help
```

This installs AtBot 0.1.3. In `setup` you choose the model: one on your computer or a hosted provider. A hosted provider
receives the memory text it works on and may charge for it. A local model needs a download and enough memory on your
computer. Without AtBot, AtMem saves and searches memory by itself.

AtBot can also check whether a quoted source is still current. See the [evidence discovery guide](../evidence-discovery.md).

## When unavailable
AtMem continues without AtBot, with the same access rules. Run `atmem atbot doctor` to check the provider, the address
and the model.

## What affects quality and speed
The model you choose, the question and the amount of memory. See the [benchmarks](../benchmarks.md) for measured results.
