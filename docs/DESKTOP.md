# Phase 15 · Actvern desktop preview

The native launcher manages one disposable [Actvern Local](LOCAL_APP.md) process. Tk displays pairing and shutdown controls. The existing React dashboard in a trusted browser handles approvals, policy, gateway results and audit. The CLI remains available for saved profiles. This preview provides no installer, persistence, background agent, external model, file access tool or remote service.

## Try it from source

Use a prepared checkout with Python 3.12+, Tk, the existing Python dependencies and the frontend dependencies already available. From the repository root with that environment active, run

```sh
npm run build --prefix frontend
python -m scripts.desktop
```

1. In **Actvern Local**, copy the address and open it in a trusted browser. Only the numeric loopback address and /local path go to the clipboard. Verify the address before entering anything.
2. Select **Show code** in the native window. Type the code in the browser within two minutes. It disappears after pairing. Five failed attempts end this desktop session.
3. Register a synthetic test agent in the dashboard. Add customer.update to the initial customer.read grant. Request an update in Playground, decide in Approvals, then inspect Audit and run customer.read to verify the result.
4. Use **Stop Actvern** in either interface and confirm. Closing the native window also prompts before discarding the workspace. Closing the browser alone leaves the service running. Wait for cleanup before restarting. A force quit can leave temporary data. There is no automatic replay or recovery of discarded desktop data.

The native process runs with your account's privileges. Neither a package nor the loopback listener supplies an OS sandbox. Use a trusted local directory, browser and private screen. Other processes, browser extensions and screen capture remain potential exposure paths. See [the runtime threat model](LOCAL_APP.md#boundaries-and-decisions) for authentication, SDK exceptions, storage and shutdown limits.

## Build and verify

Each command expects a **new** output path. Nothing is uploaded. The build runs a hidden Tk self-test, so it needs a desktop session or a virtual display on Linux.

| Command | Output |
| --- | --- |
| `python -m scripts.desktop --self-test` | Hidden source smoke, exit 0 on success |
| `python -m scripts.build_desktop dist/Actvern-15-preview.zip` | Developer archive containing a compiled SPA, Python source, migrations, requirements and SHA-256 manifest |
| `python -m scripts.build_desktop --native dist/native` | Requires PyInstaller in the active Python environment. Creates a platform-specific folder or .app |

Extract the developer ZIP into a new directory. With the same prepared Python environment, run `python -I -B Actvern/Actvern.pyw` from that directory. This needs neither Node at runtime nor a source checkout. It still requires Python, Tk and the dependencies. For a hidden test append `--self-test`. Use the terminal launcher from source for saved profiles.

The build stages a fixed module list, migration files and only the JS/CSS referenced by the dashboard. Update that list when adding migrations or dynamic modules. The ZIP normalizes order and entry timestamps. Its manifest detects accidental differences when compared with a trusted copy. It provides no publisher authentication. Treat all builds as private development previews pending dependency, license and signing review.

The builder runs the extracted or relocated package from a different working directory before copying it to the requested destination. The hidden test starts the existing loopback runtime with temporary SQLite, loads the indexed assets, exercises code reveal and one-time browser pairing via HTTP, checks the workspace and stops. It makes no approval decisions. The separate browser test simulates both operator decisions.

## Platform targets and evidence

The [Phase 15 PR run](https://github.com/Divyshek0/Actvern/actions/runs/52347247899) subsequently passed the relocated ZIP and native folder checks on Windows AMD64 and Ubuntu x86-64. The macOS job was cancelled, so the overall run did not pass. The table below records the earlier local checks separately.

| Platform | Intended native entry | Verification before push |
| --- | --- | --- |
| Windows | dist/native/Actvern/Actvern.exe | Windows 11, Python 3.14, Tk 8.6. Source and relocated ZIP self-tests passed, including a separate extracted run using pythonw.exe without a console. No frozen executable tested. |
| Linux | dist/native/Actvern/Actvern | Path selection tested. Ubuntu 24.04 CI configured with xvfb-run. No native run yet. |
| macOS | dist/native/Actvern.app | Path selection tested. macos-15 CI configured for Apple Silicon. No native run or Intel coverage yet. |

Local validation also passed the React build, 95 unittest cases including seven desktop tests, and both simulated Chrome decisions with request IDs, audit and gateway readback. The hidden smoke does not verify visual layout, clipboard integration, accessibility, OS prompts or real human interaction. No software was installed locally. PyInstaller was unavailable locally. The GitHub Actions matrix targets Python 3.12, Node 22 and PyInstaller 6.16.0 on hosted runners. It tests the runtime and desktop, then builds and exercises both package formats. No binaries are published.

## Choices and next gates

- [Python Tk event handling](https://docs.python.org/3/library/tkinter.html#threading-model) informed the split between the main UI thread and the worker that owns the runtime context. The launcher displays the address instead of starting an external process with a frozen app's library search path. See [PyInstaller environment pitfalls](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
- [PyInstaller one-folder and macOS layouts](https://pyinstaller.org/en/stable/usage.html) allow inspection of data and libraries without a one-file extraction step. Resource discovery uses [bundle-relative paths](https://pyinstaller.org/en/stable/runtime-information.html), with macOS data rooted in Contents/Resources to preserve link checks. Preserve the whole folder and symlinks when moving a build.
- [GitHub runner architectures](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) determine the actual test target. Each OS must build its own binaries. Test clean accounts, real window controls, Linux library compatibility and both Mac architectures before distribution.
- Next evaluate dependency locking and provenance, Windows signing, Linux distribution options and [Apple Developer ID signing and notarization](https://developer.apple.com/documentation/security/notarizing_macos_software_before_distribution). Do not bypass OS security prompts to run a preview.
