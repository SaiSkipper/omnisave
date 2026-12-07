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
- **Your login stays local.** When you choose a browser in Settings, yt-dlp reads its cookies on your
  computer only to request the post you asked for. OmniSave never stores or sends them anywhere else.
- **Dependencies** are checked with `pip-audit` and kept current by Dependabot. Keep yt-dlp updated:
  `pip install -U yt-dlp`.
