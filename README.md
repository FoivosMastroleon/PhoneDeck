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

- **Say it, then choose where** (one button for everything): talk, say your finish word, and the
  phone shows where it goes: **Send here** (types it in the window in front and presses Enter),
  **Type here** (no Enter), Google, YouTube, Spotify, Images, **Ask Claude** (opens claude.ai in
  the browser and sends it), Discord, Messenger or Instagram (the chat that is open on the PC),
  **Save a note**, or **Reply to** a message that just came in. Start with the place to skip the
  choice: "YouTube lofi music", "Google weather Athens", "Claude what is...". Nothing reaches the
  PC until you pick.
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

**Two languages (e.g. English and Greek):** the phone listens in one language at a time, so put
both in the button's **Language you speak**, separated by a comma: `en-US, el-GR`. The voice
screen then shows the language at the top: tap it to switch, or just say "Greek" / "Ελληνικά" or
"English" / "Αγγλικά" (that word isn't typed). The phone remembers the last one you used.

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

## Phone as the PC's microphone

Add a **Phone as the PC microphone** button. Tap it and the phone's microphone becomes the PC's
microphone, for Discord, games, calls and everything else; a bar at the top of the phone shows
it's on, with **Mute** and **×** (stop). Tapping the button again also mutes and unmutes. The PC's
own sound keeps playing from your speakers.

It needs **VB-CABLE**, a free virtual cable from [vb-audio.com/Cable](https://vb-audio.com/Cable/):
PhoneDeck plays the phone's sound into "CABLE Input", and apps hear it from "CABLE Output". While
it's on, PhoneDeck makes CABLE Output the PC's default microphone and puts the old one back when
it stops (also after a crash, the next time PhoneDeck starts). Untick that in the editor to pick
CABLE Output yourself in each app. Keep the deck open on the phone while you talk: Android may
stop the microphone when the page is hidden.

## Idle screen (a desk clock)

When the phone hasn't been touched for a while, it shows a big clock and the date, the song or
video playing on the PC, and the graphics card temperature with how busy the CPU and GPU are.
Touch it to get your buttons back (that touch doesn't press anything). In the editor, press
**Idle screen** at the top to choose after how long it shows (or turn it off), pick a background
picture (a wide one, the phone is sideways), how dark the picture is made, and what it shows.
When a **YouTube video** plays on the PC, the video itself plays big on the idle screen, silent
(the sound stays on the PC's speakers) and in step with the PC: pause it there and it pauses
here. It uses the phone's internet like watching YouTube would; untick it in the Idle screen
settings if you don't want that. A few videos aren't allowed outside YouTube: then the picture shows.
It doesn't come on over the player, the PC status, screen mirroring or other open screens.
Only the graphics card temperature is shown: Windows doesn't give the CPU temperature without
installing a driver.

## Touchpad for what you open

After a button opens a program, game, folder, file or website, the phone shows a touchpad for it:
drag to move the mouse, tap to click (two fingers for right-click), drag the striped edge to
scroll, and hold **Click** to drag. On the left are keys (Esc, Tab, ⌫, Page up/down, F11...) and a
box to type into it; keys and typing go to what the button opened, which is brought to the front
first. **Close** returns to your buttons. Don't want it for a button? Untick **Open the touchpad on
the phone after it opens** in the editor.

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
into volume - and + buttons. When it is a YouTube video, the player shows the video itself,
silent and in step with the PC, in place of the picture.

How PhoneDeck knows which video: it finds the YouTube tab with that title and reads its address.
If that tab is behind another tab, it asks YouTube's search for the title and channel and only
uses a result with the same title, or the same channel and length.

A **Spotify** button works the same way but follows only Spotify, and opens Spotify on the PC
when tapped. Any Now playing button can do this: in the editor, set the player it follows and
what to open.

## Volume mixer

Add a button with **Volume mixer**. Tapping it opens Windows' volume mixer on the PC (in Settings,
the classic one, or none: you choose in the editor) and a mixer screen on the phone: one slider for
all sound, then one per program that plays sound (Chrome, Spotify, Discord, games...), each with its
icon and a mute button. **Close** on the phone also closes the Windows mixer, if PhoneDeck opened it.

## See the PC screen on the phone

Add a button with **See the PC screen**. Tap it on the phone to see one of your screens live (pick
Screen 1, 2 or 3 at the top). Pinch to zoom in on small text.

- **Watch**: only look, e.g. a walkthrough video on your second screen while you play.
- **Tap to click**: your taps click on the PC, hold for a right click, swipe to scroll. Esc,
  Enter and Alt+Tab buttons are there too.
- **Close a window**: tap a window, like a popup that came up while you play, and it closes as
  if you clicked its X. If it asks "Save changes?", the phone shows the question.
- **To phone**: tap a message that popped up on the PC (Facebook, Messenger, Instagram,
  WhatsApp, Discord, Viber, or any web page). The PC opens it, PhoneDeck notes where it leads,
  closes the browser tab that opened (only a new one) and puts your game back in front. Then the
  phone offers to open it in its own app, through the USB cable, or in the phone's browser.
- **Sharp / Fast**: sharper picture, or more pictures per second. **Hide bar** gives the whole
  phone screen to the picture; tap ☰ to bring the bar back.

There is no sound: the sound stays on the PC. Clicking on another screen moves the PC's focus
there, so a full-screen game may minimise.

## Message bubbles (Facebook, Messenger, Instagram)

When a Facebook, Messenger or Instagram message reaches the PC (as a Windows notification, from
Chrome, Edge or their apps), the phone shows it as a chat bubble: a round head with the sender's
photo and a short preview. Tap the head to read the messages, then **Open in Messenger /
Instagram** to continue on the phone in its app (through the USB cable), or ✕ to dismiss.

**Reply** answers by voice without leaving your game: say your answer and your finish word. The
PC opens messenger.com (or instagram.com) in a new tab, opens the chat of the person who wrote,
types your answer and sends it, closes the tab and brings your game back. It only sends if it
finds that person's chat by their exact name and the chat's header shows that name; otherwise it
sends nothing and tells you to open it on the phone. The website must be signed in in Chrome on
the PC.
Nothing else is read: other apps' notifications are ignored. This works during games too,
because Windows keeps the notifications even when it hides them.

## PC status, speed test, power

- **PC status**: the button shows CPU, memory and graphics card temperature. Tap it for details
  on the phone: each processor core, memory, graphics card (use, temperature, video memory,
  power), network speed, disks and the busiest programs. Windows doesn't share the
  processor's temperature without extra software, so that one isn't shown.
- **Speed test**: tap it to measure the PC's internet (ping, download, upload) with
  Cloudflare's free speed test server. The button then shows the last result.
- **Lock, Sleep, Restart, Shut down, Sign out**: the phone always asks "Are you sure?" first.
  Programs with unsaved work may still ask on the PC.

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
