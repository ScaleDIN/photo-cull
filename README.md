# Photo Cull

Photo Cull helps you clear out a large photo collection. It finds photos that are out of focus or shaken, and
photos that are duplicates. It shows them to you in your browser and lets you choose which to keep.

- **You decide.** Nothing is marked for removal until you choose it.
- **You can add extra checks,** such as [finding overexposed photos](#add-extra-checks).
- **You can ask an AI for suggestions.** It's optional, and [works with the assistant you already use](#get-suggestions-from-an-ai-assistant).
- **Nothing is deleted.** Photos you remove are moved to a separate folder, and you can put them back.
- **It's private.** Everything runs on your own computer. Your photos are not uploaded anywhere.
  The first start downloads what the app needs. After that, it asks GitHub for a newer version when it starts, and for
  the list of extra checks when you open that tab. Nothing about you or your photos is sent.

![The Out of focus tab, showing the four softest photos with Keep and Remove buttons](docs/out-of-focus.jpg)

## Get started

You need a Windows 10 or 11 PC and an internet connection for the first start. You don't need a GitHub account.

1. **[Download Photo Cull](https://github.com/ScaleDIN/photo-cull/archive/refs/heads/main.zip).** You get a ZIP file.
2. **Unzip it.** Right-click the ZIP file, choose **Extract All**, then **Extract**.
3. **Start it.** Open the new folder, then the folder inside it, and double-click **Start Photo Cull**. A black window
   opens. The first time, it downloads what the app needs, which can take a few minutes. Then your browser opens.
4. **Choose your photos.** Press **Choose folder**, pick a folder, and press **Check these photos**.

Try a folder with a few hundred photos first.

**Did Windows show a warning?** Windows warns about apps downloaded from the internet that it doesn't recognise. If you
trust where you got Photo Cull, choose **More info**, then **Run anyway**, or just **Run**.

**To close the app,** close the black window. **To open it again,** double-click **Start Photo Cull**. Your choices are
kept.

**To remove the app,** delete its folder. If you moved photos and want them back, press **Put back** first.

## Sort your photos

### 1. Out of focus

The blurriest photos come first. Move the slider right to see more photos, or left to see only the worst ones.
Choose **Keep** or **Remove** for each photo.

Photos blurred by camera shake or movement are here too. They have a yellow note: **Looks shaken or blurred**.

Some photos are too dark or too plain to judge, such as very thick fog or an empty sky. Tick
**Show only the photos that couldn't be judged** to see them.

### 2. Duplicates

Similar photos are shown in groups: exact copies, smaller versions and shots taken in a burst. The sharpest one is
suggested as the photo to keep. If they are about equally sharp, the larger one is suggested.

![The Duplicates tab, showing a burst of three photos with the sharpest marked Keep and the others Remove](docs/duplicates.jpg)

A yellow note on a group tells you to look more closely:

- **Something moved:** the photos show different moments, such as a bird taking off. The app can't tell which moment you
  want, so it suggests nothing and shows them in the order you took them. Keep your favourites, then press
  **Remove all except the ones I kept**.
- **Different brightness:** you may have taken these on purpose to combine later.
- **Different sizes or folders:** one of the photos may be an edited version.

**Accept all suggestions on this page** skips these groups, and any group you have already started.

### 3. Remove

Check your choices, then press **Move**. The photos go to a folder named `_PhotoCull_Removed` inside the folder you
chose.

- **To undo:** press **Put back**. It returns every photo that was moved from this folder. Leave the file
  `put-back-list.jsonl` in `_PhotoCull_Removed`: it says where each photo came from.
- **To free up space:** delete `_PhotoCull_Removed` yourself when you are sure. That can't be undone in the app.

## Add extra checks

Photo Cull can look for other things too. These checks are optional, and you choose which ones to install.

![The Extra checks tab, with an Install button next to the Overexposed check](docs/extra-checks.jpg)

1. Open the **Extra checks** tab.
2. Press **Install** next to the ones you want.
3. Press **Check my photos for this now**, or choose a folder first if you haven't yet. Your choices are kept.

When it's done, open **Extra checks** again. The photos with the lowest scores come first, just like in **Out of focus**,
and you choose **Keep** or **Remove**. To turn a check off or uninstall it, press **Add or remove checks**.

| Check | What it finds |
| --- | --- |
| Overexposed | Photos with large pure white areas, such as a burnt-out sky |
| Soft planes | Airshow photos where the plane is out of focus or smeared by hot air |
| Plane cut off | Airshow photos where a plane runs out of the frame. It needs [LM Studio](docs/local-ai.md), a free app that runs AI models on your own computer |
| Screenshots and documents | Screenshots, and photos of screens, documents and receipts. It needs [LM Studio](docs/local-ai.md) too |

New checks, and new versions of the ones you have, appear in the same place.

You can also [write your own](catalog/README.md). If someone gives you one, only use it if you trust them: it is a program
that can do anything on your computer.

## Get suggestions from an AI assistant

Photo Cull judges sharpness. It can't tell which photo has the best moment, pose or expression. If you'd like help with
that, you can ask any AI assistant that can look at pictures, such as ChatGPT, Claude or Gemini. This is optional.

1. Open **2. Duplicates** and press **Save a summary for an AI assistant**. This saves a text file named `summary.md` and
   one or more pictures named `sheet-01.jpg`, `sheet-02.jpg` and so on. The app shows you which folder they are in.
2. Give all of those files to your AI assistant and ask: **"Which photos should I keep?"** The text file already explains
   what to do.
3. Go back to Photo Cull, find each group by its number, and choose **Keep** or **Remove** yourself.

Good to know:

- Photo Cull sends nothing itself. If your AI assistant is online, the files you give it leave your computer. They
  include small copies of your photos, file names and the folder's location.
- The summary covers only groups you haven't finished.
- The pictures are small, so the assistant may miss closed eyes or slight blur. Open the photo to check before you
  remove it.

## Look closely at a photo

Click any photo to open it. In a duplicate group, press Z to zoom in, then use the arrow keys to compare the same spot in
each photo.

![The photo viewer, with buttons for previous, next, zoom, keep, remove and close](docs/viewer.jpg)

| Key | What it does |
| --- | --- |
| ← → | Previous or next photo |
| Z | Zoom in to full size, or back out |
| K | Keep |
| R | Remove |
| Esc | Close |

## Questions

**What does the sharpness number mean?**
It goes from 0 to 100, and higher is sharper. Most sharp photos score above 55, and clearly blurred ones score below 40.
A photo that looks shaken gets a lower score and a yellow note.
Only the sharpest parts of a photo count, so a sharp person in front of a blurred background scores well.

**Which files does it check?**
JPG, HEIC, PNG, TIFF, WebP, BMP and common RAW files, including ARW, CR2, CR3, NEF, RAF, DNG, ORF and RW2.
It does not check videos.

**Does it use the RAW or the JPG?**
The JPG, if there is one next to the RAW. If you only shoot RAW, it uses the preview that the camera stores inside the
RAW. Many cameras store a full-size one, which works just as well. Some store a small one, and then slight focus misses
are harder to see. If a photo is too dark to judge, the app develops the RAW with more brightness and checks again.
Your files are never changed.

**What happens to RAW and JPG pairs?**
Files with the same name in the same folder count as one photo. If you remove it, the RAW, the JPG, any settings files
(XMP or AAE) and any video clip with that name (as in a Live Photo) all move together.

**Why were my star photos skipped?**
They get low sharpness scores and look like duplicates of each other. Folders whose names start with "Astro" are skipped
unless you change this under **Skip some folders**.

**How long does checking take?**
It depends mostly on how fast your drive is. A large folder on a network drive can take hours. You can press **Stop**,
or close the app, and check the same folder later to continue.

**Where are my choices saved?**
In the `data` folder next to the app, along with small copies of your photos for display. If you delete `data`, you lose
your choices, but you can still put moved photos back: choose the same folder, press **Check these photos**, open
**3. Remove** and press **Put back**. This needs version 9 or newer. If you moved photos with an older version, check that
folder once more before you delete `data`.

**A photo was judged wrongly. How can I find out why?**
Each time it checks photos, the app writes what it measured to `data\check-log.jsonl`. Send that file along if you
report a problem. It contains the names of your folders and photos, but no pictures. The app never sends it anywhere.

**I closed the app. How do I put photos back?**
Start it again, choose the same folder and press **Check these photos**. Photos already checked are not checked again.
Then open **3. Remove** and press **Put back**.

**Some photos couldn't be opened. Is that a problem?**
They may be damaged or an unusual type. It leaves them where they are.

**How do I get a newer version?**
When there is one, the app shows a line at the top of the page. Press **Update**. Your choices are kept, and the page
comes back by itself. After some updates, the app checks your photos again.

If you never see that line, your copy may be too old to update itself. Download the app again and unzip it to a new
folder. To keep your choices, close the app and copy the `data` folder from the old folder to the new one.

**What can it miss?**
These are easy to miss: slight camera shake, one blurred person in an otherwise sharp photo, and a blurred subject in
front of a plain background, such as a bird in flight. Burst photos may not be grouped if the view changed a lot between
shots. Check a photo yourself before you remove it.

## For developers

| File | What it does |
| --- | --- |
| `app/photo_cull.py` | Starts the app and the local web server |
| `app/library.py` | Scans folders, saves choices, moves photos and puts them back |
| `app/analyze.py` | Measures sharpness and finds similar photos |
| `app/page.html` | The page you see in the browser |
| `app/update.py` | Looks for a newer version and installs it |
| `app/plugins.py`, `app/plugin_host.py` | Installs and runs extra checks |
| `Check for local AI.cmd`, `app/local_ai.ps1` | Suggests an AI model that suits the graphics card |
| `catalog/` | The extra checks people can install, and [how to write one](catalog/README.md) |
| `app/version.json` | The version number and a short note about what changed |

Run `Start Photo Cull.cmd` once to install everything, then run the tests with
`python\tools\python.exe -m unittest discover app`. To see the start options, run `"Start Photo Cull.cmd" --help`.
To offer a change to everyone, raise the number in `app/version.json` and push to `main`. A copy with a `.git` folder
never updates itself. If there is a `.venv` folder, the start file uses that instead of its own copy of Python.

## License

[MIT](LICENSE)
