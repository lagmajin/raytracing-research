# Contributing

Start with the [CPU build](README.md#quick-start) or [three-engine benchmark](docs/parity.md). Hardware-specific changes are welcome even if you only have one backend. Say which paths you could not run.

## Report a discrepancy

Open an issue with the revision, OS, compiler, GPU and driver, exact command, expected and observed results, and the smallest redistributable scene that triggers the problem. For third-party scenes, link to the source and include a checksum instead of uploading assets. Remove personal paths and credentials from logs.

## Submit a change

1. Keep the patch focused. Put an approximate estimator behind an explicit option until its error and cost have been measured.
2. Run the focused tests from the README. For shader changes, distinguish shader compilation from a hardware run.
3. For a speed claim, give the baseline and new timings, sample counts, seeds, image metric, and whether you timed setup, copies or denoising. Include regressions. Avoid using a GPU dispatch time as a substitute for user wait time.
4. Open a pull request with reproduction steps and the rights to any included material. Original code contributions are under [MIT-0](LICENSE). Artwork has [separate terms](docs/gallery/README.md).
