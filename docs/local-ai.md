# Set up LM Studio for Photo Cull

Some extra checks, such as **Plane cut off** and **Screenshots and documents**, ask an AI model that runs on your own
computer. For that you need
[LM Studio](https://lmstudio.ai), a free app that runs AI models. You don't need it for anything else in Photo Cull.

Your photos stay on your computer. Setting it up takes a download of several GB.

## 1. Check your graphics card

Open the Photo Cull folder and double-click **Check for local AI**. It looks at your graphics card and tells you which
model suits it. It only reads: it doesn't install, change or send anything.

**Does it say that a driver is missing or not working?** Install the driver first, from the website of the graphics card
or PC maker. Then restart and check again. Without it, models won't load.

**Did Windows show a warning?** Choose **More info**, then **Run anyway**, if you trust where you got Photo Cull.

## 2. Install LM Studio

1. Download it from [lmstudio.ai](https://lmstudio.ai) and install it.
2. Open it, search for the model that the check suggested, and download it.

| Memory on the graphics card | Model | Download |
| --- | --- | --- |
| 10 GB or more | `google/gemma-4-12b-qat` | 7.2 GB |
| 8 GB | `qwen3.5-9b` | 6.6 GB |
| 6 GB | `qwen3.5-4b` | 3.4 GB |

These were tested on one PC, with a 12 GB NVIDIA card. The advice for smaller cards is worked out from the memory each
model used, so it's an estimate. With less than 5 GB, a model
would probably be too slow. Other models that can look at pictures may work too.

## 3. Turn on its local server

In LM Studio, open the **Developer** page and switch the server on. Leave the port at **1234**, and leave the option
to serve on the local network off. Then load the model you downloaded.

Double-click **Check for local AI** again. It should say **Its local server: on**.

## 4. Use it in Photo Cull

1. Open the **Extra checks** tab and press **Install** next to **Plane cut off** or **Screenshots and documents**.
2. Press **Check my photos for this now**.

Keep LM Studio open while Photo Cull is checking.

**Do you turn off your laptop's graphics card to save battery?** Turn it on before you open LM Studio. If LM Studio was
already open, close it completely, including its icon next to the clock, and open it again. Otherwise it may not use the
card, and checking can be many times slower.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| LM Studio isn't answering | Open LM Studio and turn on its local server |
| LM Studio has no model that can look at pictures | Download the suggested model. Not every model can look at pictures |
| No model is loaded | Load the model in LM Studio |
| The model won't load | Check that the graphics driver works (step 1), or choose a smaller model |
| The model is too slow, or checking takes very long | Make sure your graphics card is turned on. Then close LM Studio completely, including its icon next to the clock, and open it again. If it's still slow, the model may not fit on your graphics card: choose a smaller one, and close games and other heavy apps |

After you fix it, check the photos again. Photos that already have an answer aren't asked about twice.
