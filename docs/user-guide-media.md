# User guide pictures

One script takes every screenshot and GIF in the [user guide](user-guide/README.md). Run it again after changing how the app looks.

```bash
make user-guide-media              # All of them, in about 75 seconds
make user-guide-media only=chat    # Only those with "chat" in their name
```

It needs what `make run-combined` and `make test-e2e` need (`make install-dev`, `make frontend-install`, and
`npx playwright install chromium` in `frontend_chat/`), and [ffmpeg](https://ffmpeg.org). Files go to `docs/media/user-guide/` and
replace the old ones. Look at them before committing.

- **The app:** the script starts its own copy on port 8147, with synthetic data in memory, and stops it at the end.
- **Chat answers** are written in the script, because mock mode has no realistic ones. They're real answers from the live model about
  the same records, shortened. If the synthetic data changes, change them too.
- **The internet** is needed only for the `charts-outside` pictures, which open the public SMART sandbox. If a picture can't be
  taken, the script names it, takes the rest and exits with an error.
- **The address** under each growth chart is changed to the live site's, since that's what readers see.

## Adding a picture

In [`scripts/user-guide-media.mjs`](../scripts/user-guide-media.mjs), add a `shot(page, name, {part, mark})` to one of the
`screenshots(...)`: `part` is what to crop to and `mark` is what to outline. For a GIF, add a `gif(name, who, address, steps)`. If it
adds data to the record, put its name in `LAST` too, so that the new data isn't in other pictures.

In the guide, put a GIF in a collapsed section, with the blank lines, or GitHub won't show it:

```markdown
<details>
<summary>Video</summary>

![What it shows](../media/user-guide/home-labs-video.gif)

</details>
```
