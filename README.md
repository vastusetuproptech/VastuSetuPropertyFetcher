<p align="center"><img src="vastusetu_prop_fetcher/logo.png" alt="VastuSetu, way to your home" width="320"></p>

# VastuSetuPropFetcher

Collects property project details, images, floor plans and documents for a city or state and files them as
`State/City/Locality/ProjectName`. It runs on Windows and macOS, works in the background, and can save to a
shared drive used by several computers.

## Install

You need [Python 3.9 or newer](https://www.python.org/downloads/) and an internet connection.
On Windows, tick **Add python.exe to PATH** in the Python installer.

1. Copy this whole folder to the computer, somewhere you can write to (not `Program Files`).
2. Start it:
   - **Windows:** double-click `VastuSetuPropFetcher.bat`.
   - **macOS:** double-click `VastuSetuPropFetcher.command`. If macOS blocks it, allow it in
     **System Settings > Privacy & Security**. If it says you lack permission, run
     `chmod +x VastuSetuPropFetcher.command` in Terminal once.

The first start installs what it needs into a `.venv` folder here. After that the control page opens in your browser.
The page is only reachable from your own computer.

If you move the folder later, delete `.venv` and start again.

## Use

1. Choose the **State** and **City** (or *All cities*).
2. Tick where to get data from. **Other** shows a box for a website address.
3. Check **Save to**. It is remembered for next time.
4. For a first try, set **Maximum projects per site** to 5.
5. Click **Start collecting**.

**Appearance**, at the bottom left, switches between light and dark. By default it follows your computer.

You can close the page and the program window; the job continues. Start the program again to see progress, or to
**Stop** or **Resume**. The computer must stay awake and online. After a shutdown, click **Resume**: finished projects
are skipped. One job runs at a time on each computer.

**How long it takes.** The program waits 2 seconds between pages so it does not overload the websites. In testing a
project took roughly 10 to 35 seconds. In December 2026 the sites listed these numbers of projects for Pune: Housiey 890,
PropTiger 19,862, MagicBricks 35,894. All of Pune can therefore take many days and a lot of disk space, so begin with one
site or one locality.

## Sources

| Source | How it works |
|---|---|
| Housiey | Automatic: photos, plans, brochure, price sheet, legal documents, details |
| MagicBricks | Automatic: photos, plans, details. Brochures are not downloaded because the site asks for your contact details first |
| PropTiger | Automatic: photos, plans, brochure, details |
| Builder websites | Looked up for each project found on the sites above, when the builder is in `builders.json` and the match is certain |
| 99acres | Blocks automated access. Import pages you save yourself (below) |
| Other | Best effort. A single project page works better than a home page |

The program follows each site's `robots.txt` and does not work around blocks. Files a site asks programs not to download
are listed in `project.json` under `not_allowed_by_robots`. Lodha's image folder is one example.

**Import a 99acres page.** Open the project in your browser, choose *Save page as* > *Web page, complete*, tick
**99acres** in the program, enter the path of the saved `.html` file, the project name and locality, and click
**Import page**. Keep the `..._files` folder next to the `.html` file.

**Add a builder.** Add a line to `builders.json`, for example `"Runwal": "https://www.example.com"`. The name must match the
start of the builder's name as the property sites show it. For one project you can also give the page directly:
`project <property site URL> --builder-url <builder page URL>`.

## Where files go

```
Maharashtra/Pune/Kharadi/LodhaCamelot/
  Images/
    Housiey/      Photos, FloorPlans, MasterPlans, UnitPlans
    MagicBricks/  Photos, SitePhotos, FloorPlans, MasterPlans
    PropTiger/    ...
    99acres/      ...
    Builder/      ...
  Documents/
    Housiey/      brochure, price sheet, payment schedule, Legal/
    PropTiger/    ...
  FloorPlan/      3D files by type, for example GLB/, SKP/, OBJ/
  project.json    details from every source, and the source address of every file
```

- Folders appear only when there is something to put in them.
- Sites sometimes disagree about a project's locality. The same name within 3 km is treated as one project and kept in
  the folder created first. Different projects with the same name get `-2`, `-3` and so on.
- Most sites show 3D plans only in an online viewer. Those links are saved as `virtual_tour` or `online_3d_views`
  in `project.json`. A `.gltf` or `.obj` file may need extra texture files that are not collected.
- Sales contacts' names and phone numbers are not collected.

## Central storage and several computers

Install the program on each computer and set the same **Save to** folder on all of them.

| Storage | What to enter in *Save to* |
|---|---|
| Office shared drive or NAS, Windows | `\\server\Projects` or a mapped drive such as `Z:\Projects` |
| Office shared drive or NAS, macOS | Connect with Finder > Go > Connect to Server, then `/Volumes/Projects` |
| Google Drive, OneDrive, Dropbox | Install that service's desktop app, sign in there, then enter its folder on your computer |

- Give each computer a **different city**. Computers recognise projects others have saved, but two of them saving
  the same project at the same moment can overwrite each other's details or create a second folder.
- If the drive disconnects, the job stops with a message. Reconnect it and click **Resume**.
- Settings, job history and logs stay on each computer in `.vastusetu-prop-fetcher` in your home folder.
- Do not delete the small `.vastusetu-data` file in the data folder. It shows that the drive is connected.

## Watermarks and image rights

Images are saved exactly as published. The program does not remove or regenerate watermarked images, because the marks
show who owns them. Builder websites are often a source of unmarked images, but those belong to the builder too. Get
permission from the owner before publishing any collected image, and check each website's terms before large collections.

## Command line

Everything is also available as commands. On Windows use `VastuSetuPropFetcher.bat` instead.

```bash
./VastuSetuPropFetcher.command collect --city Pune --locality Kharadi --limit 5
```

```bash
./VastuSetuPropFetcher.command project https://housiey.com/projects/lodha-camelot
```

| Command | Purpose |
|---|---|
| `collect --city NAME` or `--state NAME` | Background job. Options: `--sites housiey,magicbricks,proptiger`, `--other URL`, `--locality`, `--limit`, `--delay`, `--no-builder`, `--refresh`, `--foreground` |
| `project URL` | One project page |
| `import FILE --state .. --city .. --locality .. --name ..` | A saved page; add `--site builder` for a builder's page |
| `status`, `logs`, `stop`, `resume` | Follow and control jobs |
| `set-folder PATH` | Save the default data folder |
| `cities` | List the known states and cities |

Add `--output PATH` before the command to use another data folder once. Use `--refresh` to pick up changes to projects
that were already collected. To add a city, edit `STATES` in `vastusetu_prop_fetcher/geo.py`.

## Problems

| Message | What to do |
|---|---|
| `page layout not recognised` | The website changed its design; its reader in `sites.py` needs an update |
| `refused the request` or `rate limiting` | The site is blocking or slowing you. Wait, then resume, or use a larger `--delay` |
| `no confident match` | The builder is not in `builders.json`, or no page clearly matched. Use `--builder-url` |
| `data folder ... is not reachable` | Reconnect the drive, then resume |
| Job shows `interrupted` | The computer was shut down. Click **Resume** |

To run the tests on macOS: `.venv/bin/python -m unittest discover -s tests`
