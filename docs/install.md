# Installing Zenbeel v0.0.1

The release includes macOS Intel/Apple Silicon and Linux x64/ARM64 native bundles, Linux container archives for both architectures, installer scripts, full license texts, dependency notices, `SOURCE_COMMIT`, and `SHA256SUMS`. Binaries are not Apple-notarized in this first release. The installer downloads directly from GitHub and verifies SHA-256 before extraction.

The app is a single private workspace with no authentication. Do not expose its HTTP port through public ingress or a public reverse proxy. Keycloak will be integrated in a later release. Installations use automatically generated passwords and a private master encryption key. No manual database, service or configuration edits are needed.

## Native installation

```sh
curl -fL https://github.com/gro-jp/zenbeel/releases/download/v0.0.1/install.sh -o install-zenbeel.sh
sh install-zenbeel.sh
```

Use `--port 7145` for a different HTTP port on a new installation. Re-running the installer preserves existing ports, secrets, database volumes and files. Database/telemetry ports are selected automatically on first install. Administrators may be prompted for OS privilege escalation while installing prerequisites; the app itself runs without root privileges.

On macOS the installer installs Homebrew/Colima/Docker tools as needed, uses the `zenbeel` Colima profile with `--activate=false`, writes `~/Library/LaunchAgents/org.zenbeel.server.plist`, and starts it for the current login session. The app starts again on login. macOS must support the bundled binary (macOS 13 or newer) and Colima virtualization. Settings, logs and the library are under `~/Library/Application Support/Zenbeel/state`; application files are under the adjacent `app` directory. The dedicated VM has 2 CPUs, 6 GiB RAM and a 40 GiB growable disk. The user's default Docker context is unchanged.

```sh
launchctl kickstart -k "gui/$(id -u)/org.zenbeel.server"
tail -f "$HOME/Library/Application Support/Zenbeel/state/server.log"
```

Linux native installation requires systemd and a Docker-supported distribution (for example Ubuntu 24.04 or Debian 12+). The installer provisions Docker Engine/Compose when missing, creates an unprivileged `zenbeel` system account, writes `zenbeel-infra.service` and `zenbeel.service`, and enables boot startup. Application files are in `/opt/zenbeel`; private settings and encrypted originals are in `/var/lib/zenbeel`. PostgreSQL/ClickStack use dedicated Compose volumes.

```sh
sudo systemctl status zenbeel.service
sudo journalctl -u zenbeel.service -f
sudo systemctl restart zenbeel.service
```

For a remote server, run locally:

```sh
ssh -L 7140:127.0.0.1:7140 your-server
```

Then visit http://127.0.0.1:7140. No host firewall or public ingress is modified by the installer.

## Docker

```sh
sh install-zenbeel.sh --mode docker
```

The installer loads the verified Linux container archive into Docker, generates private settings and applies `deploy/install/compose.yaml`. The app runs as UID 10001 with a read-only root filesystem, no extra capabilities, health checks and a persistent data volume. PostgreSQL and ClickStack have persistent volumes and restart policies. Existing images/containers outside the `zenbeel` Compose project are not changed. Use a separate host or project for multiple installations; native and Docker modes share the managed infrastructure project on a host.

## Kubernetes

```sh
sh install-zenbeel.sh --mode k8s
```

The installer provisions Docker tools and pinned kind/kubectl tools when absent, creates the `zenbeel` cluster with a separate kubeconfig, imports the release image archive, generates the Secret, PVCs, deployments, ClusterIP services and ingress NetworkPolicy, then waits for readiness. Leave its loopback port-forward process running while using the app. Restart access with:

```sh
KUBECONFIG="$HOME/.local/share/zenbeel-k8s/kubeconfig" kubectl -n zenbeel port-forward --address 127.0.0.1 service/zenbeel 7140:7140
```

On Linux, the default installer runs as root; its isolated kubeconfig is under `/root/.local/share/zenbeel-k8s`. Use `sudo` and that path for subsequent administration. For a production Kubernetes cluster, load/tag/push the release image into your own accessible registry and run the extracted bundle's script:

```sh
python3 scripts/install/kubernetes.py --existing-cluster --image registry.example/zenbeel:v0.0.1
```

The current kubectl context must identify the intended cluster; a default storage class is required. Provisioning a cloud account, cluster, registry credentials or a domain is outside this release. There is one app replica and a `Recreate` strategy because its encrypted file volume is single-writer. Keep the generated Secret and PVCs across upgrades. ClickStack's trace store persists; its optional UI account state is not persisted in the Kubernetes MVP.

## Backup and upgrades

Stop the app before a consistent backup. Back up all three together: the PostgreSQL database/volume, the encrypted `library` directory/volume **including `master.key`**, and private installation settings. Without the original master key, encrypted files cannot be recovered. Keep backups private and test restoration on a separate installation. ClickStack volumes are optional operational-history backups.

For native Linux, stop `zenbeel.service` while backing up; PostgreSQL runs in the `zenbeel` Compose project. For Docker, stop the app container while taking database and volume backups. Do not run `docker compose down -v` or delete Kubernetes PVCs when upgrading. A future release is selected with `ZENBEEL_VERSION=v0.0.2 sh install-zenbeel.sh`; release counters do not imply compatibility. Read each changelog before upgrading.

## Development

`deploy/compose.yaml` is an independent development stack with loopback ports 5432, 4317, 4318, 8080 and 8123 and clearly marked development credentials. Run `cargo run -p zenbeel-server` from the checkout. Its local library is `.zenbeel/`. Production installers generate different credentials automatically. `--healthcheck` probes readiness; `--version` prints the installed build.
