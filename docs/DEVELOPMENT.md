# Development

```powershell
uv sync          # dev tools, including pytest
uv run pytest    # run before sending a change; bridge tests need Node.js
```

The design, the module boundaries and how to run the tool by hand are described in [How harvesting-dune works](HOW-IT-WORKS.md).

## Building the installer

- **Locally:** install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then run `iscc /DAppVersion=1.2.3 installer\harvesting-dune.iss`. The output goes to `dist\`.
- **ZIP:** run `powershell -ExecutionPolicy Bypass -File installer\build-zip.ps1 -Version 1.2.3`. The output goes to `dist\`. `installer\test-zip.ps1` installs it, installs it a second time and then uninstalls it.
- **Installer, scripted:** `ci\build-installer.ps1 -Version 1.2.3` finds Inno Setup and builds to `dist\`. `ci\test-installer.ps1` then installs it silently into a temporary folder, starts it and uninstalls it.
- **Release:** set `version` in `pyproject.toml` to the release number, run `uv lock`, and publish a release with that number as its tag. Jenkins (below) builds the release, tests it and attaches the installer, the ZIP and `latest.json`. Installed copies update only from a release that has both the ZIP and `latest.json`.

## Continuous integration with Jenkins

The builds run on Jenkins in Docker Desktop, with your PC as the build agent, since the installer needs Windows. One command sets it all up. It needs Docker Desktop running, Java, and a signed-in GitHub CLI:

```powershell
powershell -ExecutionPolicy Bypass -File ci\jenkins\setup.ps1
```

Jenkins then runs at http://localhost:8080 (user `admin`; the password is in `ci\jenkins\.secrets\admin_password`), and the agent starts at every logon. Two jobs run:

- **harvesting-dune** checks master every five minutes. For each new commit it runs the tests, the lint check and a check of the PowerShell scripts, then builds the installer and the ZIP and install-tests both against a throwaway local guild server. The installer, the ZIP and `latest.json` are kept as build artifacts. Run it with `RELEASE_TAG` to build a release by hand: it stops if the tag differs from the version in `pyproject.toml`, and otherwise attaches the three files to the release, `latest.json` last.
- **harvesting-dune-releases** checks every ten minutes for published GitHub releases without `latest.json` and builds each one as above. A release whose build fails is not retried automatically.

The whole configuration is in `ci\jenkins` and the `Jenkinsfile`. The web UI is for watching builds, not for configuring them. Builds run at below-normal priority, so they don't compete with the game. `setup.ps1 -Uninstall` removes the agent task and the container; add `-RemoveData` to delete the build history too.
