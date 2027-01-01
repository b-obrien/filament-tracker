# Filament Tracker

3D Print Filament Tracker for Docker. (Made by Claude)

Tracks your spools, what each print used and what it cost.

It runs on Unraid with Docker Compose. To use another computer, see
[Not using Unraid?](#not-using-unraid) below.

## Install

1. **Add Docker Compose to Unraid.** It isn't built in. In Unraid's **Apps** tab, search for
   **Compose Manager Plus** and install it.
2. **Open the terminal** (`>_`, top right of the Unraid page).
3. **Download the Compose file** into its own folder by pasting these lines:

       mkdir -p /mnt/user/appdata/filament-tracker-compose
       cd /mnt/user/appdata/filament-tracker-compose
       curl -fO https://raw.githubusercontent.com/b-obrien/filament-tracker/main/docker-compose.yml

4. **Start it:**

       docker compose up -d

5. Open `http://YOUR-UNRAID-IP:8484` in your browser. It works on your phone too, on the same Wi-Fi.

**Already installed it with the older `docker run` block?** Run this once before step 4. It removes
the old container but not your spools, which the new one picks up:

    docker rm -f filament-tracker

## Everyday use

- **Add spool** once for each roll.
- **Log print** after printing. Your slicer shows the grams per filament after slicing.
  For a multi-colour print, add one line per spool.
- **Weigh** corrects drift: put the whole spool on a kitchen scale and type the reading.
  The app subtracts the empty spool weight.
- **Settings** is where you add, rename or remove brands and materials. A new one you type while
  adding a spool joins the list by itself.
- **Undo** in the history puts the filament back.

## Commands

Go to the folder first, every time you open the terminal:

    cd /mnt/user/appdata/filament-tracker-compose

| To do this | Type this |
|---|---|
| Update to the newest version | `docker compose up -d` |
| Stop | `docker compose stop` |
| Start again | `docker compose start` |
| See error messages | `docker compose logs` |
| Remove the app but keep your spools | `docker compose down` |

Updating doesn't download `docker-compose.yml` again, so your settings stay as you left them.

## Settings

Change these in `docker-compose.yml`:

    nano /mnt/user/appdata/filament-tracker-compose/docker-compose.yml

Save with Ctrl+O then Enter, and leave with Ctrl+X. Then run `docker compose up -d` in that folder.

| Setting | What it does |
|---|---|
| `LOW_GRAMS` | Warns when a spool has this many grams left |
| `CURRENCY` | The symbol shown before prices. Write a dollar sign as `$$` |
| `"8484:8484"` | The port. Change only the first number, such as `"8485:8484"` |

Brands and materials are managed in the app itself, under **Settings**.

## Your data

Your spools are stored in `/mnt/user/appdata/filament-tracker`. Don't delete that folder.
Use **Backup** at the bottom of the page now and then and keep the file somewhere safe.
**Restore** replaces everything in the app with that file.

## If something goes wrong

- **"'compose' is not a docker command"** or **"unknown shorthand flag: 'd'"**: Compose Manager Plus isn't installed. See step 1.
- **"no configuration file provided"**: run the `cd` line under Commands first.
- **"container name is already in use"**: run `docker rm -f filament-tracker`, then `docker compose up -d`.
- **"port is already allocated"**: change the port under Settings.
- **"denied"** or **"unauthorized"**: the package on GitHub is still private. Its owner can change
  that under **Packages > filament-tracker > Package settings > Change visibility > Public**.

## Keep it at home

There is no login, so anyone on your network can use it. Don't forward its port to the internet.

## Not using Unraid?

Download `docker-compose.yml` into a folder and change the line under `volumes:` to
`- ./data:/data`, which keeps your spools in a `data` folder beside it. On Linux, also set `PUID`
and `PGID` to your own user's numbers (type `id` to see them). Then run `docker compose up -d` in
that folder and open http://localhost:8484.

## Optional: show it in Home Assistant

Add this to Home Assistant's `configuration.yaml`, with your Unraid server's IP address, then restart Home Assistant:

```yaml
rest:
  - resource: http://YOUR-UNRAID-IP:8484/api/summary
    scan_interval: 300
    sensor:
      - name: Filament spools low
        value_template: "{{ value_json.low_count }}"
        json_attributes:
          - low_spools
      - name: Filament remaining
        value_template: "{{ value_json.remaining_kg }}"
        unit_of_measurement: kg
```
