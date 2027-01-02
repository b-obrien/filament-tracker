# Filament Tracker

3D Print Filament Tracker for Docker. (Made by Claude)

Tracks your spools, what each print used and what it cost.

These steps are for Unraid. To use another computer, see [Not using Unraid?](#not-using-unraid).

## Install or update

1. Open the Unraid terminal (`>_`, top right of the Unraid page).
2. Paste this whole block and press Enter:

```bash
docker pull ghcr.io/b-obrien/filament-tracker:latest && {
docker rm -f filament-tracker 2>/dev/null
docker run -d --name filament-tracker --init --restart always \
  -p 8484:8484 \
  -v /mnt/user/appdata/filament-tracker:/data \
  -e LOW_GRAMS=150 \
  -e CURRENCY='$' \
  --label net.unraid.docker.webui='http://[IP]:[PORT:8484]/' \
  ghcr.io/b-obrien/filament-tracker:latest
}
```

3. Open `http://YOUR-UNRAID-IP:8484` in your browser. It works on your phone too, on the same Wi-Fi.

**To update, paste the same block again.** It replaces the app but keeps your spools. If the
download fails, the version you're running is left alone.

## Everyday use

- **Add spool** once for each roll. Pick the brand, material and location from
  the lists, or choose **Add new** at the bottom of a list.
- **QR labels** appear when you add a spool, sized 50 x 25 mm. Print the label or save it as an
  image for a label printer's app. Scan it with your phone to go straight to weighing that spool. Use **QR code** on a
  spool to get its label again, or **Print all QR labels** at the bottom of the page.
  Open the tracker by your server's IP address when making labels, because that address goes into
  the code. If the address changes, print new labels.
- **Log print** after printing. Your slicer shows the grams per filament after slicing.
  For a multi-colour print, add one line per spool.
- **Weigh** corrects drift: put the whole spool on a kitchen scale and type the total weight.
  The app subtracts the empty spool weight and shows the filament left. You can correct the
  empty spool weight there too, and it's remembered for that spool.
- **The colour band** at the top shows every spool, as wide as the filament left on it. Click a
  stripe to find that spool.
- **Colour style** can be single, multi-colour (up to six colours you pick) or rainbow.
- **Spool types** save the empty weight of each manufacturer's spools, such as Bambu Lab cardboard.
  Use **Edit** on a brand under **Settings** to add them, or do it while adding a spool. Then pick one and
  the weight is filled in.
- **Settings** is where you add, rename or remove brands, materials and locations. A new one you
  type while adding a spool joins the list by itself.
- **Finish** puts a used-up roll away under Finished. **Delete** removes a spool for good, such as
  one added by mistake. Its print history is kept.
- **Undo** in the history puts the filament back.

## Commands

| To do this | Type this |
|---|---|
| Stop | `docker stop filament-tracker` |
| Start again | `docker start filament-tracker` |
| Restart | `docker restart filament-tracker` |
| See error messages | `docker logs filament-tracker` |
| Remove the app but keep your spools | `docker rm -f filament-tracker` |

You can also stop, start and restart it from Unraid's Docker tab.

## Settings

Change these in the install block, then paste the whole block again. Keep a copy of your changed
block so you use the same settings next time you update.

| Part of the block | What it does |
|---|---|
| `LOW_GRAMS=150` | Warns when a spool has this many grams left |
| `CURRENCY='$'` | The symbol shown before prices |
| `-p 8484:8484` | The port. Change only the first number, such as `-p 8485:8484` |

Brands, materials and locations are managed in the app itself, under **Settings**.

## Your data

Your spools are stored in `/mnt/user/appdata/filament-tracker`. Don't delete that folder.
Use **Backup** at the bottom of the page now and then and keep the file somewhere safe.
**Restore** replaces everything in the app with that file.

## If something goes wrong

- **"port is already allocated"**: change the port as shown under Settings.
- **"Cannot connect to the Docker daemon"**: turn Docker on in Unraid under **Settings > Docker**.
- **"denied"** or **"unauthorized"**: the package on GitHub is still private. Its owner can change
  that under **Packages > filament-tracker > Package settings > Change visibility > Public**.
- **The page doesn't open**: run `docker logs filament-tracker` to see why.

## Keep it at home

There is no login, so anyone on your network can use it. Don't forward its port to the internet.

## Not using Unraid?

With Docker installed and running, paste this single line into a terminal, then open
http://localhost:8484:

```
docker run -d --name filament-tracker --init --restart always -p 8484:8484 -v filament-data:/data ghcr.io/b-obrien/filament-tracker:latest
```

To update, run `docker pull ghcr.io/b-obrien/filament-tracker:latest`, then
`docker rm -f filament-tracker`, then the line above again. Your spools are kept in a Docker
volume called `filament-data`.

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

## Credits

QR codes are drawn with [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) by
Kazuhiko Arase (MIT licence), included in `static/qrcode.js`.

The font is [M PLUS Rounded 1c](https://fonts.google.com/specimen/M+PLUS+Rounded+1c), under the
SIL Open Font License. See `static/FONT-LICENSE.txt`.
