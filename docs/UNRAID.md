# Installing Layerling Text Studio on Unraid

The app runs at its own address, **http://192.168.2.58:8080**, separate from the Unraid server (192.168.2.50).
Unraid pulls a ready-built image that GitHub builds from this repository, so every change pushed to `main`
becomes an update you can apply from Compose Manager Plus.

```
push to main  ──►  GitHub Actions builds the image  ──►  ghcr.io/homerjatmoes/layerling-text-studio:latest
                                                              │
              Compose Manager Plus: "Check Updates" → "Update Stack"
```

---

## 1. One-time: check the image on GitHub

1. Open the repository's **Actions** tab:
   https://github.com/homerjatmoes/layerling-text-studio/actions
   The workflow **Build and publish Docker image** runs on every push to `main`. Wait for a green check
   (the first build takes about 5–10 minutes; later ones are faster).
2. Open **Packages** on the repository's main page (right-hand side). You should see
   `layerling-text-studio`. Because the repository is public, the image is public too, so Unraid can pull it
   without logging in. If Unraid later says `unauthorized` when pulling, open the package's
   **Package settings → Change visibility → Public**.

## 2. One-time: give the container its own IP

1. **Settings → Docker**. Docker must be stopped to change these settings (set *Enable Docker* to *No*, change, set back to *Yes*).
2. Show **Advanced View** (top right) and check:
   - *Docker custom network type*: `ipvlan` (default) or `macvlan`. Either works.
   - *Host access to custom networks*: **Enabled**, if you want the Unraid server itself (or containers on it,
     such as a reverse proxy) to reach 192.168.2.58. Without it, other devices on your network still can.
   - Under the `br0` interface, make sure the custom network is enabled with subnet `192.168.2.0/24` and
     gateway `192.168.2.1` (or your router's address).
3. Make sure **192.168.2.58 is not handed out by your router's DHCP**: either it is outside the DHCP pool,
   or reserve it so nothing else gets it.

## 3. Create the stack in Compose Manager Plus

1. In a terminal on Unraid, check the name of the custom network:
   ```bash
   docker network ls
   ```
   You should see `br0` (driver `ipvlan` or `macvlan`). If it is called `eth0` or `bond0` instead (Unraid 7 with
   bridging turned off), use that name in place of `br0` in the two places below.
2. **Docker → Compose → Add Stack**, name it `layerling-text-studio`.
3. Paste this into the stack's `compose.yaml` (the same file is in the repo as
   [`unraid/compose.yaml`](../unraid/compose.yaml)):

   ```yaml
   services:
     layerling-text-studio:
       image: ghcr.io/homerjatmoes/layerling-text-studio:latest
       container_name: layerling-text-studio
       restart: unless-stopped
       environment:
         - PUID=99            # nobody
         - PGID=100           # users
         - MAX_UPLOAD_MB=200
         - SESSION_TTL_HOURS=12
       volumes:
         - /mnt/user/appdata/layerling-text-studio:/data
       networks:
         br0:
           ipv4_address: 192.168.2.58
       labels:
         net.unraid.docker.icon: "https://raw.githubusercontent.com/homerjatmoes/layerling-text-studio/main/app/static/icon.png"
         net.unraid.docker.webui: "http://192.168.2.58:8080/"

   networks:
     br0:
       external: true
   ```

   - `external: true` uses Unraid's existing `br0` network rather than creating a new one.
   - There is no `ports:` section on purpose: on `br0` the container has its own IP, so the app is reached at
     192.168.2.58 on port 8080 directly and nothing is opened on the Unraid server's own address.
   - The two `net.unraid.docker.*` labels give the container its icon and a WebUI link in Unraid. To see the
     icon and link in the regular Docker tab as well, turn on **Patch Web UI** in Compose Manager Plus's settings.
4. Click **Compose Up**. The image is pulled from GitHub and the container starts.
5. Open **http://192.168.2.58:8080**.

<details>
<summary>Prefer a plain Docker template instead of Compose?</summary>

Run this in the Unraid terminal, then **Docker → Add Container → Template → layerling-text-studio → Apply**.
It is pre-filled with the same image, `br0`, IP 192.168.2.58, icon, WebUI and appdata path.

```bash
wget -O /boot/config/plugins/dockerMan/templates-user/my-layerling-text-studio.xml \
  https://raw.githubusercontent.com/homerjatmoes/layerling-text-studio/main/unraid/layerling-text-studio.xml
```

Updates then come from **Docker → Check for Updates → apply update**.
</details>

## 4. Keeping it up to date

1. Change the code and push to `main` on GitHub (or merge a pull request).
2. Wait for the **Actions** run to finish (green check), usually a few minutes.
3. In **Docker → Compose**, click **Check Updates** on the `layerling-text-studio` stack.
4. Click **Update Stack**. Compose Manager Plus shows the current and new image, then pulls `:latest` and
   recreates the container with the same IP, icon and library.

Your design library is in `/mnt/user/appdata/layerling-text-studio` and is kept across updates.

Optional extras:
- **Changing settings** (IP, upload limit): edit the stack's `compose.yaml` in Compose Manager Plus and click
  **Compose Up** again. If the repo's `unraid/compose.yaml` gains something new, copy the change across.
- **Roll back** to an earlier build: every build is also tagged with its commit, e.g. `sha-1a2b3c4` (listed on the
  package page). Change `image:` to `ghcr.io/homerjatmoes/layerling-text-studio:sha-1a2b3c4` and Compose Up.
  Set it back to `:latest` to follow updates again.
- **Releases**: pushing a tag such as `v1.2.0` also publishes `:1.2.0`, which you can pin the same way.

## 5. Backups

Everything worth keeping is in `/mnt/user/appdata/layerling-text-studio`:
`designs/*.lyl` (your uploaded designs) and `library.db` (names, notes, last-used dates).
The *Appdata Backup* plugin covers it automatically; or copy the folder while the container is stopped.

## Troubleshooting

| Problem | Fix |
|---|---|
| `network br0 declared as external, but could not be found` | Your custom network has another name: check `docker network ls` and use it in both places in `compose.yaml`. |
| `Address already in use` on Compose Up | Another container or device has 192.168.2.58. |
| WebUI doesn't open from the Unraid dashboard | Enable *Host access to custom networks* (step 2), or open http://192.168.2.58:8080 from another device. |
| `unauthorized` / `denied` when pulling | The package is private: Package settings → Change visibility → Public (step 1). |
| `manifest unknown` | The first Actions build hasn't finished yet, or failed: check the Actions tab. |
| Address conflict / container unreachable | Another device has 192.168.2.58. Check your router's client list and DHCP pool. |
| Library errors about permissions | The container fixes ownership of `/data` at start-up; make sure PUID/PGID are 99/100 and restart it. |
| Logs | Compose Manager Plus → the stack → **Logs** (or `docker logs layerling-text-studio`). |
