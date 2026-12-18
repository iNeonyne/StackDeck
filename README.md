# StackDeck

A lightweight local web dashboard for managing a media-server stack inside **Debian running under Termux `proot-distro`**.

StackDeck is designed for Android devices without root. It runs in Debian, listens only on `127.0.0.1`, and uses Python's standard library—no pip packages, Docker, systemd, or separate Android app required.

## Supported services

- Sonarr
- Prowlarr
- qBittorrent
- Jellyfin

Each service has start, stop, and restart controls, a configurable launch command and working directory, log viewing, and live process CPU/RAM estimates.

> StackDeck manages processes it starts itself. It does not take over services already started by Debian init scripts, another supervisor, or another app. Stop those first to avoid port conflicts.

## Requirements

- Termux
- `proot-distro`
- Debian installed through `proot-distro`
- Python 3 inside Debian
- The media services you want to manage installed inside that same Debian environment

## Install in Debian

From Termux:

```sh
proot-distro login debian
```

Inside Debian, install Python and Git if needed:

```sh
apt update
apt install -y python3 git
git clone https://github.com/iNeonyne/StackDeck.git
cd StackDeck
```

Start the dashboard:

```sh
python3 stackdeck.py
```

Open this address in your phone's browser:

```
http://127.0.0.1:8765
```

### Run everything in the background

Install the Termux launcher from **Termux** (not inside Debian). The launcher uses **Termux's tmux server** to keep the dashboard alive outside the Debian session. Install `tmux` and `curl` in Termux:

```sh
pkg install -y tmux curl
mkdir -p ~/bin
curl -fsSL https://raw.githubusercontent.com/iNeonyne/StackDeck/main/termux/stackdeck -o ~/bin/stackdeck
chmod +x ~/bin/stackdeck
```

If `~/bin` is not already on your Termux PATH, add this to `~/.bashrc`:

```sh
export PATH="$HOME/bin:$PATH"
```

Use these commands from any Termux prompt:

```sh
stackdeck          # start dashboard in background
stackdeck status   # check whether it is running
stackdeck logs     # view dashboard terminal output\nstackdeck sessions # list tmux sessions\nstackdeck attach sonarr # attach to Sonarr's live terminal
stackdeck restart  # restart the dashboard and managed services
stackdeck stop     # stop managed services, then the dashboard
```

The launcher runs the dashboard and each managed app in its own named session on the **Termux tmux server**. The Python backend connects to that same server through Termux's shared socket; you do not need to install or run tmux inside Debian.

Use `stackdeck sessions` to list sessions and `stackdeck attach sonarr` (or `prowlarr`, `qbittorrent`, `jellyfin`, or `dashboard`) to open an app's live terminal. Detach with `Ctrl+B`, then `D`; the app keeps running. `stackdeck stop` also removes the named service sessions if the dashboard itself is unavailable. Android can still stop Termux in the background; exempt Termux from battery optimization for longer-running use.

## Configure services

Open a service card's **Configure** section and enter its launch command. Commands are split into arguments and launched directly (not through a shell). The defaults below match the executable locations found in the Debian installation described in this project.

| Service | Example command | Default port |
|---|---|---:|
| Sonarr | `/opt/Sonarr/Sonarr -nobrowser` | 8989 |
| Prowlarr | `/opt/Prowlarr/Prowlarr -nobrowser` | 9696 |
| qBittorrent | `qbittorrent-nox --webui-port=8080` | 8080 |
| Jellyfin | `jellyfin` | 8096 |

Set a working directory only if your service needs one. StackDeck does not install or configure the services themselves.

## Data and logs

- Configuration: `~/.config/stackdeck/config.json`
- PID files: `~/.local/state/stackdeck/pids/`
- Logs: `~/.local/state/stackdeck/logs/`

## Security notes

- The HTTP server binds to loopback only; it is not exposed to your Wi-Fi network.
- Do not change the bind address to `0.0.0.0` unless you add proper authentication and network protections.
- Anyone or any app running as your Android/Termux user can potentially access loopback services. StackDeck is intended for a single-user device.
- Launch commands are user-configured and execute with the permissions of the Debian/Termux user. Review commands before saving them.

## Limitations

- CPU and RAM figures are best-effort readings from Linux `/proc`; proot and Android process accounting can affect accuracy.
- CPU is sampled and may show 0% briefly after startup.
- StackDeck controls named tmux sessions and the process groups launched inside them. It is not a replacement for systemd, Docker Compose, or a full service supervisor.
- Android may suspend or kill Termux in the background. Exempt Termux from battery optimization if you need long-running services.

## License

MIT
