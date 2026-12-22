# Extra checks for Photo Cull

Each folder here is a plugin: one extra check that people can install from the **Folder** tab, under **Extra checks**.
A plugin looks at one photo at a time and gives it a score and a short note. Photo Cull does the rest: the list, the
slider, the notes on photos, and **Keep** and **Remove**. It never gives a plugin a way to mark or move photos.

## Write your own

You need to know a little Python. Copy the [`overexposed`](overexposed) folder into the `plugins` folder next to the app
(make that folder if it isn't there), and give the copy a new name, such as `too-dark`. Then change its two files.

**`plugin.json`** describes the check:

| Field | Meaning |
| --- | --- |
| `key` | The same as the folder's name: small letters, digits, `-` and `_` |
| `title` | The name people see |
| `about` | One to three plain sentences: what it finds, and what it gets wrong |
| `version` | Raise it when scores change. Photos are then checked again |
| `api` | `1` |
| `limit` | Photos that score below this get a note. 40 if you leave it out |

**`check.py`** contains one function:

```python
def check(photo):
    return score, note
```

- `score` goes from 0 (worst) to 100 (fine). The lowest scores are shown first.
- `note` is a few words shown on the photo, such as "12% of the photo is pure white".
- Return `None` instead if the photo can't be judged.

| `photo.` | What it is |
| --- | --- |
| `pixels` | The picture as a NumPy array: rows, columns, then red, green and blue from 0 to 255. The longest side is 3200 pixels at most |
| `name` | The file name |
| `width`, `height` | The size of the original photo |
| `taken` | When it was taken, in seconds since 1970 by the camera's clock, or `None` |

You can use NumPy, OpenCV (`cv2`) and Pillow, and any other files you put in the folder.

Reload the page, tick your check under **Extra checks**, and press **Check these photos**.

**If something goes wrong,** look in `data\plugin-<key>.log`. Anything you `print` goes there too. The plugin runs in a
program of its own, so a mistake can't stop Photo Cull. If it fails on three photos in a row, or takes more than 30
seconds on each, it is stopped until the next check.

Try it on a few hundred real photos and look closely at what it flags. A check that is often wrong about good photos is
worse than none.

## Add one to the list

Everyone who uses Photo Cull can install what is in this list, and a plugin can do anything on their computer. Read all
of its code before you add it.

1. Put its folder here.
2. Run `python catalog/make_index.py`. It updates `index.json`, the list that the app shows. The app uses the checksums
   in it to make sure that downloads are complete.
3. Run the tests, then push to `main`. The app itself doesn't need a new version number.
