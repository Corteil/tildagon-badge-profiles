# The plan

## Stage 1: profiles (done, not yet tried on a badge)

Save, switch, edit, put back. Unloaded apps stay on the badge, in `/apps_off`.

## Stage 2: SD card (done, not yet tried on a badge)

Unloaded apps go to a card if one is in. Copy, compare, write down that the copy is good, and only then delete from the
badge. Room is checked first. The settings and profiles are backed up to the card at each switch, without Wi-Fi.

The user's files go with their app. Backing up only those needs stage 3, which knows which they are.

## Stage 3: the app store (done, not yet tried on a badge)

Updates for loaded and unloaded apps, and delete and reinstall with the user's files kept. How it tells whose a file is, is
at the top of `installer.py`.

Different from the first plan: the old copy isn't kept until the new one has run, as the app can't tell whether it has.

## Later

- Profiles as files on a card, to set up another badge the same way
- Running apps from the card
- Linking an app copied by hand to its store app
- Going back to the version before an update, with the old copy kept on the card
- Sending a profile to other badges over ESP-NOW

## Found out on the way

If the power goes while LittleFS moves a folder, the next folder in the same place can't be seen until something is
written to the disk. Nothing is lost. So `Badge.settle()` writes first, before a switch is finished or undone.

A card is FAT, which can't rename in one go. So nothing there is renamed while it matters: `busy.json` on the card names a
folder that is partly copied or partly deleted. It must never be written again while it is true: cut off, it would say
nothing, and half an app would look whole.

The store writes `metadata.json` and `tildagon.json` into an app and removes `tildagon.toml`, so those are never the user's.
For apps on GitHub its `releaseHash` is the commit, which is also in the download; for those on Codeberg it is a tag.
