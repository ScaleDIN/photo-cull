# Photo Cull

Review blurry and duplicate photos in the browser and set aside the ones you don't want.
Everything runs on this computer, and nothing is ever deleted.

Double-click `start.cmd`, enter a folder and press **Scan folder**. Then work through the tabs:

1. **Out of focus:** softest photos first. The sharpest areas are what count, so a sharp subject on a
   soft background passes. Underexposed photos are brightened first, and those too dark or too plain to judge
   are listed separately.
2. **Duplicates:** copies, resized versions and burst frames, with the sharpest suggested as the keeper.
   Groups with different exposures are labelled as possible brackets, and different sizes or folders as
   possible edits. The bulk button skips both.
3. **Remove:** moves marked photos to `_PhotoCull_Removed` inside the scanned folder. **Put back** undoes it.
   Delete that folder yourself when you're sure.

RAW, JPG and sidecar files with the same name in the same folder are treated as one photo.
Scans can be stopped and continued. Results and choices are kept in `data/`.

Tests: `.venv\Scripts\python.exe -m unittest`
