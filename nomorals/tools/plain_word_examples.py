"""Curated plain-word examples for census-proven weak tools.

Tranche 1 was selected with PR57's census method over a static
extraction of literal ``registry.register`` calls at PR57 head
``5dfb459``: 788 non-internal specs, 744 reachable, 29 ambiguous,
0 unreachable, 15 unknown. Five unknown names were not tools at
all (idle-job and health-probe registrations), and two had
dynamic descriptions static extraction could not see; the other
eight were real tools whose short or punctuation-heavy
descriptions produced no usable probe. This overlay covers those
eight, the two dynamic-description tools, and all 29 ambiguous
tools, plus the 19 rivals those examples pushed into
ambiguity on re-audit, then 6 and 1 more on later passes: 65 tools, two natural utterances each.
Paydown must not merely move ambiguity onto the rival.

Examples are declarations, not proof of phrasing diversity.
Tranche 1 was selected under the pre-Breaker census, which let
an authored example grade itself; PR57's fixed census strips
internal-name tokens and excludes the examples field from every
row's score, so overlay examples improve the real compiler
index (where examples carry weight) but earn no independent
census credit by themselves. Remaining independent gaps are
the ``paydown`` action's queue: description vocabulary an
author must work in, simulated before it is claimed. The
second utterance exists for the candidate index and for
humans; paraphrase proof remains a live-proof/breaker job,
named rather than claimed here.

The overlay is applied at registration (so catalogs and every
surface see the examples on the spec), in the plain-word
candidate index, and in the census probe, with deduplication, so
all three measure the same declared words. Author-declared
examples at a registration site always come first and are never
removed; this module only fills gaps. New tranches append here
with their census evidence; entries for tools that gain site
examples should be retired in the same change that proves it.
"""

from __future__ import annotations

__all__ = ["PLAIN_WORD_EXAMPLES", "examples_for", "merge_examples"]

PLAIN_WORD_EXAMPLES: dict[str, tuple[str, ...]] = {
    "api_call": ("call the weather connector through the external api framework", "run that connector with these parameters"),
    "health": ("show my health readiness and sleep timeline", "log this meal in my health timeline"),
    "dj": ("mix afrobeats tracks into one continuous dj set", "start a live dj set and take requests"),
    "document_sheet": ("build an xlsx spreadsheet workbook from these tables", "turn these records into a workbook with worksheets"),
    "git_commit": ("commit only these scoped paths to git", "make a git commit from the staged changes"),
    "inddutils": ("convert this indd file to an idml package", "check the fidelity of this indesign conversion"),
    "phone_investigate": ("identify the country code for this phone number", "normalise this phone number to international format"),
    "pumpdesk": ("show the pump fun candidate board and rug scores", "open the dossier for this pump token mint"),
    "studio_grade_lut": ("apply this cube lut colour grade to the video", "grade the clip with the cinematic look"),
    "telegram_unban": ("unban that user from the telegram group", "lift the telegram ban on this member"),
    "deckcraft": ("edit the pptx presentation slides and speaker notes", "inspect the charts and transitions in this deck"),
    "evolve_git": ("publish the evolution branch by fast forwarding main", "show the evolution branch ahead and behind status"),
    "film_download": ("download the selected film candidate file", "save that chosen movie to a local file"),
    "film_search": ("find downloadable movie sources for john wick", "search film sources for this title"),
    "fs_info": ("show file size kind and modification time for this path", "stat this workspace path"),
    "fs_mkdir": ("create a new directory folder in the workspace", "make a folder for these project files"),
    "fs_read": ("read the contents of this workspace text file", "open this text file and show its contents"),
    "gridcraft": ("recalculate formulas in this xlsx spreadsheet", "edit cells and named ranges in this workbook"),
    "incident_history": ("show recent error incidents and what broke", "list the latest failures for telegram"),
    "legacy": ("create my sealed digital will and executor", "show the executor on my digital will"),
    "media_probe": ("inspect video duration formats and title without downloading", "probe this media link metadata only"),
    "memory_update": ("correct that stored memory record with this new fact", "update the memory entry that is wrong"),
    "monitor": ("watch this webpage and alert me when it changes", "monitor this url for changes"),
    "osint_people": ("map relationships between these emails handles and domains", "build an identity graph from these seeds"),
    "parse_file": ("extract readable text from this pdf document", "pull the text out of this docx file"),
    "strip_exif": ("remove gps exif metadata from this photo", "clean camera metadata from this image"),
    "studio_formats": ("list named video format canvases and caption defaults", "show the studio format registry"),
    "subagent_run": ("run a reviewer subagent on this input", "start a specialist planner subagent"),
    "talk_photo": ("make this still photo talk using the audio", "animate this portrait into a talking head"),
    "telegram_invite_link": ("get the telegram group invite link", "share the invite link for this telegram chat"),
    "telegram_promote": ("promote this telegram member to group admin", "make this user an admin in telegram"),
    "telegram_unpin": ("unpin the pinned telegram message", "remove the pin from that telegram message"),
    "temp_email_code": ("wait for the verification code in that temp inbox", "get the signup code from the disposable email"),
    "temp_sms_code": ("wait for the sms verification code on that temp number", "read the texted code from the temporary phone number"),
    "tempmail": ("create a disposable receive only email inbox", "check my temporary email inbox"),
    "tgbot_demote": ("remove this bot admin rights in telegram", "demote that telegram bot administrator"),
    "tools_list": ("list every callable tool matching this capability", "search the tool catalog for download tools"),
    "vision_read_text": ("read the printed text in this image with ocr", "transcribe the words visible in this photo"),
    "wordcraft": ("edit paragraphs and styles in this docx document", "inspect headings tables and footers in this word document"),
    "animate_photo": ("animate this photo with a directed shadow boxing action", "make the person in the picture raise two fingers"),
    "breach_check": ("check whether this email appeared in known data breaches", "has this domain been breached before"),
    "exif_report": ("report what exif metadata this image carries", "tell me the gps and camera data in this photo"),
    "film_sources": ("list the film source registry and search chain", "which movie sources are registered"),
    "git_push": ("push the current git branch to the remote", "upload my commits to origin"),
    "image_exif": ("read camera make model and datetime exif from this image", "show the photo capture metadata"),
    "memory_correct": ("correct a wrong memory and keep the audit trail", "supersede that incorrect memory record"),
    "memory_forget": ("delete that memory record by id and forget it", "remove this stored memory permanently"),
    "subagent_roster": ("list specialist subagent roles on the roster", "which subagent roles are available"),
    "subagent_team": ("run several subagents in parallel and fuse results", "start a parallel subagent team"),
    "system_health": ("check the health of every subsystem and budget", "is the whole system healthy"),
    "telegram_ban": ("ban that user from the telegram group", "block this member from the telegram channel"),
    "telegram_demote": ("demote that telegram admin back to member", "remove admin rank from this telegram user"),
    "temp_email": ("grab a temporary email address for signup verification", "get me a throwaway email address"),
    "temp_sms_number": ("grab a temporary phone number for sms verification", "get me a throwaway mobile number"),
    "tgbot_invite_link": ("get the telegram invite link through the bot", "ask the bot for the group invite link"),
    "tgbot_unban": ("unban that user through the telegram bot", "lift the ban using the bot"),
    "tgbot_unpin": ("unpin that message through the telegram bot", "remove the pin using the bot"),
    "web_download": ("download this url file into the workspace", "save that web link as a local file"),
    "fedban": ("check whether federation bans are enforced in every group", "show federation ban enforcement status"),
    "telegram_restrict": ("mute that telegram user for thirty minutes", "restrict this member from sending telegram messages"),
    "tgbot_ban": ("ban that user from the group through the bot", "block this member using the telegram bot"),
    "tgbot_create_invite_link": ("mint an additional telegram invite link through the bot", "create a new bot invite link for the group"),
    "tgbot_delete": ("delete that telegram message through the bot", "remove this bot message from the chat"),
    "vision_metadata": ("read image format dimensions and size without a model", "show this picture width height and file size"),
    "tgbot_restrict": ("mute that user through the telegram bot", "restrict this member using the bot"),
}

def merge_examples(name: str, existing: object) -> list[str]:
    """Site examples first, overlay appended, duplicates removed.

    Non-string and blank entries are dropped rather than indexed;
    order is stable so receipts and catalogs are deterministic.
    """
    merged: list[str] = []
    seen: set[str] = set()
    declared = existing if isinstance(existing, (list, tuple)) else []
    for example in list(declared) + list(
            PLAIN_WORD_EXAMPLES.get(str(name), ())):
        if not isinstance(example, str):
            continue
        text = example.strip()
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            merged.append(text)
    return merged


def examples_for(name: str) -> tuple[str, ...]:
    """Overlay examples for one tool, empty when not in a tranche."""
    return PLAIN_WORD_EXAMPLES.get(str(name), ())
