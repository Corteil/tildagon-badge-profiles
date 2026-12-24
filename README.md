# Badge Profiles

An app for the EMF Tildagon badge. A profile is a name, the apps that are loaded and the badge's settings. Change from
one to another in one go: a few apps for camp, others for the workbench.

**Status: 0.1.0, stage 1 of [the plan](PLAN.md). Tested on a computer only, not yet on a badge.** Try it first with apps
you can afford to lose.

## Install

Copy the folder to the badge as `/apps/badge_profiles` and restart it:

```
mpremote fs mkdir :/apps/badge_profiles
mpremote fs cp __init__.py app.py badge.py metadata.json tildagon.toml :/apps/badge_profiles/
mpremote reset
```

## Use

Up and down pick a line, C chooses it, F goes back.

- **Save as a new one**: the badge as it is now. With no name typed it is "Profile 1" and so on.
- **A profile**: switch to it, pick its apps, save over it, rename or delete it. Deleting one deletes no app.
- **Load, unload apps**: without a profile.
- **Put it back**: as the badge was before the last switch.

You see what will change before it does. Then the badge restarts, so that nothing of an unloaded app stays running.

"changed" beside a profile means that its apps are not the ones loaded now.

## What a profile keeps

- Always: which apps are loaded, and the badge's name, LED pattern and brightness, background, boot animation and time zone
- **Wi-Fi**, if you switch that on for the profile. The password is then in `/badge_profiles/profiles.json` as plain text,
  as it already is in the badge's own `/settings.json`.
- **Apps' settings**, if you switch that on: what apps keep in the badge's settings, as they are at that moment. Switching
  to the profile sets them back to that, high scores included.

## Where things go

An unloaded app's folder moves from `/apps` to `/apps_off` with everything in it. That is quick and safe, but frees no
space. The app store then takes the app for uninstalled. If you install it again there, Badge Profiles asks which of the
two to keep, and puts the other in `/badge_profiles/spare`.

A switch is written down before it starts. If the power goes part way, open the app again to finish it or undo it.
`/badge_profiles/settings.before.json` is a copy of the settings from before the last switch.

If you uninstall this app, move what is in `/apps_off` back to `/apps` first.

## Tests

`python3 tests/test_badge_profiles.py`, or with MicroPython for Linux, where it also cuts the power at every write of a
switch on the badge's kind of filesystem, LittleFS.
