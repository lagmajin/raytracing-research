# Render queue job timeouts

Each render job can set an optional `timeout_seconds` value in the manifest:

```json
{
  "id": "slow-preview",
  "backend": "dxr",
  "scene": "scenes/cornell.rt",
  "output": "out/queue/slow-preview.pfm",
  "spp": 64,
  "seed": 5100,
  "depth": 6,
  "timeout_seconds": 1200
}
```

The value must be a positive finite number of seconds. Omitting it keeps the existing behavior with no timeout. A job that exceeds its limit gets `timed_out` status, the elapsed time and captured log tails in the atomic report, and makes the queue return a nonzero exit code. Unless `--stop-on-error` is set, later jobs still run.

On Windows the queue calls the system `taskkill /T /F` for the timed-out renderer so its child process tree is stopped too. On POSIX it starts the renderer in a new process group and sends the kill signal to that group. The timeout does not delete partially written outputs. A later `--resume` refuses those outputs for inspection, matching the queue's existing no-overwrite rule.

Run the isolated timeout check with:

```powershell
python tests/render_queue_timeout_cli.py
```

The test uses a short successful fake render and a timed-out fake render that starts a child process and leaves a partial output. It checks that a following job still completes, the child process does not survive, and resume rejects the partial file.
