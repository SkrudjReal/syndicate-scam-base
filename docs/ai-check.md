# Media provenance and metadata

Use `/ai_check` or `скам аи` in reply to media, or in a media caption.
`/ai_check`, `скам аи`, `/ai` and `/ai_img` require current membership of the
configured admin chat. Only `+скам аи` requires an entry in the scam-admin list.
Permissions are checked before downloads or AI requests; failed checks deny access.
This command is separate from `/ai` material analysis and `+скам аи` insertion.
The report has Summary, Telegram, Container, Tags and ExifTool tabs, pagination,
and an owner-only close button. Cached reports expire after ten minutes.

The metadata engine is adapted from
[i-execute/Modules MetaDataDumper](https://raw.githubusercontent.com/i-execute/Modules/main/MetaDataDumper.py),
version 1.3.2, copyright 2026 i-execute / I_execute.t.me, licensed under AGPLv3.
The vendored file records the upstream SHA-256; see
[AGPL-3.0](../licenses/AGPL-3.0.txt). Hikka/Telethon UI and automatic ExifTool
installation were replaced by aiogram integration; original container parsers,
source fingerprints and report generation are retained.

Metadata parsing runs in a disposable subprocess with time, memory and output
limits. Files are limited to 40 MiB, deleted after processing, never executed,
and are not fetched from URLs. Files above the Bot API download limit require
the existing helper account. System `exiftool` is optional; built-in parsers
remain available without it. No tool is downloaded or installed at runtime.

The Summary also calls the official OpenAI
[Content Provenance API](https://developers.openai.com/api/docs/guides/content-provenance)
at `POST /v1/content_provenance_checks`, uploading original bytes with
`SCAM_AI_API_KEY` or `OPENAI_API_KEY`. The existing SDK predates this resource,
so the adapter uses multipart HTTP without changing dependencies.

Supported images, audio and PDFs are checked for applicable signals. Audio is
limited to 60 seconds by the API. Video still receives a metadata report, but
is explicitly marked unsupported for direct SynthID verification. C2PA and
SynthID outcomes are kept separate; unavailable access (including HTTP 404),
errors and unsupported media are never presented as `not_detected`.
Detected SynthID or validated OpenAI image-generation C2PA leads with an explicit
AI-content verdict. A positive verdict omits the irrelevant missing-signal note.
`not_detected` does not prove that the file is human-made. The API checks
supported OpenAI signals, not every AI provider. A PDF provenance signal can
mean processing by an OpenAI tool, not necessarily AI authorship of its text.

Telegram may compress photos and strip metadata. Sending the original file as
a document gives a more useful metadata/provenance check.
