# Media Extractor

Nga linku i një postimi publik në audio ose video, në kompjuterin tënd. YouTube, Instagram, TikTok, X, Facebook e të tjera.

- **Audio:** MP3, M4A, AAC, OPUS, OGG, FLAC, WAV, ALAC
- **Video, me zë ose pa zë:** MP4, WEBM, MKV, MOV, AVI, FLV

## Shkarko

| Pajisja | Skedari |
|---|---|
| Mac (macOS 12 ose më i ri) | [Media-Extractor-Mac.dmg](dist/Media-Extractor-Mac.dmg) |
| Windows 10 ose 11, 64-bit | [Media-Extractor-Windows.zip](dist/Media-Extractor-Windows.zip) |
| Linux 64-bit | [Media-Extractor-Linux.tar.gz](dist/Media-Extractor-Linux.tar.gz) |
| iPhone, iPad, Android | Nuk instalohet asgjë: [udhëzimet](TELEFON.md) |

Aplikacioni nuk është i nënshkruar, ndaj Mac dhe Windows shfaqin paralajmërim herën e parë. Hapat janë te `Lexo.txt` në çdo paketë.
Herën e parë kliko "Instalo mjetet": shkarkohen yt-dlp, deno dhe ffmpeg (rreth 135 MB në Mac, 280 MB në Windows, 145 MB në Linux).

## Si përdoret

1. Hap aplikacionin. Ai shfaqet në shfletues.
2. Ngjit linkun dhe kliko "Konverto".
3. Zgjidh Audio, Video me zë ose Video pa zë, pastaj formatin dhe cilësinë.
4. Kliko "Shkarko". Skedari ruhet te Downloads/Media Extractor.

Punon vetëm me postime publike. Cilësia nuk e kalon atë të origjinalit.

## Nga kodi

- Mac dhe Linux: `./setup.sh && python3 server.py`
- Ndërtimi i paketave (vetëm në Mac): `./paketo.sh`

Shkarko vetëm përmbajtje që e ke tënden ose ke leje ta përdorësh.
Përdor [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org), [Deno](https://deno.com) dhe, sipas dëshirës, [cloudflared](https://github.com/cloudflare/cloudflared).
