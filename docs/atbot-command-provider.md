# User-powered AtBot command provider

AtBot can run your own model or CLI through a wrapper command that you supply. AtBot sends the wrapper one JSON
request on stdin, and the wrapper returns one JSON object on stdout. The wrapper handles the command syntax and
login of the CLI it calls, such as Codex or Claude. AtMem does not include or test wrappers for them.

AtBot is optional. Install it with `atmem[atbot]`.

A provider configuration selects the command like this:

```json
{
  "name": "user-cli",
  "kind": "command",
  "model": "user-selected-model",
  "command": ["/absolute/path/to/trusted-wrapper"],
  "egress_class": "remote",
  "timeout_seconds": 60
}
```

Use `remote` when the wrapper or the CLI behind it sends data to a hosted model, even if you pay for that model
yourself. AtBot's permission for remote use and its sensitivity checks then apply. Use `local` only when both the
wrapper and the model run on your computer. You set this value, and AtBot relies on it: it cannot sandbox a
program or check where it sends data.

The request contains the format `atbot-command-request-v1`, system, prompt, schema and model. The prompt is passed
as data and never becomes part of a command line. The process runs in a temporary directory. A request can be up to
256 KiB and the output up to 1 MiB. You can set a time limit of up to 300 seconds. Error output from the command is
not copied into results.

On macOS and Linux, AtBot stops the whole process group when the command finishes or fails. On Windows it stops only
the process it started, so your wrapper must stop any child processes itself.

The process inherits your environment so that your CLI login and model settings work. Configure only commands you
trust. The wrapper must enforce its own tool and network restrictions. AtBot checks every proposal that comes back,
and AtMem decides what is stored or changed.

The availability check confirms that the program exists. It does not check your login or call the model.

## Configure from AtMem CLI

```sh
atmem atbot configure --provider user-cli --model user-selected-model \
  --command-json '["/absolute/path/to/trusted-wrapper"]' --command-egress remote
```

`--command-egress` defaults to `remote`, because a CLI started on your computer can still send data to a hosted
provider. Use `--command-egress local` only for a model that runs locally. Only you can read the configuration
files. Log in through your CLI or environment variables, and never put secrets in command arguments.
