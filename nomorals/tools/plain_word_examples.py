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
ambiguity on re-audit, then 6 and 1 more on later passes: 65 tools, two natural utterances each in tranche 1.
Paydown must not merely move ambiguity onto the rival.

Examples are declarations, not proof of phrasing diversity.
Tranche 1 was selected under the pre-Breaker census, which let
an authored example grade itself; PR57's fixed census strips
internal-name tokens and excludes the examples field from every
row's score, so overlay examples improve the real compiler
index (where examples carry weight) but earn no independent
census credit by themselves. Remaining independent gaps are
the ``paydown`` action's queue: description vocabulary an
author must work in, simulated before it is claimed. Tranche 2 (stacked on tranche 1) adds two paraphrases per
tool in different surface forms -- a question/indirect form
("can you...", "how...", "i need...") and a synonym-led
variant with a different leading verb -- for four utterances
per tool. Diversity is measured, not asserted:
``paraphrase_diversity`` reports form mix, leading-verb
variety and pairwise token overlap, and the census
``paraphrase`` action scores every utterance with the
examples field excluded and name tokens stripped, so a
paraphrase cannot grade itself through the overlay. Live
human phrasing remains a breaker/live-proof job, named
rather than claimed here.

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

import re
from collections import Counter
from itertools import combinations

__all__ = ["PLAIN_WORD_EXAMPLES", "examples_for",
           "merge_examples", "paraphrase_diversity",
           "utterance_form"]

PLAIN_WORD_EXAMPLES: dict[str, tuple[str, ...]] = {
    "api_call": ("call the weather connector through the external api framework", "run that connector with these parameters", "can you invoke that external connector endpoint for me", "connector request with this payload please"),
    "health": ("show my health readiness and sleep timeline", "log this meal in my health timeline", "how did i sleep and eat this week", "record todays workout in my wellness journal"),
    "dj": ("mix afrobeats tracks into one continuous dj set", "start a live dj set and take requests", "can you blend these afrobeats songs seamlessly together", "queue requests and keep the party mix going"),
    "document_sheet": ("build an xlsx spreadsheet workbook from these tables", "turn these records into a workbook with worksheets", "can you make a spreadsheet file from this data", "export the tables as an excel style workbook"),
    "git_commit": ("commit only these scoped paths to git", "make a git commit from the staged changes", "can you save these changes into version control", "snapshot the staged files with a commit message"),
    "inddutils": ("convert this indd file to an idml package", "check the fidelity of this indesign conversion", "can you turn this indesign document into idml", "verify the indesign export kept its layout"),
    "phone_investigate": ("identify the country code for this phone number", "normalise this phone number to international format", "which country does this mobile number belong to", "format this telephone number internationally please"),
    "pumpdesk": ("show the pump fun candidate board and rug scores", "open the dossier for this pump token mint", "which pump tokens look risky right now", "pull up the rug score dossier for that mint"),
    "studio_grade_lut": ("apply this cube lut colour grade to the video", "grade the clip with the cinematic look", "can you colour grade this footage with that lut", "apply the cinematic look to my clip"),
    "telegram_unban": ("unban that user from the telegram group", "lift the telegram ban on this member", "can you let that banned member back into the group", "remove the ban so they can rejoin telegram"),
    "deckcraft": ("edit the pptx presentation slides and speaker notes", "inspect the charts and transitions in this deck", "can you fix the slides in this powerpoint file", "check the speaker notes and chart data"),
    "evolve_git": ("publish the evolution branch by fast forwarding main", "show the evolution branch ahead and behind status", "can you fast forward main to the evolution branch", "how far ahead is the evolution branch"),
    "film_download": ("download the selected film candidate file", "save that chosen movie to a local file", "can you save that selected movie file locally", "grab the chosen film and store it here"),
    "film_search": ("find downloadable movie sources for john wick", "search film sources for this title", "where can i download that movie from", "look for sources offering this film title"),
    "fs_info": ("show file size kind and modification time for this path", "stat this workspace path", "how big is this file and when did it change", "details on that path please"),
    "fs_mkdir": ("create a new directory folder in the workspace", "make a folder for these project files", "can you make a new folder for the project", "directory creation in the workspace please"),
    "fs_read": ("read the contents of this workspace text file", "open this text file and show its contents", "can you show me whats inside that text file", "display the file contents please"),
    "gridcraft": ("recalculate formulas in this xlsx spreadsheet", "edit cells and named ranges in this workbook", "can you fix the formulas in this spreadsheet", "update those workbook cells and ranges"),
    "incident_history": ("show recent error incidents and what broke", "list the latest failures for telegram", "what broke recently and when", "show me the latest recorded failures"),
    "legacy": ("create my sealed digital will and executor", "show the executor on my digital will", "can you set up my digital will", "who is named executor in my sealed will"),
    "media_probe": ("inspect video duration formats and title without downloading", "probe this media link metadata only", "how long is that video and what format", "metadata for this media link without fetching it"),
    "memory_update": ("correct that stored memory record with this new fact", "update the memory entry that is wrong", "can you fix that memory with the corrected fact", "replace the outdated stored detail please"),
    "monitor": ("watch this webpage and alert me when it changes", "monitor this url for changes", "can you alert me if that page changes", "keep an eye on this url for edits"),
    "osint_people": ("map relationships between these emails handles and domains", "build an identity graph from these seeds", "can you connect these handles emails and domains", "identity relationship mapping from these clues"),
    "parse_file": ("extract readable text from this pdf document", "pull the text out of this docx file", "can you extract the text from this document", "readable text out of that pdf please"),
    "strip_exif": ("remove gps exif metadata from this photo", "clean camera metadata from this image", "can you scrub location data from this picture", "remove camera metadata before i share it"),
    "studio_formats": ("list named video format canvases and caption defaults", "show the studio format registry", "what canvas sizes does the studio support", "caption defaults for each video format please"),
    "subagent_run": ("run a reviewer subagent on this input", "start a specialist planner subagent", "can you delegate this to a specialist agent", "spawn one reviewer agent for this task"),
    "talk_photo": ("make this still photo talk using the audio", "animate this portrait into a talking head", "can you make this portrait speak the audio", "talking head animation from a still image"),
    "telegram_invite_link": ("get the telegram group invite link", "share the invite link for this telegram chat", "how do people join our telegram group", "shareable join link for the chat please"),
    "telegram_promote": ("promote this telegram member to group admin", "make this user an admin in telegram", "can you give that member admin powers", "raise this user to administrator in the group"),
    "telegram_unpin": ("unpin the pinned telegram message", "remove the pin from that telegram message", "can you take that pinned message down", "unpin it from the top of the chat"),
    "temp_email_code": ("wait for the verification code in that temp inbox", "get the signup code from the disposable email", "has the signup code arrived in the disposable inbox", "fetch the verification digits from that throwaway mailbox"),
    "temp_sms_code": ("wait for the sms verification code on that temp number", "read the texted code from the temporary phone number", "has the texted code arrived on the temporary number", "read the sms digits sent to that number"),
    "tempmail": ("create a disposable receive only email inbox", "check my temporary email inbox", "can you create a throwaway inbox for signups", "disposable mailbox to receive mail only"),
    "tgbot_demote": ("remove this bot admin rights in telegram", "demote that telegram bot administrator", "can the bot strip that admins rights", "strip their admin rank via the bot"),
    "tools_list": ("list every callable tool matching this capability", "search the tool catalog for download tools", "what tools can download files for me", "browse the catalogue of callable capabilities"),
    "vision_read_text": ("read the printed text in this image with ocr", "transcribe the words visible in this photo", "what words are written in this image", "ocr the printed text from that photo"),
    "wordcraft": ("edit paragraphs and styles in this docx document", "inspect headings tables and footers in this word document", "can you edit this word document for me", "fix headings and tables in the docx"),
    "animate_photo": ("animate this photo with a directed shadow boxing action", "make the person in the picture raise two fingers", "can you bring the person in this picture to life", "have them raise two fingers in the photo"),
    "breach_check": ("check whether this email appeared in known data breaches", "has this domain been breached before", "was my email leaked in a breach", "check this domain against known breaches"),
    "exif_report": ("report what exif metadata this image carries", "tell me the gps and camera data in this photo", "what location data is hidden in this photo", "full metadata report for that image"),
    "film_sources": ("list the film source registry and search chain", "which movie sources are registered", "which sources do you search for movies", "registered film providers and their order"),
    "git_push": ("push the current git branch to the remote", "upload my commits to origin", "can you upload my commits to the remote", "send this branch up to origin"),
    "image_exif": ("read camera make model and datetime exif from this image", "show the photo capture metadata", "what camera took this photo and when", "capture settings embedded in that image"),
    "memory_correct": ("correct a wrong memory and keep the audit trail", "supersede that incorrect memory record", "can you supersede that wrong memory record", "keep the audit history while fixing it"),
    "memory_forget": ("delete that memory record by id and forget it", "remove this stored memory permanently", "can you permanently erase that stored memory", "forget that record completely please"),
    "subagent_roster": ("list specialist subagent roles on the roster", "which subagent roles are available", "what specialist agents can i call on", "available subagent roles list please"),
    "subagent_team": ("run several subagents in parallel and fuse results", "start a parallel subagent team", "can you run a team of agents in parallel", "fan this out to several subagents and merge"),
    "system_health": ("check the health of every subsystem and budget", "is the whole system healthy", "are all subsystems running normally", "budget and health status across the system"),
    "telegram_ban": ("ban that user from the telegram group", "block this member from the telegram channel", "can you remove that member from the group as my account", "kick them out of the telegram channel directly"),
    "telegram_demote": ("demote that telegram admin back to member", "remove admin rank from this telegram user", "can you take admin rank away from that user directly", "demote them back to ordinary member"),
    "temp_email": ("grab a temporary email address for signup verification", "get me a throwaway email address", "i need a throwaway address for this signup", "temporary mailbox address please"),
    "temp_sms_number": ("grab a temporary phone number for sms verification", "get me a throwaway mobile number", "i need a throwaway number for text verification", "temporary mobile number please"),
    "tgbot_invite_link": ("get the telegram invite link through the bot", "ask the bot for the group invite link", "can the bot share the group join link", "invite link fetched through the bot please"),
    "tgbot_unban": ("unban that user through the telegram bot", "lift the ban using the bot", "can the bot let that banned user back in", "unban them using the telegram bot"),
    "tgbot_unpin": ("unpin that message through the telegram bot", "remove the pin using the bot", "can the bot take down the pinned message", "unpin it through the bot please"),
    "web_download": ("download this url file into the workspace", "save that web link as a local file", "can you fetch that file from the web", "save this link into my workspace"),
    "fedban": ("check whether federation bans are enforced in every group", "show federation ban enforcement status", "are federation bans actually enforced everywhere", "federation ban status across groups please"),
    "telegram_restrict": ("mute that telegram user for thirty minutes", "restrict this member from sending telegram messages", "can you mute that member for half an hour directly", "stop them posting messages for a while"),
    "tgbot_ban": ("ban that user from the group through the bot", "block this member using the telegram bot", "can the bot ban that member from the group", "block them using the telegram bot"),
    "tgbot_create_invite_link": ("mint an additional telegram invite link through the bot", "create a new bot invite link for the group", "can the bot mint a fresh invite link", "new additional join link via the bot"),
    "tgbot_delete": ("delete that telegram message through the bot", "remove this bot message from the chat", "can the bot delete that message", "remove it from the chat through the bot"),
    "vision_metadata": ("read image format dimensions and size without a model", "show this picture width height and file size", "how wide and tall is this image file", "picture dimensions and size without ai analysis"),
    "tgbot_restrict": ("mute that user through the telegram bot", "restrict this member using the bot", "can the bot mute that user for a while", "restrict their posting through the bot"),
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


_QUESTION_LEADS = frozenset({
    "can", "could", "how", "what", "which", "who", "where",
    "when", "why", "is", "are", "has", "have", "do", "does",
    "was", "were", "will", "would", "should"})
_INDIRECT_LEADS = frozenset({"i", "please", "help"})
_DIVERSITY_STOP = frozenset({
    "the", "a", "an", "this", "that", "these", "those", "my",
    "me", "i", "you", "can", "could", "please", "for", "to",
    "of", "in", "on", "with", "and", "or", "it", "is", "are"})


def _content_tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", str(text).lower())
            if t not in _DIVERSITY_STOP and len(t) > 1]


def utterance_form(text: str) -> str:
    """Surface form: question, indirect, or imperative.

    Leading auxiliary/question word or a trailing question
    mark is a question; a first-person need/want lead is
    indirect; anything else is treated as an imperative.
    Form is a diversity signal, not a grammar claim.
    """
    words = re.findall(r"[a-z]+", str(text).lower())
    if not words:
        return "empty"
    if str(text).strip().endswith("?") \
            or words[0] in _QUESTION_LEADS:
        return "question"
    if words[0] in _INDIRECT_LEADS:
        return "indirect"
    return "imperative"


def paraphrase_diversity(examples: object) -> dict:
    """Diversity metrics for one tool's utterance set. Pure.

    Reports form mix, distinct leading content verbs,
    distinct content tokens, and mean/max pairwise Jaccard
    token overlap. Near-duplicate pairs (overlap >= 0.8)
    and single-form sets are flagged by name; no pass/fail
    grade is invented beyond those named flags.
    """
    texts = [str(e).strip() for e in examples
             if isinstance(e, str) and str(e).strip()] \
        if isinstance(examples, (list, tuple)) else []
    token_sets = [set(_content_tokens(t)) for t in texts]
    overlaps = []
    near_duplicates = []
    for (i, a), (j, b) in combinations(enumerate(token_sets), 2):
        union = a | b
        overlap = round(len(a & b) / len(union), 4) if union else 1.0
        overlaps.append(overlap)
        if overlap >= 0.8:
            near_duplicates.append(
                {"pair": [i, j], "overlap": overlap})
    forms = Counter(utterance_form(t) for t in texts)
    leading = [next(iter(_content_tokens(t)), "") for t in texts]
    flags = []
    if len(forms) <= 1 and texts:
        flags.append("single_form")
    if near_duplicates:
        flags.append("near_duplicate_pair")
    if texts and len(set(leading)) < max(2, (len(texts) + 1) // 2):
        flags.append("low_leading_verb_variety")
    return {
        "utterances": len(texts),
        "forms": dict(sorted(forms.items())),
        "distinct_forms": len(forms),
        "leading_verbs": leading,
        "distinct_leading_verbs": len(set(leading)),
        "distinct_content_tokens": len(
            set().union(*token_sets)) if token_sets else 0,
        "mean_pairwise_overlap": round(
            sum(overlaps) / len(overlaps), 4) if overlaps else None,
        "max_pairwise_overlap": max(overlaps) if overlaps else None,
        "near_duplicate_pairs": near_duplicates,
        "flags": flags,
    }
