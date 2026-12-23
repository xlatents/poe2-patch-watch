# PoE2 patch watch

Posts to a Discord channel when Path of Exile 2 is patched, and says whether the game's exe changed.

`watch.py` asks the game's patch server (`patch.pathofexile2.com:13060`) for the current version, as the game does when
it starts. When that is a new one, it reads the first 4 KB of the new `PathOfExile.exe` from the CDN for its build stamp.

**To be told by GitHub too:** Watch > Custom > Releases. Every patch is a release here.

## Who watches

- **GitHub**, always: the workflow `Watch` checks every 5 minutes, later when GitHub is busy.
- **A PC**, faster, while it is on: `watch.py --watch` checks every 15 seconds. When the exe changed it also shows a
  window with an alarm sound.

Any number can run at the same time. A release can be made only once, and only the one who made it posts.

## Setting it up

Python 3.9 or newer, nothing else.

- The channel's webhook is the repository secret `DISCORD_WEBHOOK` on GitHub, and `webhook.txt` on a PC. Whoever has
  that address can post to the channel, so never commit it.
- A PC makes the releases through `gh`, signed in, or with a token in `GITHUB_TOKEN`. Without either it still posts, but
  then a patch can be posted twice.
- On Windows the scheduled task **PoE2 patch watch** runs `watch.py --watch`, and starts it again when it stopped.
  `python watch.py --test` shows a sample alarm. `watch.log` lists what was seen and posted.
  Pause it: `Stop-ScheduledTask "PoE2 patch watch"; Disable-ScheduledTask "PoE2 patch watch"`
