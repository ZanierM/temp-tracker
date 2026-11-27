# Global Temperature Tracker

A simple, readable tracker of global temperature. It uses official datasets and updates itself every day.

## How it works
- `index.html` is the whole website, with no build step. It reads `data/data.json`.
- `scripts/update_data.py` downloads the latest data, puts every dataset on the 1850–1900 (pre-industrial) baseline, works out the headline numbers and rewrites `data/data.json`. It uses only the Python standard library.
- `.github/workflows/update-data.yml` runs that script every day at 06:17 UTC and commits any change. The main datasets publish monthly, so most days only the daily ERA5 reading changes.

## Sources
| Dataset | Publisher | Updates |
|---|---|---|
| HadCRUT5 | Met Office Hadley Centre / UEA | Monthly |
| NOAAGlobalTemp | NOAA NCEI | Monthly |
| GISTEMP | NASA GISS | Monthly |
| Berkeley Earth | Berkeley Earth | Monthly |
| ERA5 Climate Pulse | Copernicus / ECMWF | Daily (preliminary) |
| Mauna Loa CO₂ | NOAA GML / Scripps | Monthly |
| Oceanic Niño Index | NOAA CPC | Monthly |

If a source is down, the script tries a fallback mirror or keeps the last good values, so the site never breaks.

## Set up (about 5 minutes)
1. Create a new public repo on GitHub, e.g. `temp-tracker`, and upload everything in this folder (including the hidden `.github` folder).
2. **Settings → Pages**: Source = "Deploy from a branch", Branch = `main`, folder `/ (root)`. Save.
3. **Settings → Actions → General → Workflow permissions**: choose "Read and write permissions". Save.
4. **Actions tab → Update temperature data → Run workflow** to fill in all sources straight away.
5. Your site will be at `https://<username>.github.io/temp-tracker/`.

## Method notes
- Datasets that start after 1850 (GISTEMP, ERA5) are matched to the long datasets over 1991–2020. This is the WMO approach.
- The headline figure is the average of every dataset available for each month, over the latest 12 months.
- "Long-term warming" is the 30-year linear trend evaluated at the present day. "Long-term 1.5°C reached" extends that trend forward. It is a rough guide, not a forecast.
