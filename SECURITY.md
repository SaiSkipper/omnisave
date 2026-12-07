# Security

## Reporting a problem

Please open a [private security advisory](https://github.com/SaiSkipper/omnisave/security/advisories/new)
instead of a public issue. I'll reply as soon as I can.

## What OmniSave does to stay safe

- **Only four sites.** Links must be `https://` and point at YouTube, Instagram, TikTok or Pinterest
  (exact host match). Everything else is refused before it reaches yt-dlp, so its "download any
  file from any website" mode is never used.
- **Never runs downloads.** "Open file" launches only media files (video, audio, images). Anything
  else is shown in its folder instead.
- **Thumbnails** are fetched only over `https://`, with a size cap and a timeout.
- **No shell.** The one external command (opening Explorer) is started with an argument list.
- **SQL** uses parameterised queries; **settings** with unexpected types fall back to defaults.
- **The Instagram sign-in never sees your password.** It shows Instagram's own page in a private
  browser window (nothing is written to disk) that opens only `https://` pages on instagram.com,
  facebook.com and meta.com. OmniSave keeps only the instagram.com cookies Instagram sets after you
  sign in.
- **The session is encrypted on disk** with Windows DPAPI, so only your Windows account can read it
  (on other systems the file is readable by your user only). It reaches yt-dlp from memory, never as a
  plain-text file, and only for Instagram links. "Sign out" deletes it, and a session Instagram
  rejects is deleted automatically.
- **Your browser login stays local.** When you choose a browser in Settings, yt-dlp reads its cookies on
  your computer only to request the post you asked for. OmniSave never stores or sends them anywhere
  else. On Windows only Firefox is offered: the other browsers lock and encrypt their logins in a way
  yt-dlp can't read.
- **Files stay in your folder.** Folder names for playlists and carousels are built by OmniSave, not
  taken from the site as they are, so a name like `..` or `CON` can't save a file outside the folder
  you chose or break on Windows. Photos are fetched only over `https://`, up to 50 MB each.
- **Dependencies** are checked with `pip-audit` and kept current by Dependabot. Keep yt-dlp updated:
  `pip install -U yt-dlp`.
