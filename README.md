# Badge Profiles

An app for the EMF Tildagon badge. A profile is a name, the apps that are loaded and the badge's settings. Change from
one to another in one go: a few apps for camp, others for the workbench.

**Status: 0.7.0, all three stages of [the plan](PLAN.md). Works on two badges.** On one with custom firmware: changing
profiles, the SD card, choosing between two cards, updating, deleting and reinstalling apps, the saved list, the library, the compiled app, making a backup, and
restoring one app, the settings or everything from it (not yet on a wiped or another badge). On one with
the badge's ordinary firmware (v2.2.1-rc1), with 0.6.2: opening it, profiles, the store list, and the encryption. Try it first with
apps you can afford to lose.

## Install

From the badge's app store, under Apps. Or copy the folder to the badge as `/apps/badge_profiles` and restart it:

```
mpremote fs mkdir :/apps/badge_profiles
mpremote fs cp *.py metadata.json tildagon.toml :/apps/badge_profiles/
mpremote reset
```

## Use

Up and down pick a line, C chooses it, F goes back. In a list of apps, B saves from anywhere in it, as do the right
arrow and Cloud (F5) on a keyboard.

- **New profile**: the badge as it is now. With no name typed it is "Profile 1" and so on.
  With a keyboard, such as the Keyboard Hexpansion or one on USB, you type the name; without, you pick its letters.
- **A profile** has these:
  - **Activate**: change the badge to it.
  - **Choose apps**: which apps it loads.
  - **Wi-Fi** and **App settings**: whether it keeps those too. See below.
  - **Overwrite**: replace it with the badge's current setup.
  - **Rename** and **Delete profile**. Deleting a profile doesn't delete any apps.
- **Apps**: what you can do without a profile:
  - **Load or unload**: choose which apps are loaded.
  - **Update apps** and **Delete apps**: for apps from the app store, over Wi-Fi. See below.
  - **Unload to**: the SD card, if one is in, or always the badge.
  - **SD card**, when more than one is in: which of them to use. See below.
  - **Move to SD card**: moves unloaded apps from the badge to the card, to free up space.
- **Undo last change**: puts the badge back as it was before.

If a profile would unload Dev Remote or Home Sweet Home, you are asked first: a profile from before you installed them
doesn't have them. **Keep, add to profile** puts that right for good. Undo asks too.

You see what will change before it does. Then the badge restarts, so that nothing of an unloaded app stays running.
Moving unloaded apps to the card needs no restart.

Beside a profile, "in use" means the badge is set to it. "changed" means it was, but different apps are loaded now.

## What a profile keeps

- Always: which apps are loaded, and the badge's name, LED pattern and brightness, background, boot animation and time zone
- **Wi-Fi**, if you switch that on for the profile. The password is then in `/badge_profiles/profiles.json` as plain text,
  as it already is in the badge's own `/settings.json`.
- **App settings**, if you switch that on: what apps keep in the badge's settings, as they are at that moment. Switching
  to the profile sets them back to that, high scores included.

## Where things go

An unloaded app's folder moves from `/apps` with everything in it, your files too:

- **To an SD card**, if one is in: `badge_profiles/apps` on the card. Each file is copied and compared before the app is
  deleted from the badge. The card needs an SD hexpansion whose app mounts it as `/sdcard`, or a name that starts with that,
  such as [this driver](https://github.com/Corteil/tildagon-sd-driver).
- **Else to `/apps_off`** on the badge. That is quick, but frees no space.

**With more than one card in**, you choose which to use the first time one is needed: for unloaded apps, the library, the
files kept from deleted apps, and backups. It is remembered by a number on the card, so it can be in any port. If it isn't in,
and more than one other is, you are asked again. Apps are loaded from any card that is in. If the card in use comes out
during the work, that stops; it never goes on with another. Of two cards that are copies of each other, only one can be used.

If a profile needs an app from a card that isn't in, the app says so and changes nothing. If there isn't room, too.
Leave the card in until the badge restarts. If it comes out, put it back and open the app again.

At each switch with a card in, the badge's settings and the profiles are backed up to it, as
`badge_profiles/backup-<the badge's number>.json`, without any Wi-Fi details. That is without the apps: see Backup.

The app store then takes the app for uninstalled. If you install it again there, Badge Profiles asks which of the
two to keep, and puts the other in `badge_profiles/spare`, on the badge or the card.

A switch is written down before it starts. If the power goes part way, open the app again to finish it or undo it.
`/badge_profiles/settings.before.json` is a copy of the settings from before the last switch.

If you uninstall this app, load your apps again first, or move them back to `/apps` yourself.

## Updating, deleting and reinstalling

**Update apps**, under **Apps**, has each of your apps that came from the app store, loaded or not.
Update one or all of them, or reinstall one, even one you deleted. F stops it at any time until the new copy goes in.

- **An update** is downloaded, checked and built beside the old copy, with your files in it, and then takes its place. If
  anything goes wrong before that, nothing has changed. It needs room on the badge for both copies for a moment, even for an
  app on a card.
- **The store's list is saved** on the badge, so Update apps, Delete apps and Add apps open at once and with no Wi-Fi. Once a day,
  opening Update apps or Add apps asks the store again, if the badge is on Wi-Fi; if that fails you get the saved list. Nothing is
  asked while the app isn't used. **Refresh list** asks it now, for new releases or for apps installed since. Before an update or a download the store is always asked, so you get its newest release.
- **Delete apps**: an app that was installed or updated from here can be deleted with no Wi-Fi.
  For any other the store is asked first, to know which files are yours.
- **Deleting** an app keeps your files, on the SD card if one is in, else on the badge. Install the app again from here and
  they go back in. The app store itself doesn't know about them; if you use that, "Reinstall" here puts them back.

- **Library**, there when an SD card is in, has the apps you have downloaded: each one that you install or update with the card
  in is kept on it, just the newest copy. They install with no Wi-Fi, also on another badge. **Add apps** downloads the newest
  release of apps you have, and leaves the badge as it is. **Remove from card** doesn't touch the app on the badge.

Which files are yours? Each app installed from here has a list of the files it came with. Any file that is new or changed
since then is yours, and it stays. Code that you changed gives way to the new code, and yours goes to
`badge_profiles/aside`, on the card or the badge.

The app store leaves no list. If its version is the one you have, the store's copy does as well. If not, nobody can tell who
changed a file that differs from the new one: the new one is used, and the old one goes to `aside` unless it is code. So
settings that an app keeps in a file it came with can go back to the start at the first update. You are told how many files
were set aside.

Not covered: apps copied to the badge by hand under another name, backgrounds and patterns, and Badge Profiles itself. Like
the badge's own app store, the download doesn't check the server's certificate.

## Backup

**Backup**, there when an SD card is in, copies the apps on the badge with their files, the settings and the profiles to the card,
in `badge_profiles/backups`. It keeps one for each badge: the old one goes when the new one is whole. It leaves out apps that are
already on a card, and Badge Profiles itself. **Restore** puts back everything, the settings and profiles, or one app; what was
changed since is lost, and apps that aren't in the backup stay. On a badge that was wiped, install Badge Profiles first.

The Wi-Fi details, with the password, are only in it if you give a passphrase, and then encrypted (PBKDF2, AES-256 and
HMAC-SHA256). The passphrase isn't kept anywhere, so without it they can't be read again, by you either. Someone who has the
card can try to guess it: use several words. **The rest isn't encrypted.** An app may keep a password in its own files or
settings, and that is on the card as it is on the badge.

## Less room on the badge

`python3 tools/build.py --mpy-cross PATH` compiles the app into `build/badge_profiles`: 40 KB on the badge, not 92. It needs
the mpy-cross of MicroPython 1.28. Remove the old `.py` files from `/apps/badge_profiles` (but not `__init__.py`), as they would run
instead.

## Tests

`python3 tests/test_badge_profiles.py`, or with MicroPython for Linux, where it also cuts the power at every write of a
switch, an update and a delete, to the badge (LittleFS) and to a card (FAT).
