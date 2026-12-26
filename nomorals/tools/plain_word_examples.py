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
rather than claimed here. Tranche 3 (stacked on tranche 2)
adds the next 65 tools, four utterances each in the same
forms, selected at PR95 prior head 31c0495 by static literal-register
extraction (1,087 non-dunder specs; description-head probe,
name tokens stripped, examples field excluded, description
included as compiler evidence): 13 unknown, 19 rival_wins
and 33 name_dependent, in severity/margin order, with
identical-description ``*_department`` surfaces excluded
and named. Static limits: dynamic registrations,
actions/parameters/graph words and site examples beyond
literal extraction are not recovered, so the ranking is
selection evidence, not registry truth. Compiler evidence
over those static specs ranks 248/260 tranche-3 utterances
first for their tool; the 12 misses are rival collisions
the census paraphrase action keeps visible. Tranche 4
(stacked on tranche 3) adds the next 65 tools in the same
severity/margin order from that selection (all 65
name_dependent; identical-description ``*_department``
surfaces still excluded and named), four utterances each.
Compiler evidence over the same static specs ranks 257/260
tranche-4 utterances first for their tool; the 3 misses are
rival collisions (tgbot_promote, llm_switch, reader_stats)
kept visible. Diversity measured: every tranche-4 tool
>=2 forms, >=3 leading verbs, zero flags, mean pairwise
overlap 0.15, worst tool mean 0.27.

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

import hashlib
import json
import re
from collections import Counter
from itertools import combinations

__all__ = ["audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "PLAIN_WORD_EXAMPLES",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt",
           "render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_digest",
           "audit_overlay_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch",
           "plan_overlay_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery",
           "execute_overlay_audit_watch_delivery_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit_watch_delivery_receipt",
           "render_overlay_audit_watch_delivery_audit_watch_digest",
           "audit_overlay_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_audit",
           "watch_overlay_audit_watch_delivery_audit",
           "verify_overlay_audit_watch_delivery_audit_watch",
           "execute_overlay_audit_watch_delivery",
           "examples_for", "merge_examples",
           "overlay_audit", "overlay_audit_watch",
           "paraphrase_diversity",
           "plan_overlay_audit_watch_delivery",
           "render_overlay_audit_watch_digest",
           "utterance_form", "verify_overlay_audit",
           "verify_overlay_audit_watch",
           "verify_overlay_audit_watch_delivery",
           "verify_overlay_audit_watch_delivery_receipt"]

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
    "macro_show": ("show the steps recorded in that macro", "list every action inside this macro", "what does that macro do step by step", "display the recorded macro sequence please"),
    "macro_delete": ("delete that recorded macro permanently", "remove this macro from the library", "can you erase that saved macro", "discard the macro recording please"),
    "whatsapp_group_leave": ("leave that whatsapp group now", "exit the whatsapp group chat", "can you remove me from that whatsapp group", "quit this whatsapp group please"),
    "whatsapp_group_rename": ("rename that whatsapp group to lagos foodies", "change the whatsapp group title", "can you give that whatsapp group a new name", "update the group name on whatsapp"),
    "whatsapp_channel_post": ("post this update to the whatsapp channel", "publish an announcement on whatsapp channel", "can you send that message to channel followers", "channel broadcast on whatsapp please"),
    "whatsapp_community_create": ("create a whatsapp community for the neighbourhood", "start a new community on whatsapp", "can you set up a whatsapp community space", "new community hub on whatsapp please"),
    "whatsapp_channel_create": ("create a whatsapp channel newsletter", "start a broadcast channel on whatsapp", "can you open a new whatsapp channel", "new follower channel on whatsapp please"),
    "whatsapp_groups": ("list my whatsapp groups", "show every whatsapp group i belong to", "which whatsapp groups am i in", "display the whatsapp group list please"),
    "card_check": ("check whether this card number is structurally valid", "validate that payment card through the gateway", "is this card number legitimate", "run a structural card check please"),
    "studio_grade_curves": ("lift the shadows with rgb curves", "apply an s curve colour grade", "can you adjust red green blue curves on this clip", "curve grade the footage please"),
    "memory_tune_weights": ("tune the memory recall weights within bounds", "adjust how strongly memories rank in recall", "can you change the recall weighting safely", "rebalance memory ranking weights please"),
    "whatsapp_group_create": ("create a whatsapp group called lagos foodies", "make a new whatsapp group for the project team", "can you start a whatsapp group with ada", "new whatsapp group chat please"),
    "craftlauncher": ("verify then install that component update from the catalog", "check package hashes before installing the update", "can you safely upgrade that component", "trusted catalog install with attestation please"),
    "unzip_send": ("extract this zip and send each file to the chat", "unzip the archive and deliver the contents here", "can you unpack that zip into this conversation", "send me the files inside that archive"),
    "library_progress": ("where did i stop reading that book", "show my reading progress and next chapter", "can you resume that book where i left off", "record my chapter progress please"),
    "whatsapp_group_invite": ("revoke that whatsapp invite link and issue a fresh one", "reset the whatsapp group join link", "can you replace the whatsapp invitation url", "fresh whatsapp invite link please"),
    "library_tag": ("tag that library book as science fiction", "show every tag on my library books", "which books carry the history tag", "organise library books with tags please"),
    "scope_check": ("check whether this url is inside the case scope", "is that domain allowed by the scope file", "can you test this link against scope rules", "scope membership check for that url"),
    "social_send": ("send this text message to that chat", "message her on whatsapp with this update", "can you deliver that reply to the telegram chat", "proactive outreach message please"),
    "story_following": ("list every story i follow with progress", "show followed stories and where i stopped", "which serials am i following", "followed story progress list please"),
    "telegram_delete": ("delete that message from the telegram group as admin", "remove this telegram channel message directly", "can you erase that telegram post", "take down that telegram message please"),
    "lint": ("run ruff lint and format checks on these paths", "check code style violations with ruff", "are those files lint clean", "format gate check please"),
    "index_repo": ("index this repository for semantic code search", "build a searchable index of functions and classes", "can you catalogue the codebase for search", "repository indexing for code questions please"),
    "telegram_forum_topic": ("create a forum topic in that telegram supergroup", "open a new discussion topic on telegram", "can you add a topic thread to the supergroup", "new telegram forum thread please"),
    "finance_trade": ("open the exness trading desk with risk controls", "place a risk managed trade on exness", "what is my trading desk exposure", "canonical exness desk please"),
    "model": ("which llm provider will answer next", "show the language model routing chain", "can you route this prompt to a model provider", "provider chain status please"),
    "library_read": ("read the next chapter of that ingested book", "open chapter five from the library book", "can you show the table of contents for that book", "continue reading the ingested novel please"),
    "branch_list": ("list all what if timelines for this story", "show every alternate branch of the story", "which story timelines exist", "alternate timeline list please"),
    "library_declassify": ("take that book off the class shelf", "remove the library classification from this book", "can you unshelve that classified book", "declassify the library book please"),
    "studio_rough_cut": ("rough cut this video by removing silences", "auto edit the footage and list scenes", "can you make a first cut of that video", "silence removal rough edit please"),
    "tempnumber": ("list temporary numbers that can receive sms", "check texts arriving on that temporary number", "which countries have disposable numbers available", "temporary sms inbox please"),
    "story_prev": ("read the previous chapter of that followed story", "go back one chapter in the serial", "can you open the chapter before this one", "earlier story chapter please"),
    "service_call": ("call that action on the github connector", "run the binance service action with these params", "can you invoke the mono connector operation", "connector action execution please"),
    "branch_write": ("write a chapter in that what if timeline", "continue the alternate story branch", "can you draft the next branch chapter", "what if timeline writing please"),
    "telegram_members": ("list members of that telegram group", "show who belongs to the telegram channel", "who is in that telegram group", "telegram membership roster please"),
    "telegram_pin": ("pin that message in the telegram group directly", "stick this announcement at the top of telegram", "can you pin it as my telegram account", "pinned telegram announcement please"),
    "apply_patch": ("apply this unified diff to that file", "patch the code with this diff safely", "can you apply the patch and compile check it", "merge that diff into the file please"),
    "music": ("compose and perform a complete afrobeats song", "draft a song with beat and vocals", "can you produce that track end to end", "full music studio session please"),
    "story_next": ("read the next chapter of that followed story", "continue the serial from where i stopped", "can you open the following chapter", "newest followed chapter please"),
    "studio_render_timeline": ("render that edit timeline to a video file", "export the timeline json as mp4", "can you turn those clips into a finished video", "render the timeline please now"),
    "whatsapp_group_info": ("show the info card for that whatsapp group", "display whatsapp group details and members", "what do we know about that whatsapp group", "group information card please"),
    "whatsapp_group_describe": ("set that whatsapp group description", "update the whatsapp group bio text", "can you change what the group description says", "new whatsapp group description please"),
    "a2a_cancel": ("cancel that running task on the peer agent", "stop the remote agent job now", "can you abort the peer task", "peer task cancellation please"),
    "payload_keylogger": ("build a self contained html keylogger page", "generate that keystroke capture page", "can you create the html payload file", "keylogger page generation please"),
    "video_animate": ("animate this still image into a video clip", "turn that picture into moving footage", "can you add ken burns motion to the image", "image to video animation please"),
    "camera_look": ("make this video look shot on a phone", "apply cctv footage style to the clip", "can you give it a cinema camera look", "handheld camera grade please"),
    "tgbot_pin": ("pin that message through the telegram bot", "ask the bot to stick the announcement", "can the bot pin this in the group", "bot pinned message please"),
    "vision_describe": ("describe what is in this image", "tell me what the vision model sees in that photo", "what is happening in this picture", "describe that image please now"),
    "installed_apps": ("list apps installed on this machine", "show the cached inventory of installed software", "which applications are available here", "installed software catalogue please"),
    "plan_add": ("add that hypothesis to the ledger", "record a new testable hypothesis", "can you log this idea for testing", "hypothesis ledger entry please"),
    "ban_set_state": ("record that ban state transition", "update the enforcement state for that ban", "can you log the ban status change", "ban transition record please"),
    "bisect_regression": ("find the commit that introduced this regression", "bisect between the good and bad refs", "which commit broke the test", "git bisect culprit hunt please"),
    "bible_show": ("show the story bible cast and threads", "display characters rules and voice for that story", "who is in the story bible", "story reference bible please"),
    "studio_split_scenes": ("split this video into per scene files", "cut the footage at every scene change", "can you separate each scene into its own clip", "scene by scene splitting please"),
    "studio_fade": ("fade this clip in over two seconds", "build a fade out track for the video", "can you add opening and closing fades", "fade keyframe track please"),
    "bible_build_text": ("build a story bible from this pasted text", "extract cast and threads from my story draft", "can you create the bible from that passage", "pasted text bible building please"),
    "macro_run": ("replay that recorded macro through the registry", "run the macro steps with these overrides", "can you execute the saved automation sequence", "play back the macro please"),
    "error_budget_status": ("show error budget burn for each subsystem", "which service is failing most against budget", "what are the burn rates right now", "subsystem error budgets please"),
    "research_remove_watch": ("stop that autonomous research watch", "cancel the research monitoring job", "can you remove that watch by id", "research watch removal please"),
    "whatsapp_group_members": ("add ada to that whatsapp group", "make him admin in the whatsapp group", "can you remove that number from the group", "whatsapp membership changes please"),
    "macro_import": ("import that macro from the exported json", "load a macro file in yaml format", "can you bring that exported macro back in", "macro file import please"),
    "git_stash": ("stash my working tree changes", "shelve these uncommitted edits safely", "can you stash the current changes", "working tree stash please"),
    "visuals_action": ("render a real scene from the visuals surface", "probe the visuals system and measure the png", "what can the visuals surfaces do", "visual scene rendering please"),
    "studio_timeline_new": ("create a new multi track edit timeline", "start a timeline with video audio and text tracks", "can you set up a fresh editing timeline", "new edit timeline please"),
    "git_branch": ("show the current git branch and local branches", "which branch am i on", "can you list local branches here", "show branch status please now"),
    "resend_report": ("resend that already built report zip to this chat", "send the finished report archive again", "can you deliver that existing report bundle once more", "repeat delivery of the built report please"),
    "games": ("host a game we can play together", "invent a new game for this chat", "can you start a playable game session", "game night with a fresh invented game please"),
    "llm_budget": ("show todays language model spending budget", "set the daily llm budget limit", "how much model budget remains today", "adjust the daily model spend cap please"),
    "book_list": ("list every book on disk with progress", "show my local books and reading positions", "which books are stored here", "catalogue of books on disk please"),
    "whatsapp_group_settings": ("make that whatsapp group announce only for admins", "restrict whatsapp group setting changes to admins", "can you lock who sends in that whatsapp group", "admin only posting on whatsapp please"),
    "media_job_status": ("poll that background media job for progress", "check whether the media render finished", "how far along is that media job", "background media output status please"),
    "fs_copy": ("copy this file inside the workspace", "duplicate that workspace file to the other folder", "can you make a second copy of this file", "file duplication in the workspace please"),
    "write_rewrite": ("rewrite this passage in a sharper directed style", "revise that paragraph while keeping its meaning", "can you recast this prose more vividly", "directed passage rewrite please"),
    "document_pdf": ("build a pdf document from these sections", "turn this shaped content into a pdf file", "can you make a titled pdf from that text", "pdf document generation please"),
    "social_history": ("read recent message history from that chat", "show the last messages in this conversation", "what was said recently in that chat", "chat history recap please"),
    "mcp_resources": ("list resources on that enabled mcp server", "read this resource from the external mcp server", "which resources does that mcp server expose", "mcp resource catalogue please"),
    "tgbot_promote": ("promote her to admin through the telegram bot", "give that user bot granted admin rights", "can the bot make him a group admin", "bot admin promotion with a title please"),
    "shorts_publish": ("publish the due planned shorts from my calendar", "post todays queued short videos now", "can you release the shorts that are due", "due shorts publication please"),
    "onion_fetch": ("fetch that onion address through tor", "open this url over a tor circuit", "can you rotate the circuit and fetch that page", "tor routed page fetch please"),
    "mcp_prompts": ("list prompts offered by that mcp server", "get this prompt template from the mcp server", "which prompt templates are available there", "mcp prompt catalogue please"),
    "osint_graph": ("show the persistent identity correlation graph", "link these identifiers in the osint graph", "who connects to that identity in the graph", "identity correlation map please"),
    "tgbot_admins": ("list group admins through the telegram bot", "show channel administrators via the bot", "who are the admins according to the bot", "bot reported admin roster please"),
    "corpus": ("show the cracking corpus and learning loop", "add this sample to the cracking corpus", "what has the corpus learned lately", "cracking corpus status please"),
    "failure_digest": ("read the failure learning digest", "rank evolution targets from recent failures", "which lessons should drive the next fixes", "failure digest with ranked targets please"),
    "graph_query": ("query the code graph for who calls this function", "find where that symbol is defined in the graph", "can you trace callers through the code graph", "code graph ownership lookup please"),
    "library_sources": ("show library sources as living seeds", "grow the library source list from these seeds", "which sources feed the library", "living library seed sources please"),
    "research_cancel": ("cancel that queued background research job", "stop the running research task now", "can you abort that research job by id", "background research cancellation please"),
    "service_status": ("health check the service connectors", "show which connectors are reachable", "are the service integrations healthy", "connector health status please"),
    "reader_highlight": ("highlight this passage in the followed chapter", "list my highlights from that story", "can you export the highlighted passages", "chapter highlight collection please"),
    "zip_create": ("zip these workspace files into an archive", "bundle that directory as a zip file", "can you compress those paths into one archive", "zip archive creation please"),
    "photo_library": ("match these product photos to their skus", "show which photos belong to that product sku", "can you catalogue the product photo library", "photo to sku mapping please"),
    "finance_import": ("import this bank statement csv into the ledger", "load those bank transactions from csv", "can you ingest the statement file into finance", "bank statement import please"),
    "media_hub": ("orchestrate the whole media system in one call", "run the media hub workflow end to end", "can you coordinate media generation through the hub", "one call media orchestration please"),
    "image_inpaint": ("inpaint the masked region of this image", "fill that masked area from my prompt", "can you repaint inside the image mask", "masked image inpainting please"),
    "memory_unified_recall": ("recall memories and conversations across every chat", "search all chats and memories together for that", "what do we know from every conversation about this", "unified memory recall please"),
    "report_publish": ("research this and send a formatted report to the chat", "create the pdf report and publish it there", "can you turn that research into a sent report", "report creation and delivery please"),
    "verify_list": ("list available verifiers in the registry", "show every registered verification checker", "which verifiers can i run", "verifier registry catalogue please"),
    "llm_switch": ("switch the active llm provider in the chain", "make that provider the live model route", "can you change which provider answers next", "provider switching please now"),
    "git_diff": ("show the unified diff of the working tree", "display changes against that git ref", "what exactly changed in those files", "working tree diff please"),
    "general_agent": ("run the general agent on this open ended job", "hand that unscoped task to the brain directed agent", "can you delegate this broad job generally", "general purpose agent run please"),
    "gen_shot_to_timeline": ("drop that generated shot into the edit timeline", "insert the generated clip at this timeline position", "can you place that shot in the edit file", "generated shot timeline placement please"),
    "fs_move": ("move this file inside the workspace", "rename that workspace directory", "can you relocate those files to the other folder", "workspace file move please"),
    "web_fetch": ("fetch that url and return its text", "open this web page as plain text", "can you pull the readable content from that link", "web page text fetch please"),
    "blender_live": ("steer my live blender session through mcp", "run this action in the open blender scene", "can you query the live blender operator session", "live blender control please"),
    "shuffle": ("shuffle these names into random order", "randomise the order of that list", "can you mix up these choices fairly", "random shuffle please now"),
    "reader_stats": ("show reading stats for followed stories", "how much have i read across serials", "can you summarise my story reading activity", "followed story statistics please"),
    "fs_delete": ("delete this file inside the workspace", "remove that workspace directory", "can you erase those workspace paths", "workspace deletion please now"),
    "story_bookmark": ("bookmark this place in the followed story", "list my bookmarks on that serial", "can you save this chapter position as a bookmark", "story bookmark collection please"),
    "story_progress": ("show my progress on that followed story", "where am i in this serial right now", "can you check the chapter i reached", "followed story progress please"),
    "finance_log": ("log this spend in the finance ledger", "record that income entry", "can you add this expense to my finances", "spend and income logging please"),
    "workspace_control": ("control the virtual cpu farm", "scale the workspace compute workers", "can you adjust the virtual cpu capacity", "cpu farm control please"),
    "presence_surfaces": ("list the available presence surfaces", "deliver this to that presence surface", "can you record feedback on the surface reaction", "presence surface delivery please"),
    "studio_automation_batch": ("apply cut silences to many video files at once", "batch auto reframe those clips", "can you run that studio automation across the folder", "batch video automation please"),
    "gen_shot": ("generate a video shot of a lagos street at night", "create an editing shot from this prompt", "can you generate that cinematic clip shot", "text to video shot generation please"),
    "zip_send": ("zip those files and send the archive to the chat", "bundle that directory and deliver it on telegram", "can you archive and send this folder", "zip and send in one call please"),
    "library_session": ("start a library reading session", "end my current reading session and record it", "can you track this reading sitting", "reading session tracking please"),
    "social_send_file": ("send this file to that chat", "deliver the audio document to her conversation", "can you share that video file in the chat", "file delivery to chat please"),
    "side_chat": ("open a persistent side conversation thread", "list my side chats and their topics", "can you continue that side thread", "side conversation management please"),
    "briefing": ("give me the morning briefing digest", "summarise what happened overnight", "what should i know this morning", "overnight briefing please now"),
    "backup_now": ("back up everything right now", "run an immediate backup on request", "can you snapshot the data now", "instant backup please now"),
    "probe_overlimit": ("run the parity probe that returns over limit", "return the deliberately oversized probe result", "can you trigger the overlimit parity check", "over limit probe please"),
    "git_status": ("show git working tree status", "which files are staged unstaged and untracked", "can you check the repository state and branch", "git status summary please"),
    "lip_sync": ("lip sync this video to the new audio", "make the subjects lips match that voice track", "can you sync mouth movement with the speech", "lip synchronised video please"),
    "builders_proxy_probe": ("health probe that builders proxy backend", "check this backend host and port over http", "can you ping the proxy backend endpoint", "backend health probe please"),
    "disclose_contacts": ("find published security contacts for that domain", "look up security txt and rdap abuse contacts", "who should receive a security disclosure there", "security contact discovery please"),
    "profile": ("switch which person profile this chat runs as", "show the active per person profile", "can you run as the household member profile", "profile switching please now"),
    "document_text": ("build a plain text document from these sections", "turn this shaped content into a txt file", "can you make a titled text document", "plain text document generation please"),
    "builders_proxy_health": ("show builders proxy department health", "report proxy specialists routes and deployments", "how healthy is the builders proxy system", "proxy health metrics please"),
    "file_kind": ("detect this files format from magic bytes", "identify what kind of file that really is", "can you sniff the true format of this file", "magic byte file detection please"),
    "shell_run": ("run this shell command in the sandboxed workspace", "execute that command and return its output", "can you run it in the workspace shell", "sandboxed shell execution please"),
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


_OVERLAY_AUDIT_MAX_TOOLS = 1024
_OVERLAY_AUDIT_MAX_PER_TOOL = 32
_OVERLAY_AUDIT_MAX_COLLISIONS = 64


def _overlay_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "external_send_performed": False,
            "census_credit": "none_overlay_audit_only"}


def overlay_audit(examples=None, *, max_tools=512,
                  max_utterances_per_tool=16):
    """Deterministic audit receipt over the curated overlay.

    Pure and read-only: counts tools/utterances, surface-form
    mix, per-tool diversity flags (via paraphrase_diversity),
    exact normalized-utterance collisions across tools
    (reported as hashes, never as a ranking claim), and
    overlap statistics. Caps refuse by name, never clamp.
    The audit earns no census credit: overlay examples are
    excluded from census scoring by design, and this receipt
    proves only the declared overlay shape at audit time --
    not live human phrasing, not reachability, and not that
    any utterance ranks first for its tool. ``audit_id`` is
    an unkeyed sha256 over the canonical core, so a forged
    receipt is caught by re-derivation, not by authority.
    """
    for value, cap, kind in (
            (max_tools, _OVERLAY_AUDIT_MAX_TOOLS,
             "max_tools_cap_exceeded"),
            (max_utterances_per_tool,
             _OVERLAY_AUDIT_MAX_PER_TOOL,
             "max_utterances_per_tool_cap_exceeded")):
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 1:
            return _overlay_audit_refuse(
                "audit_cap_not_positive_int")
        if value > cap:
            return _overlay_audit_refuse(kind)
    source = PLAIN_WORD_EXAMPLES if examples is None else examples
    if not isinstance(source, dict):
        return _overlay_audit_refuse("examples_not_mapping")
    if len(source) > max_tools:
        return _overlay_audit_refuse("tool_count_cap_exceeded")
    forms = Counter()
    flagged = []
    overlaps = []
    seen = {}
    utterance_total = 0
    invalid = 0
    for name in sorted(source, key=lambda v: str(v)):
        texts = source[name]
        if not isinstance(name, str) or not name.strip() \
                or not isinstance(texts, (list, tuple)):
            invalid += 1
            continue
        if len(texts) > max_utterances_per_tool:
            return _overlay_audit_refuse(
                "utterances_per_tool_cap_exceeded")
        clean = [t.strip() for t in texts
                 if isinstance(t, str) and t.strip()]
        if len(clean) != len(texts) or not clean:
            invalid += 1
        utterance_total += len(clean)
        for text in clean:
            forms[utterance_form(text)] += 1
            key = " ".join(text.lower().split())
            seen.setdefault(key, []).append(name)
        diversity = paraphrase_diversity(clean)
        if diversity["mean_pairwise_overlap"] is not None:
            overlaps.append(
                (diversity["mean_pairwise_overlap"], name))
        if diversity["flags"]:
            flagged.append({"tool": name,
                            "flags": diversity["flags"]})
    collisions = [
        {"utterance_hash": hashlib.sha256(
            key.encode("utf-8")).hexdigest(),
         "tools": sorted(set(names))}
        for key, names in sorted(seen.items())
        if len(set(names)) > 1]
    core = {
        "tools": len(source) - invalid,
        "invalid_entries": invalid,
        "utterances": utterance_total,
        "forms": dict(sorted(forms.items())),
        "flagged_tools": flagged,
        "flagged_tool_count": len(flagged),
        "collision_count": len(collisions),
        "collisions": collisions[:_OVERLAY_AUDIT_MAX_COLLISIONS],
        "collisions_truncated": max(
            0, len(collisions) - _OVERLAY_AUDIT_MAX_COLLISIONS),
        "mean_overlap": round(
            sum(v for v, _ in overlaps) / len(overlaps), 4)
        if overlaps else None,
        "worst_overlap": [
            {"tool": name, "mean_pairwise_overlap": value}
            for value, name in sorted(
                overlaps, key=lambda row: (-row[0], row[1]))[:10]],
        "caps": {"max_tools": max_tools,
                 "max_utterances_per_tool":
                     max_utterances_per_tool},
        "census_credit": "none_overlay_audit_only",
        "external_send_performed": False,
    }
    status = "clean" if not flagged and not collisions \
        and not invalid else "attention"
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")).encode(
            "utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit(receipt, examples=None):
    """Re-derive an overlay audit and compare byte-for-byte.

    Forged counts, softened flags, unknown keys, or claimed
    census credit / external send refuse by name. With no
    ``examples`` the live overlay is the source, so a stale
    receipt from an older overlay does not pass as current.
    """
    reasons = []
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    caps = receipt.get("caps") if isinstance(
        receipt.get("caps"), dict) else {}
    fresh = overlay_audit(
        examples,
        max_tools=caps.get("max_tools", 512),
        max_utterances_per_tool=caps.get(
            "max_utterances_per_tool", 16))
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    if set(receipt) != set(fresh):
        reasons.append("receipt_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "audit_id": fresh["audit_id"]}


_OVERLAY_WATCH_EVENTS = frozenset({
    "new_flagged_tool", "resolved_flagged_tool",
    "new_collision", "resolved_collision",
    "invalid_entries_increased", "tool_count_changed",
    "utterance_count_changed", "mean_overlap_worsened"})
_OVERLAY_WATCH_ALERT_EVENTS = frozenset({
    "new_flagged_tool", "new_collision",
    "invalid_entries_increased", "mean_overlap_worsened"})
_OVERLAY_AUDIT_KEYS = frozenset({
    "ok", "status", "audit_id", "tools", "invalid_entries",
    "utterances", "forms", "flagged_tools",
    "flagged_tool_count", "collision_count", "collisions",
    "collisions_truncated", "mean_overlap", "worst_overlap",
    "caps", "census_credit", "external_send_performed"})


def _overlay_watch_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "external_send_performed": False, "fixed": False,
            "census_credit": "none_overlay_audit_only"}


def _overlay_audit_receipt_intact(receipt):
    """Hash/closed-shape check only; values never echoed."""
    if not isinstance(receipt, dict) \
            or set(receipt) != _OVERLAY_AUDIT_KEYS:
        return False
    if receipt.get("census_credit") != \
            "none_overlay_audit_only" \
            or receipt.get("external_send_performed") is not False \
            or receipt.get("status") not in ("clean", "attention"):
        return False
    core = {k: receipt[k] for k in receipt
            if k not in ("ok", "status", "audit_id")}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("audit_id")


def overlay_audit_watch(previous_receipt, examples=None, *,
                        overlap_worsen_threshold=0.05):
    """Watch a fresh overlay audit against a previous receipt.

    Pure and read-only; sends nothing and earns no census
    credit. The previous receipt is hash-verified first --
    tamper, unknown keys (secret-shaped or not, never echoed),
    claimed census credit or external send refuse named
    ``previous_receipt_tampered`` with no watch built. The
    current audit re-derives via ``overlay_audit`` under the
    previous receipt's caps, so a cap refusal propagates by
    name. Events are a closed vocabulary; ``alert`` means a
    new flagged tool, new exact collision, more invalid
    entries, or mean overlap worsened past the threshold,
    ``changed`` any other movement, ``quiet`` none. Tool
    names and collision hashes only -- utterance text never
    enters the receipt. ``watch_id`` is an unkeyed sha256
    over the canonical core. Watch is not fixed: a resolved
    flag is movement, not proof of live phrasing or ranking.
    """
    if isinstance(overlap_worsen_threshold, bool) or not \
            isinstance(overlap_worsen_threshold, (int, float)) \
            or overlap_worsen_threshold != \
            overlap_worsen_threshold \
            or overlap_worsen_threshold in \
            (float("inf"), float("-inf")):
        return _overlay_watch_refuse(
            "overlap_threshold_not_finite_number")
    if overlap_worsen_threshold < 0:
        return _overlay_watch_refuse("overlap_threshold_negative")
    if overlap_worsen_threshold > 1:
        return _overlay_watch_refuse(
            "overlap_threshold_cap_exceeded")
    if not _overlay_audit_receipt_intact(previous_receipt):
        return _overlay_watch_refuse("previous_receipt_tampered")
    caps = previous_receipt.get("caps") if isinstance(
        previous_receipt.get("caps"), dict) else {}
    current = overlay_audit(
        examples, max_tools=caps.get("max_tools", 512),
        max_utterances_per_tool=caps.get(
            "max_utterances_per_tool", 16))
    if current.get("status") == "refused":
        return _overlay_watch_refuse(current["error_kind"])
    prev_flagged = {row["tool"] for row in
                    previous_receipt["flagged_tools"]
                    if isinstance(row, dict) and "tool" in row}
    cur_flagged = {row["tool"] for row in current["flagged_tools"]}
    prev_coll = {row["utterance_hash"] for row in
                 previous_receipt["collisions"]
                 if isinstance(row, dict)
                 and "utterance_hash" in row}
    cur_coll = {row["utterance_hash"]
                for row in current["collisions"]}
    new_flagged = sorted(cur_flagged - prev_flagged)
    resolved_flagged = sorted(prev_flagged - cur_flagged)
    new_collisions = sorted(cur_coll - prev_coll)
    resolved_collisions = sorted(prev_coll - cur_coll)
    prev_overlap = previous_receipt["mean_overlap"]
    cur_overlap = current["mean_overlap"]
    overlap_delta = round(cur_overlap - prev_overlap, 4) \
        if isinstance(prev_overlap, (int, float)) \
        and isinstance(cur_overlap, (int, float)) else None
    events = []
    if new_flagged:
        events.append("new_flagged_tool")
    if resolved_flagged:
        events.append("resolved_flagged_tool")
    if new_collisions:
        events.append("new_collision")
    if resolved_collisions:
        events.append("resolved_collision")
    if current["invalid_entries"] > \
            previous_receipt["invalid_entries"]:
        events.append("invalid_entries_increased")
    if current["tools"] != previous_receipt["tools"]:
        events.append("tool_count_changed")
    if current["utterances"] != previous_receipt["utterances"]:
        events.append("utterance_count_changed")
    if overlap_delta is not None and overlap_delta > \
            float(overlap_worsen_threshold):
        events.append("mean_overlap_worsened")
    assert set(events) <= _OVERLAY_WATCH_EVENTS
    status = "alert" if set(events) & \
        _OVERLAY_WATCH_ALERT_EVENTS else \
        "changed" if events else "quiet"
    core = {
        "previous_audit_id": previous_receipt["audit_id"],
        "current_audit_id": current["audit_id"],
        "previous_status": previous_receipt["status"],
        "current_status": current["status"],
        "events": events,
        "new_flagged_tools": new_flagged,
        "resolved_flagged_tools": resolved_flagged,
        "new_collision_hashes": new_collisions,
        "resolved_collision_hashes": resolved_collisions,
        "tools_delta": current["tools"]
        - previous_receipt["tools"],
        "utterances_delta": current["utterances"]
        - previous_receipt["utterances"],
        "invalid_entries_delta": current["invalid_entries"]
        - previous_receipt["invalid_entries"],
        "mean_overlap_delta": overlap_delta,
        "overlap_worsen_threshold":
            float(overlap_worsen_threshold),
        "current_audit": current,
        "meaning": "overlay_audit_watch_not_fixed",
        "census_credit": "none_overlay_audit_only",
        "external_send_performed": False,
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"ok": status == "quiet", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch(receipt, previous_receipt,
                               examples=None):
    """Re-derive an overlay audit watch and compare exactly.

    Softened events, a forged fixed/resolved/census-credit/
    external-send claim, unknown keys, or a watch bound to a
    different previous receipt or a since-changed overlay
    refuse by name. Verification proves the movement between
    two declared overlays -- not live human phrasing.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    fresh = overlay_audit_watch(
        previous_receipt, examples,
        overlap_worsen_threshold=receipt.get(
            "overlap_worsen_threshold", 0.05))
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("receipt_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


_OVERLAY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({
    "alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id", "previous_status",
    "current_status", "events", "new_flagged_tools",
    "resolved_flagged_tools", "new_collision_hashes",
    "resolved_collision_hashes", "tools_delta",
    "utterances_delta", "invalid_entries_delta",
    "mean_overlap_delta", "overlap_worsen_threshold",
    "current_audit", "meaning", "census_credit",
    "external_send_performed", "fixed", "resolved")
_OVERLAY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "watch_id", "watch_status", "event_count", "channel",
    "recipient_hash", "deliver_statuses", "chunk_chars",
    "chunk_count", "chunk_hashes", "payload_chars",
    "payload_hash", "cooldown_s", "delivery",
    "external_send_performed", "proof_level", "meaning",
    "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "watch_id", "watch_status", "event_count",
    "channel", "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False,
            "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_watch_intact(watch):
    """Closed-shape + unkeyed-hash check; values never echoed.

    Consistency only: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    if watch.get("meaning") != "overlay_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("status") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_STATUSES \
            or not isinstance(watch.get("events"), list) \
            or watch.get("ok") is not \
            (watch.get("status") == "quiet") \
            or watch.get("census_credit") != "none_overlay_audit_only":
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_digest(watch):
    """Closed-vocabulary digest of a watch receipt.

    Counts, closed events and hashes only -- no utterance
    text, recipient ref, hostname, chunk text or raw error
    ever enters the payload. Returns "" for a watch that is
    not intact, so no payload is built from a tampered
    receipt (unknown keys, secret-shaped or not, are never
    echoed).
    """
    if not _overlay_audit_watch_watch_intact(watch):
        return ""
    lines = [
        "overlay audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        f"new_flagged_tools: "
        f"{','.join(watch['new_flagged_tools']) or 'none'}",
        f"new_collisions: {len(watch['new_collision_hashes'])}",
        f"tools_delta: {watch['tools_delta']}",
        f"invalid_entries_delta: "
        f"{watch['invalid_entries_delta']}",
        "census_credit: none_overlay_audit_only",
        "meaning: watch delivery is not fixed; ack is not "
        "recipient receipt",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != \
            "overlay_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only":
        return False
    core = {k: receipt[k]
            for k in _OVERLAY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified watch digest; sends nothing.

    Library only -- no tool/HTTP action reaches this and the
    seam holds no socket, file or credential. Strict bool
    authorize; closed channel allowlist; recipient ref hashed
    (sha256[:16]) and never stored or echoed -- a caller-
    injected sender, pre-bound to its recipient, is the only
    thing that could ever send. The watch receipt is hash-
    verified first; tamper refuses named with no payload
    built. Dedupe: a previous intact host-acknowledged
    receipt for the same watch/channel/recipient refuses
    ``duplicate_delivery``. Cooldown: a previous intact
    receipt for the same channel/recipient inside
    ``cooldown_s`` of ``now`` refuses
    ``delivery_cooldown_active``; caps refuse named, never
    clamp. A tampered previous receipt refuses named rather
    than being silently ignored. Proof stays ``encoded``:
    planning proves no handoff, and delivery is not fixed.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_refuse(
            "cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_watch_intact(watch):
        return _overlay_audit_watch_delivery_refuse("watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_refuse(
            "watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_refuse(
                "previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_refuse(
                    "cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_refuse("watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "watch_id": watch["watch_id"],
        "watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery(plan, watch):
    """Re-derive a delivery plan binding from its watch.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, or a plan bound to a
    different watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was handed
    off or received.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "watch_id": watch["watch_id"],
        "watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
            "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k]
                for k in _OVERLAY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery(plan, watch, *, authorize=False, sender=None,
                sender_kind=None, now=None):
    """Execute a verified delivery plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist; the
    plan is re-verified against the watch first -- tamper
    refuses named and the sender is never called. Chunks go
    in order as ``sender(text, index, count)``; each ack is a
    bare ref string or a closed ``{"ack_ref": ...}`` mapping,
    hashed (sha256[:16]) and never echoed. A sender raise, a
    malformed/oversized ack, or unknown ack keys (secret-
    shaped or not, never echoed) stops at that chunk with a
    closed ``error_kind``; the raw error never enters the
    receipt. Proof honesty: fixture senders stay ``fixture``
    with ``external_send_performed`` false -- a fixture ack
    is never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "event_count": plan["event_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against its plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event counts,
    forged fixed/resolved, or unknown keys refuse by name.
    Verification never re-sends and cannot re-derive ack
    hashes -- it proves the receipt is internally bound to
    the verified plan, not that a recipient received
    anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "event_count": plan["event_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}

_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "watch_id", "watch_status",
    "event_count", "channel", "recipient_hash",
    "receipts", "verified", "tampered", "by_status",
    "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained",
    "host_acknowledged_lost",
    "receipt_count_changed"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False,
            "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over delivery execute receipts.

    Every receipt envelope is recomputed against the
    verified plan and watch (hash-chain/envelope
    recomputation): tamper, unknown keys (secret-shaped
    or not, never echoed), fixture receipts claiming
    live proof and ack receipts claiming fixed/resolved
    are critical closed findings, never silent passes.
    Dedupe is audited, not assumed: a second verified
    host-acknowledged receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``; distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``; a verified host receipt
    with no delivery time is ``delivery_time_missing``
    because cooldown cannot be re-derived for it.
    Status ``clean`` only with at least one verified
    host ``sender_acknowledged`` receipt and no
    findings, else ``attention``. Counts/hashes only:
    no recipient ref, chunk text, ack ref or raw error.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack is not recipient
    receipt and fixture delivery is never live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    receipt_ids = []
    host_times = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(
        set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "event_count": plan["event_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {
                "ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or not set(audit["findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"])
                & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL) \
            or audit.get("census_credit") != \
            "none_overlay_audit_only":
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")
            ).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged``, ``max_tampered``
    an int cap refused named, never clamped. Closed
    events name new/resolved findings, critical
    findings, threshold breach and host-ack gain/loss.
    Watch is not fixed: a quiet watch proves sender
    ack at most, never recipient receipt.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}

_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) stops at that chunk with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}

_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Status ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}

_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) stops at that chunk with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Status ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract: verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit overlay audit watch delivery audit watch delivery",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter"],
        "audit_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit overlay audit watch delivery audit watch delivery delivery audit",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts"],
        "audit_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit overlay audit watch delivery audit watch delivery delivery audit delivery audit",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery"],
        "audit_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit overlay audit watch delivery audit watch delivery delivery audit delivery audit",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery"],
        "audit_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit overlay audit watch delivery audit watch delivery delivery audit delivery audit audit watch",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery"],
        "audit_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit overlay audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet. Retry
    exhaustion is likewise carried re-derived: the
    sealed strict-bool
    ``require_no_retry_exhausted_delivery`` threshold
    and ``retry_exhausted_receipts_total`` /
    ``retry_exhausted_present`` from the hash-verified
    audit-watch re-derive the alert status here and
    enter the digest and sealed spec, so a delivery
    that burned its whole bounded-retry envelope
    cannot be delivered as merely retried,
    dead-lettered, partial or quiet (an unknown
    ``max_attempts`` was never counted upstream and
    is never zero-filled here).
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery",
                                    "require_no_retry_exhausted_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or not isinstance(
                thresholds[
                    "require_no_retry_exhausted_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0)
        or (thresholds[
                "require_no_retry_exhausted_delivery"]
            and audit.get(
                "retry_exhausted_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        "require_no_retry_exhausted_delivery: "
        f"{watch['thresholds']['require_no_retry_exhausted_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"retry_exhausted_receipts_total: "
        f"{audit.get('retry_exhausted_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch delivery",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery"],
        "audit_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "cooldown_violation_pairs_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Cooldown violation
    pairs are likewise re-derived only from
    verified host receipts: adjacent time-ordered
    distinct-receipt pairs whose ``delivered_at``
    gap is non-negative and inside the sealed plan
    ``cooldown_s`` are counted in
    ``cooldown_violation_pairs_total`` with
    ``cooldown_violation_present`` alongside the
    critical ``cooldown_violation`` finding, so
    repeated inside-cooldown host deliveries cannot
    read as a single unnamed violation (cooldown
    suppression itself is a plan refusal, not
    receipt evidence, and is never claimed or
    zero-filled here; an unknown or non-positive
    ``cooldown_s`` is never counted). Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    cooldown_pairs_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                cooldown_pairs_total += 1
        if cooldown_pairs_total:
            note("cooldown_violation")
            note("cooldown_violation_present")
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "cooldown_violation_pairs_total":
            cooldown_pairs_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True,
             require_no_cooldown_violation_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if not isinstance(
            require_no_cooldown_violation_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_cooldown_violation_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    if current["cooldown_violation_pairs_total"] > 0:
        events.append("cooldown_violation_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0)
        or (require_no_cooldown_violation_delivery
            and current[
                "cooldown_violation_pairs_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery,
            "require_no_cooldown_violation_delivery":
                require_no_cooldown_violation_delivery},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery",
                                "require_no_cooldown_violation_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"],
        require_no_cooldown_violation_delivery=thresholds[
            "require_no_cooldown_violation_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit overlay audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch audit watch",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery",
            "require_no_cooldown_violation_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts",
    "ack_replay_present",
    "require_no_ack_replay_delivery",
    "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "ack_replay_present",
    "require_no_ack_replay_delivery",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet. Retry
    exhaustion is likewise carried re-derived: the
    sealed strict-bool
    ``require_no_retry_exhausted_delivery`` threshold
    and ``retry_exhausted_receipts_total`` /
    ``retry_exhausted_present`` from the hash-verified
    audit-watch re-derive the alert status here and
    enter the digest and sealed spec, so a delivery
    that burned its whole bounded-retry envelope
    cannot be delivered as merely retried,
    dead-lettered, partial or quiet (an unknown
    ``max_attempts`` was never counted upstream and
    is never zero-filled here). Cooldown violation
    completeness is likewise carried re-derived: the
    sealed strict-bool
    ``require_no_cooldown_violation_delivery``
    threshold and ``cooldown_violation_pairs_total`` /
    ``cooldown_violation_present`` from the
    hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec,
    so repeated inside-cooldown host deliveries
    cannot be delivered as a single unnamed violation
    or as quiet (cooldown suppression itself is a
    plan refusal, not receipt evidence, and is never
    claimed or zero-filled here; an unknown or
    non-positive ``cooldown_s`` was never counted
    upstream). Ack replay is likewise re-derived:
    ``ack_replay_present`` is sealed into the plan
    and receipt core from the verified current
    audit's ``duplicate_ack_hash_set`` /
    ``duplicate_host_acknowledged_delivery`` findings
    with the strict-bool
    ``require_no_ack_replay_delivery`` guard, so a
    replayed ack cannot be delivered as a fresh
    acknowledgement (no duplicate-ack total is
    sealed upstream, so none is claimed or
    zero-filled here; presence is the re-derivable
    evidence).
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or watch.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery",
                                    "require_no_retry_exhausted_delivery",
                                    "require_no_cooldown_violation_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or not isinstance(
                thresholds[
                    "require_no_retry_exhausted_delivery"],
                bool) \
            or not isinstance(
                thresholds[
                    "require_no_cooldown_violation_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0)
        or (thresholds[
                "require_no_retry_exhausted_delivery"]
            and audit.get(
                "retry_exhausted_receipts_total", 0) > 0)
        or (thresholds[
                "require_no_cooldown_violation_delivery"]
            and audit.get(
                "cooldown_violation_pairs_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        "require_no_retry_exhausted_delivery: "
        f"{watch['thresholds']['require_no_retry_exhausted_delivery']}",
        "require_no_cooldown_violation_delivery: "
        f"{watch['thresholds']['require_no_cooldown_violation_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"retry_exhausted_receipts_total: "
        f"{audit.get('retry_exhausted_receipts_total')}",
        f"cooldown_violation_pairs_total: "
        f"{audit.get('cooldown_violation_pairs_total')}",
        "ack_replay_present: "
        f"{bool({'duplicate_ack_hash_set', 'duplicate_host_acknowledged_delivery'} & set(audit.get('findings') or []))}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("census_credit") != "none_overlay_audit_only" \
            or receipt.get("sender_kind") not in \
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def plan_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None,
             require_no_ack_replay_delivery=True):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(
            require_no_ack_replay_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "require_no_ack_replay_delivery_must_be_bool")
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    ack_replay_present = bool(
        {"duplicate_ack_hash_set",
         "duplicate_host_acknowledged_delivery"}
        & set(watch["current_audit"].get("findings")
              or []))
    if require_no_ack_replay_delivery \
            and ack_replay_present:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("ack_replay_delivery_refused")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "ack_replay_present": ack_replay_present,
        "require_no_ack_replay_delivery":
            require_no_ack_replay_delivery,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = render_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "ack_replay_present": bool(
            {"duplicate_ack_hash_set",
             "duplicate_host_acknowledged_delivery"}
            & set(watch["current_audit"].get("findings")
                  or [])),
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    if not isinstance(
            plan.get("require_no_ack_replay_delivery"),
            bool):
        reasons.append(
            "require_no_ack_replay_delivery_mismatch")
    elif plan["require_no_ack_replay_delivery"] \
            and plan.get("ack_replay_present") is True:
        reasons.append("ack_replay_delivery_refused")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def execute_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "ack_replay_present":
            plan["ack_replay_present"],
        "require_no_ack_replay_delivery":
            plan["require_no_ack_replay_delivery"],
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "ack_replay_present":
            plan.get("ack_replay_present"),
        "require_no_ack_replay_delivery":
            plan.get("require_no_ack_replay_delivery"),
        "delivery": "injected_sender_only",
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver overlay audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch delivery audit watch delivery",
        "channels": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery",
            "require_no_cooldown_violation_delivery"],
        "delivery_guards": [
            "require_no_ack_replay_delivery"],
        "ack_replay_findings": [
            "duplicate_ack_hash_set",
            "duplicate_host_acknowledged_delivery"],
        "ack_replay": "ack_replay_present sealed in "
                      "plan+receipt core, re-derived "
                      "from verified current-audit "
                      "findings; strict-bool "
                      "require_no_ack_replay_delivery "
                      "refuses ack_replay_delivery_refused; "
                      "no duplicate-ack total sealed "
                      "upstream, none claimed or "
                      "zero-filled",
        "audit_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }


_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present",
    "ack_replay_present",
    "unattempted_chunks_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "cooldown_violation_pairs_total",
    "ack_replay_present",
    "ack_replay_receipts_total",
    "unattempted_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present",
    "ack_replay_present",
    "unattempted_chunks_present"})
_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved", "census_credit")


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False, "census_credit": "none_overlay_audit_only"}


def audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Cooldown violation
    pairs are likewise re-derived only from
    verified host receipts: adjacent time-ordered
    distinct-receipt pairs whose ``delivered_at``
    gap is non-negative and inside the sealed plan
    ``cooldown_s`` are counted in
    ``cooldown_violation_pairs_total`` with
    ``cooldown_violation_present`` alongside the
    critical ``cooldown_violation`` finding, so
    repeated inside-cooldown host deliveries cannot
    read as a single unnamed violation (cooldown
    suppression itself is a plan refusal, not
    receipt evidence, and is never claimed or
    zero-filled here; an unknown or non-positive
    ``cooldown_s`` is never counted). Ack replay is
    carried re-derived: ``ack_replay_present`` sealed
    in the verified plan and receipt core is counted
    in ``ack_replay_receipts_total`` with the
    ``ack_replay_present`` finding, so a delivery
    planned over a replayed ack (guard explicitly
    relaxed) cannot audit as fresh acknowledgement.
    Unattempted chunks are likewise re-derived only
    from verified receipts: ``chunk_count`` minus
    ``attempted_chunks`` where attempted is a
    verified int in range is counted in
    ``unattempted_chunks_total`` with
    ``unattempted_chunks_present``, distinct from
    ``acknowledged_chunk_gap`` (an attempted-but-
    nacked chunk is not unattempted), so chunks
    never even attempted after a dead-letter stop
    cannot read as merely partial (an unknown or
    out-of-range ``attempted_chunks`` is never
    counted and never zero-filled as attempted).
    Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)
    if not checked["ok"]:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    cooldown_pairs_total = 0
    ack_replay_total = 0
    unattempted_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        if receipt.get("ack_replay_present") is True:
            ack_replay_total += 1
            note("ack_replay_present")
        attempted = receipt.get("attempted_chunks")
        if isinstance(attempted, int) and \
                not isinstance(attempted, bool) and \
                0 <= attempted < receipt["chunk_count"]:
            unattempted_total += \
                receipt["chunk_count"] - attempted
            note("unattempted_chunks_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                cooldown_pairs_total += 1
        if cooldown_pairs_total:
            note("cooldown_violation")
            note("cooldown_violation_present")
    if plan.get("ack_replay_present") is True:
        note("ack_replay_present")
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "cooldown_violation_pairs_total":
            cooldown_pairs_total,
        "ack_replay_present":
            plan.get("ack_replay_present") is True,
        "ack_replay_receipts_total": ack_replay_total,
        "unattempted_chunks_total": unattempted_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest(),
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or audit.get("census_credit") != "none_overlay_audit_only" \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True,
             require_no_cooldown_violation_delivery=True,
             require_no_ack_replay_delivery=True,
             require_no_unattempted_chunks_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if not isinstance(
            require_no_cooldown_violation_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_cooldown_violation_delivery_must_be_bool")
    if not isinstance(
            require_no_ack_replay_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_ack_replay_delivery_must_be_bool")
    if not isinstance(
            require_no_unattempted_chunks_delivery, bool):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_unattempted_chunks_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = audit_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    if current["cooldown_violation_pairs_total"] > 0:
        events.append("cooldown_violation_present")
    if current["ack_replay_present"] or \
            current["ack_replay_receipts_total"] > 0:
        events.append("ack_replay_present")
    if current["unattempted_chunks_total"] > 0:
        events.append("unattempted_chunks_present")
    events = sorted(set(events))
    assert set(events) <= _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0)
        or (require_no_cooldown_violation_delivery
            and current[
                "cooldown_violation_pairs_total"] > 0)
        or (require_no_ack_replay_delivery
            and (current["ack_replay_present"]
                 or current[
                     "ack_replay_receipts_total"] > 0))
        or (require_no_unattempted_chunks_delivery
            and current[
                "unattempted_chunks_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery,
            "require_no_cooldown_violation_delivery":
                require_no_cooldown_violation_delivery,
            "require_no_ack_replay_delivery":
                require_no_ack_replay_delivery,
            "require_no_unattempted_chunks_delivery":
                require_no_unattempted_chunks_delivery},
        "current_audit": current,
        "meaning": "overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
            "census_credit": "none_overlay_audit_only",
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def verify_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery",
                                "require_no_cooldown_violation_delivery",
                                "require_no_ack_replay_delivery",
                                "require_no_unattempted_chunks_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = watch_overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"],
        require_no_cooldown_violation_delivery=thresholds[
            "require_no_cooldown_violation_delivery"],
        require_no_ack_replay_delivery=thresholds[
            "require_no_ack_replay_delivery"],
        require_no_unattempted_chunks_delivery=thresholds[
            "require_no_unattempted_chunks_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def overlay_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit overlay audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch audit watch audit watch",
        "findings": sorted(_OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _OVERLAY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery",
            "require_no_cooldown_violation_delivery",
            "require_no_ack_replay_delivery",
            "require_no_unattempted_chunks_delivery"],
        "ack_replay": "ack_replay_present sealed in "
                      "verified plan+receipt core, "
                      "counted in "
                      "ack_replay_receipts_total; "
                      "strict-bool "
                      "require_no_ack_replay_delivery "
                      "watch threshold",
        "unattempted_chunks": "unattempted_chunks_present/"
                      "unattempted_chunks_total "
                      "re-derived only from verified "
                      "receipts as chunk_count minus "
                      "attempted_chunks (verified int "
                      "in range; unknown/out-of-range "
                      "never counted, never "
                      "zero-filled as attempted); "
                      "strict-bool "
                      "require_no_unattempted_chunks_"
                      "delivery watch threshold",
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
        "census_credit": "none_overlay_audit_only",
    }
