# Contributing

## Run the offline suite

From the repository root, on Python 3.9 or newer:

```sh
python -B -m unittest discover -s tests -v
git diff --check
```

Use `py -3` on Windows or `python3` on macOS and Linux if `python` isn't available. Prefer a maintained Python release for normal use; the 3.9 CI jobs check compatibility. The CI matrix configures the same suite on Linux and Windows (3.9 and 3.13), Intel macOS (3.9.25), and Apple Silicon macOS (3.13). Check the run for your commit before treating a platform as verified. Checkout and Python setup may use GitHub's network; the Python test step rejects socket and subprocess calls. No package dependencies or GitHub token are needed for local tests.

## Keep changes reviewable

- Add a focused regression fixture for the behavior you change, using fictional repository names, synthetic GitHub responses and disposable project directories. Inject a fake client or source response; don't query GitHub, run a live install or bundle third-party instructions in tests.
- Keep finding, selecting, reviewing, packaging and installing separate. Preserve exact-source and license review, explicit approval, no overwrites, and project-local writes. Treat partial results as incomplete, not empty or approved.
- For an intended filesystem change, test both success and the refusal path. Record the operating system and Python version used, and list any unrun checks. On Windows, an unavailable symlink privilege can skip a link-specific test; don't remove that check just to get a green run.
- In the pull request, state the change in behavior, how you verified it, and any compatibility impact. If changing a CI action pin, match the full commit to an official release and recheck the matrix. For sensitive issues, follow the [security policy](SECURITY.md).
