# Hermes

One command installs AtMem's memory provider for Hermes, creates its scoped connection, saves your previous
provider, lists your existing `MEMORY.md` and `USER.md` files and checks the result.

By default Hermes gets its own memory and starts in shadow mode:

```sh
atmem install hermes --yes
```

In shadow mode AtMem records what it would capture and which context it withheld. It adds nothing to the model's
context. To use shared memory from the start, activate it and check it with a real turn:

```sh
atmem install hermes --memory shared --activate --verify-turn --yes
```

`--memory isolated` is the default. `--memory shared` joins your main memory, and Hermes keeps its own agent ID in
sessions and records. To change between isolated and shared memory later, restore Hermes first. AtMem refuses to
switch a live connection because that could expose memories or leave them behind.

Your Hermes memory files are not changed. AtMem copies supported content into proposals and holds them until you
review them.

Inspect or undo the setup:

```sh
atmem hermes status
atmem restore hermes --yes
```

Restore turns off the connection and brings back the provider you had before. AtMem keeps an encrypted,
hash-checked backup of your earlier Hermes configuration. If you have edited the configuration since, restore
refuses to overwrite your edits. Hermes files, AtMem memories, proposals and evidence all stay in place.

`--verify-turn` saves a random temporary fact, asks Hermes a question that needs it, checks that all five events of
the run were recorded, and then forgets the fact.

The installer starts or restarts only AtMem's own dashboard service, on its recorded port. If a Hermes TUI is
already open, close it and open it again. With `--verify-turn`, setup starts a fresh Hermes process for you.

## Platforms

The installer runs on macOS and Linux, including WSL. The full setup with Hermes is tested on macOS and has not been
tested on Linux or WSL. On native Windows the installer stops with an error; the rest of AtMem works there.
