# loom

loom is a keyboard-first terminal UI for discovering, installing, and managing
packages from nixpkgs. It searches the same public index as
[search.nixos.org](https://search.nixos.org), watches the NixOS/nixpkgs commit
stream for freshly introduced packages, and installs into your user profile. After
an install you can optionally weave the same packages into your NixOS system
configuration.

The interface is built with [Textual](https://textual.textualize.io/) and ships
as a Nix flake.

```
◆ loom   weave packages into your NixOS system
a quiet workbench for nixpkgs
```

## Highlights

- **Overview** — popular packages, a daily pick, newly introduced packages,
  curated collections, and a short activity log.
- **Search** — live results from the public nixpkgs index, apps-only filtering,
  relevance or alphabetical sorting, and a package detail panel.
- **New packages** — discovers `init at …` commits in NixOS/nixpkgs, reads the
  added `pkgs/by-name/.../package.nix` metadata, marks unseen arrivals, and
  shows the remaining GitHub API budget.
- **Installed** — profile packages with sizes, NixOS/system facts, removal,
  upgrade-all, export to an `environment.systemPackages` snippet or a shell
  installer, and an optional system weave.
- **Queue** — save packages for later; the wishlist survives restarts.
- **Loom profile** — from Settings, choose **Download my profile** or **Build
  from profile** (or press `p` anywhere). Download writes a loom-only ZIP with
  your apps, system packages, queue, portable settings, a stylized README, and
  build instructions; Build restores a workspace from that ZIP, verifies every
  package, reinstalls what is missing, restores settings, and rebuilds the NixOS
  configuration.
- **Clean operations** — installs, removals, and upgrades stream their output
  behind a simple progress bar.
- **Optional system weave** — after a successful install, choose whether to add
  the packages to `/etc/nixos/configuration.nix`, back up the file, and run
  `sudo nixos-rebuild switch`.
- **Demo mode** — a complete sample workspace that never invokes Nix or sudo and
  never touches your real profile or NixOS configuration.
- **Responsive layout** — the dashboard, lists, toolbars, operation modal, and
  weave dialogs adapt down to an 80×24 terminal.

## Quick start

loom requires Nix with the `nix-command` and `flakes` experimental
features enabled. On NixOS, add this to `/etc/nixos/configuration.nix` and run
`sudo nixos-rebuild switch`:

```nix
nix.settings.experimental-features = [ "nix-command" "flakes" ];
```

For a single user, the same features can be enabled without sudo in
`~/.config/nix/nix.conf`:

```ini
experimental-features = nix-command flakes
```

Alternatively, pass the flag per command:
`nix --extra-experimental-features "nix-command flakes" …`.

Then run it straight from a checkout:

```console
$ git clone <this-repository> loom
$ cd loom
$ nix run .
```

Install it into your user profile (older Nix versions use
`nix profile install .` instead):

```console
$ nix profile add .
$ loom
```

Or use the development shell without installing:

```console
$ nix develop
$ python -m loom
```

### Demo mode

Demo mode is the safest way to explore the interface:

```console
$ nix run . -- --demo
```

Demo mode uses curated sample data, a fake profile, and simulated operations. It
does not call Nix, sudo, search.nixos.org, or GitHub, and it never edits your
profile or `/etc/nixos`, so it is safe for screenshots, demos, and UI work.

To try a different channel:

```console
$ loom --channel 26.05
$ loom --demo --channel unstable
```

### Commands

| Command | Description |
| --- | --- |
| `loom` | Open the TUI. |
| `loom --demo` | Open the TUI with sample data and simulated operations. |
| `loom version` | Print loom, Python, and Textual versions. |
| `loom status` | Show the channel, profile, configuration, Nix install, settings, and loom profile file in use. |
| `loom profile export [PATH]` | Write a portable loom profile ZIP (alias: `download`). Defaults to `~/loom-profile.zip`. |
| `loom profile import PATH [--yes] [--weave]` | Verify and import a loom profile ZIP (alias: `insert`), then optionally weave and rebuild. |
| `loom --version` | Print the loom version only. |

## Keys

| Key | Action |
| --- | --- |
| `1`–`5` | Home, Search, New, Installed, Settings |
| `/` | Jump to Search and focus the query field |
| `↑` `↓` / page keys | Move through the highlighted list |
| `enter` | Open the package card for the highlighted item |
| `esc` | Leave the search field, close a card, or close a dialog |
| `i` | Install the highlighted package |
| `w` | Add or remove the highlighted package from the queue |
| `Q` | Open the queue from anywhere |
| `x` | Remove the highlighted installed package |
| `u` | Upgrade all unlocked profile packages |
| `e` | Export installed packages |
| `p` | Open the loom profile archive dialog from any page |
| `r` | Rescan New packages / refresh Installed |
| `m` | Mark all new packages as seen |
| `c` | Copy an attribute path from a package card |
| `?` | Open the field guide |
| `q` | Quit |

Search behaves like a query field: type, press `enter` to move focus to the
results, then use `i`, `w`, or `enter` on a result. Press `esc` to leave the
field without clearing the query.

## What loom talks to

### Package search

Search and curated collections use the public search.nixos.org backend. The
client credentials are the public ones embedded by the website. If the endpoint
or credentials change, override them:

```console
$ export LOOM_SEARCH_URL="https://search.nixos.org/backend"
$ export LOOM_SEARCH_USERNAME="..."
$ export LOOM_SEARCH_PASSWORD="..."
```

Search results are cached on disk to keep repeated queries fast.

### New package discovery

The New page searches the GitHub API for commits containing `"init at"` in
NixOS/nixpkgs, then inspects the added `pkgs/by-name/<shard>/<name>/package.nix`
file. A GitHub token is optional but strongly recommended for a higher rate
limit:

```console
$ export GITHUB_TOKEN="ghp_..."
# or
$ export LOOM_GITHUB_TOKEN="ghp_..."
```

The page shows the remaining search and core API budget. Scans are incremental
and cached; use `r` to force a rescan.

### Installs, the profile, and the optional system weave

Installs use unlocked flake references so the selected channel stays current:

```console
$ nix profile add github:NixOS/nixpkgs/nixos-unstable#blender
```

Removals use `nix profile remove`, and upgrades use
`nix profile upgrade --all`. These operations only manage your user profile.

After a successful install, loom asks whether to weave the same packages into
the NixOS system configuration. This step is optional and never runs by itself.
If you choose **Weave + rebuild**, loom:

1. backs up `/etc/nixos/configuration.nix` to a timestamped file;
2. inserts the package attributes into `environment.systemPackages`;
3. validates the edited file with `nix-instantiate --parse`;
4. asks for your sudo password in a masked field;
5. writes the file through sudo, preserving its permissions; and
6. runs `sudo nixos-rebuild switch`.

The password is sent directly to sudo on stdin. It is never logged, cached, or
written to disk, and it is cleared when the weave finishes. If the configuration
file changed after loom read it, the write is refused so nothing is
overwritten. Choose **Profile only** to skip all system changes.

The configuration path defaults to `/etc/nixos/configuration.nix` and can be
changed in Settings. The weave handles the usual `environment.systemPackages = with
pkgs; [ ... ];` form, including inline lists, duplicates, and comments. If the
attribute uses a more complex expression, loom stops and asks you to use the
Export dialog instead. When `/etc/nixos/flake.nix` exists, the rebuild uses
`--flake`.

The profile path can also be changed in Settings. Leave it empty to use the
standard user profile at `~/.local/state/nix/profiles/profile`.

### Portable loom profiles

A loom profile is a ZIP archive, by default `~/loom-profile.zip`, that describes
a workspace well enough for loom to rebuild it on another machine. It is a
loom-specific format: only loom should build it, and the files inside are not a
drop-in NixOS configuration. Download it from **Settings → Download my
profile**, with `p` from any page, or from the CLI. **Choose folder…** opens a
keyboard-first file browser at your home folder. It shows every folder and file;
for builds, only `.zip` and legacy `.json` profiles are selectable. Use `↑`/`↓`
to move, `Enter` to open a folder or pick an archive, `Backspace` to go up, and
`Esc` to cancel. In the save view, type a file name and press `Enter` or choose
**Save here**; a `.zip` suffix is added automatically. From the CLI:

```console
$ loom profile export ~/loom-profile.zip
$ loom profile download          # alias; writes the default path
```

Inside the archive:

- `loom-profile.json` — the machine-readable manifest loom actually reads;
- `README.md` — a stylized summary of the profile and what Build will do; and
- `INSTRUCTIONS.txt` — a plain-text walkthrough for the new machine.

The manifest contains:

- the selected nixpkgs channel and the apps installed in the user profile;
- the simple package attributes already listed in
  `environment.systemPackages` in the NixOS configuration;
- the saved queue; and
- portable settings: channel, cache and scan preferences, search result limit,
  reduced motion, removal confirmation, and whether the weave prompt appears.

Machine-specific values stay local: profile paths, the NixOS configuration path,
and the install-reference template are never copied from another machine.
Entries that were not installed from nixpkgs (a local path, a private flake, or
a flake's `default` output such as loom itself) are skipped with a warning,
because they cannot be safely re-resolved on a different system.

Building is deliberately staged and read-only until you confirm:

1. loom opens the archive, finds `loom-profile.json`, and validates its format
   version, channel, and package names;
2. every app and system package is verified against the archive's channel;
   invalid attributes are skipped and reported;
3. apps that are missing from the local user profile are installed;
4. portable settings are restored and the queue is merged; and
5. loom offers the system weave so the packages can be added to
   `/etc/nixos/configuration.nix` and the system rebuilt.

From **Settings → Build from profile**, or press `p` anywhere and choose
**Build profile**, then pick the archive in the file browser (or type its path).
The CLI does the same thing without the TUI:

```console
$ loom profile import ~/loom-profile.zip
$ loom profile import ~/loom-profile.zip --yes
$ loom profile import ~/loom-profile.zip --yes --weave
```

The extra archive members are for humans. loom reads only
`loom-profile.json`; the README and instructions are safe to open, print, or
keep alongside the ZIP.

`--yes` skips the confirmation prompt for automation. `--weave` also writes the
verified packages into the NixOS configuration and runs
`sudo nixos-rebuild switch`; without it, an interactive build asks before the
weave. The weave still requires a terminal for the sudo password. If the build
changes settings or installs apps but the rebuild is skipped, the settings and
profile changes are kept.

Legacy plain-JSON profiles from older loom versions are still accepted by
**Build from profile** and `loom profile import`. New downloads always use the
ZIP archive.

In demo mode, **Download my profile** copies the profile manifest JSON to the
clipboard instead of writing an archive, and **Build from profile** simulates
building the current demo workspace. No Nix command, sudo prompt, profile
change, or real file is touched.

## Configuration

Settings are stored as JSON under the XDG directories:

| Purpose | Default |
| --- | --- |
| Config | `$XDG_CONFIG_HOME/loom` (usually `~/.config/loom`) |
| Loom profile | `~/loom-profile.zip` |
| Cache | `$XDG_CACHE_HOME/loom` |
| State | `$XDG_STATE_HOME/loom` |

Useful environment variables:

| Variable | Meaning |
| --- | --- |
| `LOOM_CHANNEL` | Default channel: `unstable`, `26.11`, or `26.05` |
| `LOOM_CONFIG_DIR` | Override the config directory |
| `LOOM_CACHE_DIR` | Override the cache directory |
| `LOOM_STATE_DIR` | Override the state directory |
| `LOOM_SEARCH_URL` | Search backend base URL |
| `LOOM_SEARCH_USERNAME` | Search backend username |
| `LOOM_SEARCH_PASSWORD` | Search backend password |
| `LOOM_GITHUB_API` | GitHub API base URL |
| `LOOM_GITHUB_TOKEN` | GitHub token for new-package scans |
| `GITHUB_TOKEN` | Fallback GitHub token |

Settings include the channel, search result limit, scan interval and budget,
motion preference, removal confirmation, profile path, NixOS configuration path,
and whether the system-weave prompt appears after installs. The channel, cache
and scan preferences, search limit, motion preference, removal confirmation, and
weave preference travel in a loom profile; the two paths stay local.

## Development

```console
$ nix develop
$ python -m unittest discover -s tests -v
$ ruff check .
$ nix build
$ nix run . -- --demo
```

The test suite covers caching, configuration, channel detection, search request
building, new-package parsing, the operation runner, snippets, system-config
weaving, and utility models.

Project layout:

```
loom/
  cli.py                 command-line entry point
  config.py              channels, XDG paths, persisted settings
  models.py              packages, jobs, snapshots, results
  demo.py                demo search/catalog/new-package providers
  cache.py               JSON metadata cache
  catalog.py             curated collections and daily pick
  services/
    search.py            search.nixos.org client
    new_packages.py      GitHub init-commit scanner
    installed.py         profile and system inspection
    runner.py            install/remove/upgrade jobs
    progress.py          output-to-phase tracking
    system_config.py     safe NixOS configuration weaving
    snippets.py          NixOS/shell export snippets
    loom_profile.py      portable apps/settings bundle
    wishlist.py          persistent queue
    history.py           activity log
  ui/
    app.py               shell, navigation, operations
    theme.tcss           visual system and responsive rules
    home.py              overview dashboard
    search.py            search and results
    new.py               new-package feed
    installed.py         profile dashboard
    settings.py          preferences
    install.py           operation modal and progress bar
    weave.py             confirmation, password, and rebuild dialogs
    detail.py            package cards
    collection.py        curated shelves
    queue.py             persistent queue
    export.py            export dialog
    profile.py           loom profile download/build dialog
    path_picker.py       keyboard-first folder and archive browser
    help.py              field guide and confirmations
    chrome.py            top bar, sidebar, footer
    widgets.py           shared renderers
```

## Notes and limitations

- The search.nixos.org backend is a public service, not a versioned API. If it
  changes, use the environment overrides above or update `services/search.py`.
- GitHub commit search is rate-limited. Without a token you may need to wait for
  the reset shown on the New page.
- Install and upgrade times depend on Nix, your network, and the binary cache.
  Output is streamed and can be cancelled between packages.
- The package catalog and daily pick are curated locally; popularity numbers
  come from Repology and are not used to reorder the shelves.
- Demo mode is intentionally isolated: it does not initialize the real profile
  service, does not scan GitHub, and never calls `nix` or `sudo` or edits
  `/etc/nixos`. Downloading a loom profile in demo copies it to the clipboard,
  and building one only simulates the demo workspace.
- A loom profile stores package attributes, not a Nix closure. Building
  re-resolves them against the archive's channel, so versions can differ from the
  source machine. Entries installed from a local path or a private flake are
  skipped with a warning.
- A profile build restores apps, simple system packages, the queue, and loom's
  portable settings. It does not copy arbitrary dotfiles, services, users, or
  the rest of `/etc/nixos`; extend the woven configuration for those by hand.
- The system weave only edits a straightforward `environment.systemPackages`
  attribute list. For generated modules or computed package sets, use the Export
  dialog and adapt the snippet by hand.
- A weave asks for your sudo password each time unless your sudo configuration
  has a cached timestamp. loom does not use or extend that cache itself.

## License

MIT. See [LICENSE](LICENSE).
