# The plan

## Stage 1: profiles (done, not yet tried on a badge)

Save, switch, edit, put back. Unloaded apps stay on the badge, in `/apps_off`.

## Stage 2: SD card (done, not yet tried on a badge)

Unloaded apps go to a card if one is in. Copy, compare, write down that the copy is good, and only then delete from the
badge. Room is checked first. The settings and profiles are backed up to the card at each switch, without Wi-Fi.

The user's files go with their app. Backing up only those needs stage 3, which knows which they are.

## Stage 3: the app store

- **Update stored apps**, and loaded ones too if asked. The store's list has a `releaseHash` for each app: compare that
  when it is known. The firmware's own check compares versions as text, and misses 1.9 to 1.10.
- Unpack and check the new copy fully before it takes the old one's place. Keep the old one until the new one has run.
- **Delete and reinstall**, chosen for each app: only the user's files are kept.
- Which files are the user's: write down each file that came with an app, and its hash, when installing it. Whatever is
  new or changed is the user's. For an app installed before, compare with the store's copy if the versions match. If in
  doubt, it is the user's.
- If both the user and an update changed a file, the user's stays, with the new one beside it.
- The store names folders `owner_title`. Apps copied by hand have other names: link each to its store app once, or leave
  it out.

## Later

- Profiles as files on a card, to set up another badge the same way
- Running apps from the card
- Sending a profile to other badges over ESP-NOW

## Found out on the way

If the power goes while LittleFS moves a folder, the next folder in the same place can't be seen until something is
written to the disk. Nothing is lost. So `Badge.settle()` writes first, before a switch is finished or undone.

A card is FAT, which can't rename in one go. So nothing there is renamed while it matters: `busy.json` on the card names a
folder that is partly copied or partly deleted. It must never be written again while it is true: cut off, it would say
nothing, and half an app would look whole.
