# PhoneDeck

Tap a button on the phone, and it happens on the PC. Works over the USB cable, no Wi-Fi needed.

## Set up the Xiaomi (once)

1. Settings > About phone: tap **MIUI version** (or **OS version**) seven times.
2. Settings > Additional settings > Developer options: turn on **USB debugging**.
3. Plug the phone into the PC. Use a cable that carries data, not only power.

## Start it

1. Unzip the folder somewhere permanent and double-click **Start PhoneDeck.bat**.
2. On the phone, tick "Always allow from this computer" and tap **Allow**.
3. The deck opens in the phone's browser. Tap **Full screen**.
   If it doesn't open by itself, open Chrome on the phone and go to `localhost:8765`.
4. To get an app icon: Chrome menu > **Add to Home screen**.

The editor opens in your PC browser. Click an empty square to add a button.

To start it with Windows: press Win+R, type `shell:startup`, press Enter, and put a shortcut
to Start PhoneDeck.bat in that folder.

## Voice typing

Add a button with **Voice typing**. Tap it on the phone and talk: the phone turns your speech
into text and the PC types it.

- **Search YouTube, Google...**: when you finish, opens the results page for what you said.
  Nothing is typed, so it works whatever window is in front.
- **New note in Notepad**: opens a new note (saved in `Documents\PhoneDeck notes`), types what
  you say, and saves and closes it when you finish.
- **Type into a program**: opens it (Claude, Word, Discord...) and types into it. Choose whether
  to press Enter at the end.
- **Type wherever the cursor is**: types into whatever window is in front.

Say **"stop typing"** (you can change the words, and give several separated by commas) or tap
**Done** to finish. If you speak Greek, the phone may write English words in its own way
(e.g. "Done" becomes "dan"), so add that spelling too. Say "new line",
"full stop", "comma" or "question mark" for those. The first time, Chrome asks to use the
microphone: tap Allow.

Good to know: Chrome sends the sound to Google to turn it into text, so the phone needs Wi-Fi or
mobile data. If the phone is offline, the button tells you so. The PC only types into the window the dictation started in, and pauses if you click
somewhere else.

## Closing programs from the phone

When a program, folder, file or video you opened with a button has a window open, an **X**
shows in the corner of its button. Tap the X to close it like its own X button. Hold the X for a
second to force it closed, like End task in Task Manager.

- **Folders**: the X closes just that folder, even if it's a tab next to other folders.
- **Files and media** (a song, a video, a PDF...): the X closes the window that opened when you
  tapped the button, or a window showing that file's name.
- **"Save changes?"**: if the program asks something while closing (like Notepad's *Save /
  Don't save / Cancel*), the phone shows the same question and buttons, and your tap answers it
  on the PC. Questions that need typing, like a file name, are left for you on the PC.

## Browser remote (Chrome tabs and a touchpad)

Add a button with **Browser remote** (Chrome, Edge or Brave). Tap it on the phone to get:

- **The open tabs** on the left. Tap one to switch to it, tap **×** to close it. If you have more
  than one browser window, pick it at the top.
- **A touchpad** on the right. Drag to move the mouse pointer, tap to click, tap with two fingers
  to right-click. Drag two fingers, or the striped edge, to scroll. Hold **Click** to drag things.
- **Keys**: Back, Forward, Reload, New tab, Reopen tab, arrows, Space and Enter. These only ever
  go to the browser: if another window is in front, the browser is brought forward first.

PhoneDeck reads the tab names through Windows' accessibility interface, using a hidden PowerShell
window that closes after five quiet minutes. The tab names only go to the phone over the cable.

## Now playing

Add a button with **Now playing**. On the phone it shows the picture and title of what is playing
on the PC (Spotify, YouTube in Chrome, and other players that show in Windows' media box), with a
small play or pause sign. Tap it for a full-screen player: play/pause, previous, next, a position
bar you can drag, and the volume. If Windows does not share the exact volume, the slider turns
into volume - and + buttons.

A **Spotify** button works the same way but follows only Spotify, and opens Spotify on the PC
when tapped. Any Now playing button can do this: in the editor, set the player it follows and
what to open.

## Volume mixer

Add a button with **Volume mixer**. Tapping it opens Windows' volume mixer on the PC (in Settings,
the classic one, or none: you choose in the editor) and a mixer screen on the phone: one slider for
all sound, then one per program that plays sound (Chrome, Spotify, Discord, games...), each with its
icon and a mute button. **Close** on the phone also closes the Windows mixer, if PhoneDeck opened it.

## Screenshots

Add a button with **Screenshot (screen under the mouse)**. It takes a picture of the whole monitor
the mouse pointer is on (only that one, even with several monitors), saves it in
`Pictures\Screenshots` and copies it, so Ctrl+V pastes it.

## OBS

OBS 28 or newer: Tools > WebSocket Server Settings > Enable. Copy the password into
**OBS settings** in the PhoneDeck editor.

## If something doesn't work

- **"No phone found"**: try another cable or USB port, and check USB debugging is on.
- **"Tap Allow on the phone"**: unlock the phone and accept the prompt.
- **Shortcuts do nothing in one program**: that program probably runs as administrator.
  Right-click Start PhoneDeck.bat > Run as administrator.
- **Shortcuts do nothing in a game**: some anti-cheat systems ignore simulated keys.
- **Editing shortcuts** match each program's default keys. If you changed yours, press Record on the button.

## Good to know

- Only this PC and the phone on the cable can reach PhoneDeck. It is not on your network.
- It goes online for two things: Google's USB tool (once, if you don't have it) and website
  icons, which come from Google's icon service.
- Your buttons are saved in `data\config.json`. Copy the `data` folder to back them up.
