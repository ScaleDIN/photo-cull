# Photo Cull

Photo Cull helps you clear out a large photo collection. It finds photos that are out of focus and photos that are
duplicates, shows them to you in your browser, and lets you choose which to keep.

- **You decide.** Nothing is marked for removal until you choose it.
- **Nothing is deleted.** Photos you remove are moved to a separate folder, and you can put them back.
- **It's private.** Everything runs on your own computer. Your photos are not uploaded anywhere.

![The Out of focus tab, showing the four softest photos with Keep and Remove buttons](docs/out-of-focus.jpg)

## Get started

You need Windows and [Python](https://www.python.org/downloads/) 3.12 or newer.

1. On the GitHub page, choose **Code**, then **Download ZIP**, and unzip it.
2. Double-click `start.cmd`. The first start needs the internet and takes a little longer, because it installs what it
   needs into the same folder.
3. Your browser opens. Type the full path of a photo folder, such as `D:\Photos\2024`, and press **Scan folder**.

Try a folder with a few hundred photos first. To stop the app, close the black window.

## Sort your photos

### 1. Out of focus

The softest photos come first. Move the slider right to see more photos, or left to see only the worst ones.
Choose **Keep** or **Remove** for each photo.

Some photos are too dark or too plain to judge, such as fog or an empty sky. Tick
**Show only the photos that couldn't be judged** to see them.

### 2. Duplicates

Similar photos are shown in groups: exact copies, smaller versions and shots taken in a burst. The sharpest one is
suggested as the photo to keep. If they are about equally sharp, the larger one is suggested.

![The Duplicates tab, showing a burst of three photos with the sharpest marked Keep and the others Remove](docs/duplicates.jpg)

Three labels tell you to look more closely:

- **Something moved:** the photos show different moments, such as a bird taking off. The app can't tell which moment you
  want, so it suggests nothing and shows them in the order you took them. Keep your favourites, then press
  **Remove all except the ones I kept**.
- **This may be a bracket:** the photos have different brightness. You may have taken them on purpose to combine later.
- **One may be an edit:** the photos have different sizes or are in different folders.

The button that accepts all suggestions on the page skips groups with these labels.

**Want a second opinion?** Press **Save a summary for an AI assistant**. It saves a short text file and preview sheets of the
groups you haven't finished in the `review` folder next to the app. Nothing is sent anywhere. You can then give
those files to any AI tool that can read images. The summary tells it what to do. If the tool runs online, the files you
give it leave your computer.

### 3. Remove

Check your choices, then press **Move**. The photos go to a folder named `_PhotoCull_Removed` inside the folder you
scanned.

- **To undo:** press **Put back**. It returns every photo that was moved from this folder.
- **To free up space:** delete `_PhotoCull_Removed` yourself when you are sure. That can't be undone in the app.

## Look closely at a photo

Click any photo to open it. In a duplicate group, zoom in and then use the arrow keys to compare the same spot in each
photo.

![The photo viewer, with buttons for previous, next, 100% zoom, keep, remove and close](docs/viewer.jpg)

| Key | What it does |
| --- | --- |
| ← → | Previous or next photo |
| Z | Zoom to 100%, or back to fit |
| K | Keep |
| R | Remove |
| Esc | Close |

## Questions

**What does the sharpness number mean?**
It goes from 0 to 100, and higher is sharper. Most sharp photos score above 55, and clearly blurred ones score below 40.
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
unless you change **Folders to skip**.

**How long does a scan take?**
It depends mostly on how fast your drive is. A large folder on a network drive can take hours. You can press **Stop**,
or close the app, and scan the same folder later to continue.

**Where are my choices saved?**
In the `data` folder next to the app, along with small copies of your photos for display. If you delete `data`, you lose
your choices and the **Put back** button. Photos you already moved stay in `_PhotoCull_Removed`.

**I closed the app. How do I put photos back?**
Start it again and scan the same folder. Photos already checked are not checked again.

**Some files are listed as unreadable. Is that a problem?**
The app could not open them, so they may be damaged or an unusual type. It leaves them where they are.

**What can it miss?**
Photos blurred by camera shake are harder to detect than photos that are out of focus. Burst photos may not be grouped if
the view changed a lot between shots. Check a photo yourself before you remove it.

## For developers

| File | What it does |
| --- | --- |
| `photo_cull.py` | Starts the app and the local web server |
| `library.py` | Scans folders, saves choices, moves photos and puts them back |
| `analyze.py` | Measures sharpness and finds similar photos |
| `page.html` | The page you see in the browser |

Run `start.cmd` once to install everything, then run the tests with `.venv\Scripts\python.exe -m unittest`.
To see the start options, run `start.cmd --help`.

## License

[MIT](LICENSE)
