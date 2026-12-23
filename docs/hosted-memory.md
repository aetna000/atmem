# Memory on atmem.ai

By default the text of your memories stays on your computer. You can also keep a
workspace's memory on atmem.ai, to:

- use the same memory on every computer you connect;
- see, search, correct, forget and download it in your account.

## Turn it on

1. Update AtMem on each computer, then restart your agents:

   ```bash
   python -m pip install --upgrade atmem==2.9.1b12
   ```

2. Open <https://atmem.ai/account/#hosted-memory>, choose the workspace and select
   **Keep memory on atmem.ai**.

Agents notice within five minutes and send what they have. To do it at once:

```bash
atmem sync
```

On another computer, connect an agent to the same workspace from **Home**. Setup copies
the memories.

## How it works

- Each computer keeps its own encrypted copy and searches it there.
- Before a search, AtMem asks atmem.ai what changed. After a change, it sends that change.
- If atmem.ai cannot be reached, a computer uses its own copy and sends its changes later.
  An agent still needs to have checked its access with atmem.ai recently.
- When two computers correct the same memory, the latest correction to arrive is kept.
  Forgetting always wins.
- Syncing does not use your plan's agent requests.

Only memories are sent. Past chats and receipts stay on your computer.

## Limits

| Plan | Memories on atmem.ai |
|---|---|
| Free | 500 |
| Starter | 10,000 |
| Pro | 100,000 |

The limit covers all your workspaces together. When it is reached, new memories stay on the
computer that saved them, and your agent tells you. Correcting and forgetting still work.
A memory longer than 12,000 characters stays on its computer.

## Privacy

The text is encrypted before it is stored. AtMem holds the key, so your account can show
the memories and send them to agents you allow. This is not end-to-end encryption.

**Turn off** erases the copy on atmem.ai and leaves the memories on your computers. See the
[privacy page](https://atmem.ai/account/privacy/#hosted-memory).
