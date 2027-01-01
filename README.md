# Filament Tracker

3D Print Filament Tracker for Docker. (Made by Claude)

Tracks your spools, what each print used and what it cost.

## Start it

1. Install Docker Desktop from https://www.docker.com/products/docker-desktop and open it.
   Wait until it says the engine is running. (On a NAS or Linux server, use its own Docker.)
2. On this GitHub page click **Code > Download ZIP**, then unzip it somewhere permanent, such as Documents.
3. Open a terminal in the folder that contains `docker-compose.yml`:
   - **Windows:** open the folder, click the address bar, type `cmd`, press Enter.
   - **Mac:** open the Terminal app, type `cd ` (with a space), drag the folder in, press Enter.
4. Type this and press Enter. The first run takes longer because it downloads Python.

       docker compose up -d --build

5. Open http://localhost:8484 in your browser.

To use it on your phone, connect to the same Wi-Fi and open `http://` + that computer's
IP address + `:8484`, for example `http://192.168.1.50:8484`.
The computer has to be on with Docker running.

## Unraid, through GitHub

GitHub packages the app each time its files change (see the **Actions** tab).

**Once only:** after the first green tick in Actions, make the download public. On your GitHub
profile open **Packages > filament-tracker > Package settings > Change visibility > Public**.

**Install or update on Unraid**

Open Unraid's terminal (`>_`, top right) and paste this whole block:

    NAME=b-obrien
    docker pull ghcr.io/$NAME/filament-tracker:latest && {
    mkdir -p /mnt/user/appdata/filament-tracker
    chown -R 99:100 /mnt/user/appdata/filament-tracker
    docker rm -f filament-tracker 2>/dev/null
    docker run -d --name filament-tracker --init --restart always --user 99:100 \
      -p 8484:8484 -v /mnt/user/appdata/filament-tracker:/data \
      -e LOW_GRAMS=150 -e CURRENCY='$' \
      --label net.unraid.docker.webui='http://[IP]:[PORT:8484]/' \
      ghcr.io/$NAME/filament-tracker:latest
    }

Then open `http://` + your Unraid server's IP address + `:8484`.

Paste the same block again whenever the app changes on GitHub. Your spools are kept in
`appdata/filament-tracker`, outside the app. If the download fails, the running copy is left alone.

## Everyday use

- **Add spool** once for each roll.
- **Log print** after printing. Your slicer shows the grams per filament after slicing.
  For a multi-colour print, add one line per spool.
- **Weigh** corrects drift: put the whole spool on a kitchen scale and type the reading.
  The app subtracts the empty spool weight.
- **Settings** is where you add, rename or remove brands. A brand you type while adding a spool
  joins the list by itself.
- **Undo** in the history puts the filament back.

## Commands

Run these in the same folder.

| To do this | Type this |
|---|---|
| Stop | `docker compose stop` |
| Start again | `docker compose start` |
| Apply changes to the files | `docker compose up -d --build` |
| See error messages | `docker compose logs` |

**Never run `docker compose down -v`. The `-v` deletes your data.**

Use **Backup** at the bottom of the page now and then and keep the file somewhere safe.
**Restore** replaces everything in the app with that file.

## Settings

Edit `docker-compose.yml` in Notepad to change the low-filament warning, currency or port,
then run `docker compose up -d --build`.

## If something goes wrong

- **"Cannot connect to the Docker daemon"** or **"docker_engine"**: Docker Desktop isn't open.
- **"port is already allocated"**: change `"8484:8484"` to `"8485:8484"` and use 8485 in the address.
- **"no configuration file provided"**: the terminal is in the wrong folder. Repeat step 3.
- **Phone can't connect:** allow Docker through the computer's firewall on private networks.

## Keep it at home

There is no login, so anyone on your network can use it. Don't forward its port to the internet.

## Optional: show it in Home Assistant

Add this to Home Assistant's `configuration.yaml`, with the IP address of the computer running
the tracker, then restart Home Assistant:

```yaml
rest:
  - resource: http://YOUR-COMPUTER-IP:8484/api/summary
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
