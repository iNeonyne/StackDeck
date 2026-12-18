# StackDeck

A lightweight local web dashboard for managing a media-server stack inside **Debian running under Termux `proot-distro`**.

StackDeck is designed for Android devices without root. It runs in Debian, listens only on `127.0.0.1`, and uses Python's standard library—no pip packages, Docker, systemd, or separate Android app required.

## Supported services

- Sonarr
- Radarr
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

Keep the Debian/Termux session running while using the dashboard. Press `Ctrl+C` in the terminal to stop StackDeck; managed media processes are not automatically stopped.

## Configure services

Open a service card's **Configure** section and enter its launch command. Commands are split into arguments and launched directly (not through a shell). Examples below are common executable names; your installed package may use a different path or arguments.

| Service | Example command | Default port |
|---|---|---:|
| Sonarr | `sonarr --no-browser` | 8989 |
| Radarr | `radarr --no-browser` | 7878 |
| Prowlarr | `prowlarr --no-browser` | 9696 |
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
- StackDeck controls process groups it launched. It is not a replacement for systemd, Docker Compose, or a full service supervisor.
- Android may suspend or kill Termux in the background. Exempt Termux from battery optimization if you need long-running services.

## License

MIT
