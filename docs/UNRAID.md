# Installing Layerling Text Studio on Unraid

The app runs at its own address, **http://192.168.2.58:8080**, separate from the Unraid server (192.168.2.50).
Unraid pulls a ready-built image that GitHub builds from this repository, so every change pushed to `main`
becomes an update you can apply from the Docker tab.

```
push to main  ──►  GitHub Actions builds the image  ──►  ghcr.io/homerjatmoes/layerling-text-studio:latest
                                                              │
                         Unraid Docker tab: "Check for Updates" → "apply update"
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

## 3. Install the container from the template

Open the Unraid **terminal** (the `>_` icon top right) and run:

```bash
wget -O /boot/config/plugins/dockerMan/templates-user/my-layerling-text-studio.xml \
  https://raw.githubusercontent.com/homerjatmoes/layerling-text-studio/main/unraid/layerling-text-studio.xml
```

Then:

1. **Docker → Add Container**.
2. In **Template**, choose **layerling-text-studio** (under *User templates*).
3. Check the filled-in values:

   | Field | Value |
   |---|---|
   | Repository | `ghcr.io/homerjatmoes/layerling-text-studio:latest` |
   | Network Type | `Custom : br0` |
   | Fixed IP address | `192.168.2.58` |
   | WebUI port | `8080` |
   | Design library | `/mnt/user/appdata/layerling-text-studio` → `/data` |
   | PUID / PGID (advanced) | `99` / `100` (nobody:users, Unraid's usual owner) |

4. Click **Apply**. Unraid pulls the image and starts the container.
5. Open **http://192.168.2.58:8080** (or click the icon in the Docker tab → **WebUI**).

On a custom network (`br0`) the container has its own IP, so there is no port mapping: the app is reached
directly on port 8080 at 192.168.2.58, and nothing on the Unraid server's own ports is used.

<details>
<summary>Setting it up by hand instead of using the template</summary>

Docker → Add Container, then (Advanced View for the Icon/WebUI fields):

- Name: `layerling-text-studio`
- Repository: `ghcr.io/homerjatmoes/layerling-text-studio:latest`
- Icon URL: `https://raw.githubusercontent.com/homerjatmoes/layerling-text-studio/main/app/static/icon.png`
- WebUI: `http://[IP]:[PORT:8080]/`
- Network Type: `Custom : br0`, Fixed IP address: `192.168.2.58`
- Add Path: container `/data`, host `/mnt/user/appdata/layerling-text-studio`
- Add Port: container `8080` (TCP)
- Add Variables: `PUID` = `99`, `PGID` = `100`

</details>

## 4. Keeping it up to date

1. Change the code and push to `main` on GitHub (or merge a pull request).
2. Wait for the **Actions** run to finish (green check).
3. In Unraid: **Docker → Check for Updates**. The container shows **update ready** → click **apply update**.
   Unraid pulls the new image and recreates the container with the same settings, IP and icon.

Your design library is in `/mnt/user/appdata/layerling-text-studio` and is kept across updates.

Optional extras:
- **Automatic updates**: install *Auto Update Applications* from Community Applications and enable it for
  this container.
- **Template changes**: if `unraid/layerling-text-studio.xml` changes in the repository, run the `wget`
  command from step 3 again, then edit the container and click Apply.
- **Roll back** to an earlier build: every build is also tagged with its commit, e.g. `sha-1a2b3c4`
  (listed on the package page). Edit the container, set Repository to
  `ghcr.io/homerjatmoes/layerling-text-studio:sha-1a2b3c4`, Apply. Set it back to `:latest` to follow updates again.
- **Releases**: pushing a tag such as `v1.2.0` also publishes `:1.2.0`, which you can pin the same way.

## 5. Backups

Everything worth keeping is in `/mnt/user/appdata/layerling-text-studio`:
`designs/*.lyl` (your uploaded designs) and `library.db` (names, notes, last-used dates).
The *Appdata Backup* plugin covers it automatically; or copy the folder while the container is stopped.

## Troubleshooting

| Problem | Fix |
|---|---|
| WebUI doesn't open from the Unraid dashboard | Enable *Host access to custom networks* (step 2), or open http://192.168.2.58:8080 from another device. |
| `unauthorized` / `denied` when pulling | The package is private: Package settings → Change visibility → Public (step 1). |
| `manifest unknown` | The first Actions build hasn't finished yet, or failed: check the Actions tab. |
| Address conflict / container unreachable | Another device has 192.168.2.58. Check your router's client list and DHCP pool. |
| Library errors about permissions | The container fixes ownership of `/data` at start-up; make sure PUID/PGID are 99/100 and restart it. |
| Logs | Docker tab → container icon → **Logs**. |
