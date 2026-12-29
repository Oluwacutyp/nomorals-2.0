# System-message census — designed presentation + copyable commands

Owner orders 2026-12-11: (1) every command a system message tells
you to type is individually tap-to-copy, never copy-the-whole-
message; (2) system messages — not normal Devon chat — get dynamic
designed formatting (fonts, buttons, tables, line art, emoji);
(3) completeness is provable: this census names every system
surface and its status. Anything out of scope is named with the
reason, not silently skipped.

## How completeness is achieved (the funnels, not per-screen edits)

System text reaches a chat through a small number of funnels.
The treatment lives in the funnels, so a surface cannot bypass it
by forgetting to opt in:

| Funnel | What rides it | Treatment |
|---|---|---|
| `ChatGateway.send` with a system signal (`origin_command`, `output_kind`, buttons/reply-keyboard, non-chat `durable_kind`, or explicit `system=True`) | every command reply, error/refusal, help screen, shop/game/party/music screen, notifier push, scheduler/autonomy report, broadcast | commands marked copyable before dialect conversion (`gateway._present_outbound(mark_commands=…)`) |
| `gateway.present_outbound` | control replies (pre-conversion), living-card sends and edits | same marking |
| `ChatGateway.send_file` caption (origin/output/buttons) | media-headed system outputs | same marking on the caption |
| `tgbot_buttons.append_action_lines` | userbot action lines (send, media caption, edit) | each action command is a copyable span (`<code>` on HTML wire, house code span otherwise) |
| WhatsApp bridges' `buttonLines` (Node + Go) | overflow/degraded button lines on WhatsApp | command in ```mono```, individually long-press-copyable |
| `Notifier._deliver` → `output_style.format_system_output` | all pushed outputs | family header (emoji + Unicode-font name) + divider + body; intensity-aware |
| `typography.Card` / `present.Doc` renders | card-composed screens (menus, boards, stat screens) | already designed (sections, stat grids, boards, stamp); commands inside marked at the gateway |
| Direct adapter system cards (map-mark confirmation) | location system notices | marked at the call site, platform-aware |

Plain Devon conversational chat carries none of the system
signals, so it is byte-identical to before — that boundary is the
owner's own distinction.

## Per-platform rendering (honest degradation)

| Platform | Copyable command | Tables | Frames/dividers |
|---|---|---|---|
| Telegram bot | `<code>` entity — tap copies exactly the command | monospace fence → `<pre>` | full line art |
| Telegram userbot | `<code>` entity (entities are not bot-only) / house span under Telethon markdown | same | full; buttons degrade to copyable action lines |
| WhatsApp | ```mono``` — long-press copy | ```mono``` fence; markdown tables may render as PNG via the existing table-image path | light/rounded art (heavy rules render unevenly) |
| Discord / web | markdown code span | markdown fence | full |
| Local console / SMS | **plain, unmarked** — nothing to tap; backticks would be noise | labelled rows (`Header: value`) | plain/light |

## Command surfaces — the whole registry

1359 registered commands (882 public), every one answering through
the control-reply funnel above; help/catalogue/detail screens for
each (`/help`, `/help <command>`, `/list`, `/menu`) ride the same
funnel, so usage lines, examples, related-command lines, errors
("`/x` needs N argument(s) — `/help x`…") and refusals all carry
copyable spans. Grouped by the registry's own `LIST_GROUPS`
(the same table `/list` renders; counts sum to 1359; re-derived by
`tests/test_stale_numbers.py`):

| Group | Count | Commands |
|---|---:|---|
| her day — state & control | 64 | /status, /ping, /platforms, /mood, /stage, /model, /providers, /say, /power, /proposals, /approve, /deny, /start, /stop, /quit, /mode, /agent, /chatmode, /style, /stylepin, /doctor, /registry, /core, /context, /organs, /museum, /library, /analytics, /airports, /flight, /burn, /share, /arena-research, /profile, /mind, /spend, /budget, /spending, /mandate, /balances, /fx, /goal, /goals, /careers, /recruit, /ticket, /triage, /ideas, /insights, /subscriptions, /recurring, /trade, /import, /alert, /cost, /heal, /errors, /diagnose, /tour, /pulse, /motivation, /briefing, /stream, /plain |
| search & research | 29 | /search, /searchdeep, /searchleads, /money, /searchhist, /research, /news, /osint, /dns, /scan, /audit, /whois, /ports, /brief, /competitor, /aeo, /alternatives, /compute, /soundtrack, /soundscape, /evidence, /consensus, /papergraph, /scholar, /readpaper, /devask, /explain, /regex, /fmt |
| wisdom keeper — corpus · history · practice | 2 | /wisdom, /wis |
| building for real — code & missions | 38 | /code, /py, /devon, /general, /swarm, /task, /gen, /data, /evolve, /upgrade, /arena, /trial, /identity, /book, /exec, /apps, /fix, /structure, /deliver, /checkpoint, /checkpoints, /rewind, /novel, /books, /skills, /skilldoctor, /intake, /xread, /plugin, /plugins, /delegate, /workflow, /plan, /grill-me, /computer, /host, /installed, /build |
| media system — music · playback · video · podcast | 135 | /media, /music, /play, /mylist, /save, /video, /videocall, /map-route, /headline, /teardown, /movie, /explore, /director, /vidprompt, /promptgallery, /hub, /podcast, /zip, /audio, /overview, /character, /audiobook, /distribute, /dj, /mix, /download, /tiktok, /ttdl, /instagram, /spotify, /aio, /produce, /like, /dislike, /shorts, /animato, /clip, /trend, /trendops, /caption, /imggen, /outfit, /poster, /trellis, /unirig, /blender, /mocap, /cloudcam, /live, /project, /facemcap, /facemesh, /g2p, /vtuber, /sham, /songrecon, /musicnote, /smarthome, /camwall, /robot, /kinect, /hardware, /steal, /sticker, /convert, /gif, /emoji, /customemoji, /emojiart, /react, /setsticker, /salvarfig, /liststickers, /listarfig, /delsticker, /stickreact, /reactmsg, /theme, /bubblecolor, /wallpaper, /themecheck, /audiosticker, /saudio, /birthday, /bday, /birthdays, /bdays, /richmsg, /card, /create, /design, /design_identity, /design_card, /design_audit, /design_benchmark, /design_preview, /design_tokens, /design_checklist, /awoo, /baka, /bite, /blush, /bonk, /bored, /bully, /cringe, /cry, /cuddle, /dance, /facepalm, /feed, /glomp, /handhold, /handshake, /happy, /highfive, /hug, /kiss, /laugh, /lick, /nom, /pat, /poke, /pout, /shrug, /slap, /sleep, /smile, /smug, /stare, /thumbsup, /tickle, /wave, /wink, /yeet |
| anime — lookup · schedules · pictures | 34 | /anime, /manga, /anichar, /charpic, /staff, /studio, /episodes, /animechars, /trailer, /streaming, /animereview, /genres, /genre, /topanime, /topmanga, /popular, /trending, /airing, /upcoming, /season, /topchars, /anischedule, /nextep, /recommend, /randomanime, /randommanga, /randomchar, /animequote, /favorite, /whatanime, /waifu, /neko, /kitsune, /husbando |
| fun one-shots — jokes · facts · pictures · space | 22 | /joke, /dadjoke, /progjoke, /chuck, /fact, /fact2, /catfact, /numfact, /advice, /quote, /dog, /cat, /fox, /meme, /riddle, /8ball, /choose, /activity, /pokemon, /history, /nasa, /calc |
| makers & tools — cards · qr · links · bible | 22 | /qcard, /canvasquote, /iqc, /wndwqute, /meme2, /fakemsg, /fakettc, /nokiamsg, /fakeff, /fakeffduo, /ffgirl, /removebg, /imgedit, /productshot, /flyer, /qr, /ocr, /shorturl, /unshorten, /bible, /couplepp, /pp |
| mock screens — authored chat screens | 1 | /mock |
| font library — her stocked typefaces | 1 | /fonts |
| chat & privacy — your chats · your accounts | 79 | /archive, /unarchive, /mutechat, /unmutechat, /readchat, /unreadchat, /star, /unstar, /forward, /unsend, /edit, /editmsg, /antiedit, /block, /unblock, /anticall, /calldesk, /fakecall, /disappear, /fade, /autoread, /autotyping, /alwaysonline, /autoviewstatus, /autodl, /autoreact, /pmblocker, /autobio, /autovv, /setprefix, /echo, /statusmention, /statusreact, /poststatus, /gstatus, /statusaud, /statusviewers, /sendonce, /sendnote, /chanstory, /channeltexts, /convtexts, /convtxt, /banchecker, /gcstatus, /statusinfo, /pollres, /tagall, /hidetag, /antitag, /fakequote, /viewonce, /vv, /joinlink, /newgroup, /newchannel, /leave, /myprofile, /privacy, /makepoll, /vcf, /addcontact, /account, /sendloc, /sendcontact, /find, /findall, /searchall, /sendlater, /deletechat, /clearhistory, /radar, /contact, /botprofile, /invoice, /labels, /catalog, /broadcast, /wpay |
| memory & thinking | 51 | /remember, /recall, /forget, /memories, /think, /benchmark, /redteam, /review, /representations, /tutor, /learn, /ekiti, /course, /health, /train, /form, /film, /graph, /route, /eta, /congestion, /immune, /impossible, /scene, /board, /photo, /extensions, /wiki, /filmcraft, /effect, /artist, /people, /commitments, /decisions, /planning, /iddocs, /focus, /assets, /legacy, /family, /household, /show, /life, /prefs, /presence, /publicface, /agency, /autonomy, /braineval, /cognition, /characters |
| games — 48, DM + group, start them directly | 69 | /game, /inventory, /equip, /unequip, /repair, /level, /skill, /title, /stats, /daily, /mastery, /gift, /wordchain, /hangman, /numberguess, /two_truths, /wyrr, /spy, /auction, /trivia, /mafia, /king, /story, /rpg, /market, /duel, /quizduel, /case, /world, /escape, /political, /poker, /ttt, /bulls, /craps, /memory, /mines, /wordle, /bingo, /2048, /snake, /connect4, /battleship, /blackjack, /roulette, /slots, /miniapp, /gtrip, /predict, /gomoku, /reversi, /checkers, /20q, /rps, /digits, /sudoku, /anagram, /cryptogram, /math, /npc, /dm, /charagent, /pvp, /raid, /laser, /uno, /clicker, /guesssong, /namethetune |
| voice & vision | 15 | /tts, /speak, /stt, /voice, /look, /image, /lens, /vision, /voices, /clonevoice, /sing, /translate, /tl, /i18n, /sentence |
| tools & automation | 149 | /schedule, /db, /storage, /artifact, /api, /proxy, /tor, /onion, /combo, /enum, /recon, /subbrute, /chain, /disclose, /seed, /bin, /toolhub, /workspace, /syshealth, /record, /macro, /file, /files, /publish, /notify, /proactive, /mission, /features, /decode, /cookies, /cookielab, /cipher, /monitor, /watcher, /investigate, /breach, /bet, /desk, /markets, /pattern, /apk, /re, /pump, /finance, /weather, /places, /food, /hotels, /personal_health, /personal_finance, /tz, /map, /email, /gmail, /mail, /inbox, /routine, /home, /store, /shop, /track, /untrack, /trip, /travelclient, /contract, /legal, /contracts, /regwatch, /uprofile, /vnote, /match, /cgroup, /challenge, /room, /scam, /scamcheck, /passport, /truecost, /value, /valuepick, /watch, /send, /leads, /panel, /connectors, /connect, /keys, /provision, /models, /mcp, /control, /a2a, /llmguard, /prompt, /pair, /owner, /sudo, /massreact, /pollvote, /chfollow, /obroadcast, /relay, /notion, /gcal, /trello, /exness, /stripe, /sec, /security, /av, /guardrails, /content, /drafts, /day, /calendar, /repurpose, /engage, /cases, /runs, /jobs, /craft, /webgame, /worldmodel, /glossary, /read, /tempmail, /checkmail, /vnumber, /checksms, /browser, /fleet, /webnav, /takeover, /paper, /backup, /env, /mesh, /hubserver, /native, /offline, /devonos, /powerplan, /sysprofile, /datasci, /integrations, /trigger, /sync, /location, /travel |
| platform control — updates & restarts | 4 | /update, /pull, /deploy, /restart |
| groups & communities | 128 | /rules, /member, /lookup, /getpp, /phone, /glog, /gsettings, /strikes, /setlog, /unsetlog, /log, /nolog, /lock, /unlock, /locks, /recheck, /joinq, /captcha, /raidtime, /raidactiontime, /autoantiraid, /console, /groups, /ghealth, /digest, /community, /gbackup, /undonotice, /flag, /rep, /repclear, /repdismiss, /balance, /mine, /work, /pay, /gshop, /thanks, /quests, /treasury, /tokens, /deposit, /withdraw, /rob, /bail, /coinflip, /top, /tax, /grant, /drop, /claim, /property, /buyproperty, /sellproperty, /rent, /listproperty, /auctions, /mortgage, /insure, /gear, /heist, /bunker, /shoot, /kill, /assassinate, /sabotage, /gang, /war, /police, /bounty, /claimdrop, /poll, /vote, /milestones, /contributions, /boards, /webshot, /webrec, /mute, /unmute, /ban, /unban, /kick, /warn, /unwarn, /promote, /demote, /perms, /pin, /unpin, /purge, /slowmode, /report, /appeal, /massreport, /tban, /resetwarns, /newfed, /delfed, /fban, /funban, /myfeds, /fedinfo, /fedjoin, /fedleave, /fedadmin, /fedsync, /fedauto, /fedban, /cleanup, /rmdeleted, /rminactive, /onlineusers, /tagadmins, /listadmins, /tag, /bansender, /unbansender, /reactwipe, /boosters, /party, /ajo, /addbot, /directory, /modsync, /motw, /referral, /welcomequests |
| living-world arena — seasons · nightlife · governance | 211 | /arena_home, /arena_checkin, /arena_wallet, /arena_deposit, /arena_withdraw, /arena_interest, /arena_launder, /arena_shield, /arena_work, /arena_jobs, /arena_rent, /arena_night, /arena_club, /arena_bottle, /arena_party, /arena_spray, /arena_hustle, /arena_heist, /arena_heist_start, /arena_heist_join, /arena_heist_go, /arena_rob, /arena_snitch, /arena_markets, /arena_buy, /arena_sell, /arena_portfolio, /arena_property, /arena_season, /arena_gov, /arena_citizen, /arena_offices, /arena_nominate, /arena_vote, /arena_referendum, /arena_tax, /arena_passport, /arena_visa, /arena_board, /arena_board_join, /arena_board_roll, /arena_board_buy, /arena_config, /arena_fun, /arena_minigame, /arena_minigame_answer, /arena_streak, /arena_theme, /arena_fun_event, /arena_season_arc, /arena_coop, /arena_duel, /arena_fonts, /arena_festival, /arena_chronicle, /arena_world_map, /arena_design_audit, /arena_today, /arena_claim, /arena_journey, /arena_poster, /arena_quest, /arena_quickstart, /arena_register, /arena_paycheck, /arena_promotion, /arena_depart, /arena_return, /arena_land, /arena_districts, /arena_plots, /arena_buyland, /arena_build, /arena_buildall, /arena_giftland, /arena_sellland, /arena_buylisted, /arena_myplots, /arena_collectrent, /arena_blackmarket, /arena_landbarons, /arena_landconfig, /arena_combat, /arena_boss, /arena_boss_join, /arena_boss_strike, /arena_contracts, /arena_armoury, /arena_hire, /arena_troops, /arena_clash, /arena_ring, /arena_ring_join, /arena_ring_bust, /arena_defense, /arena_jail, /arena_bail, /arena_appeal, /arena_pardon, /arena_council, /arena_decree, /arena_ticket, /arena_bunker, /arena_safe, /arena_offshore, /arena_wire, /arena_casino, /arena_slots, /arena_odds, /arena_crash, /arena_rich_list, /arena_news, /arena_kingmakers, /arena_world, /arena_register_world, /arena_travel, /arena_relocate, /arena_passport2, /arena_visa2, /arena_pass, /arena_titles, /arena_life, /arena_life_needs, /arena_life_career, /arena_life_study, /arena_life_gigs, /arena_life_market, /arena_life_home, /arena_life_business, /arena_life_transport, /arena_life_bank, /arena_life_missions, /arena_life_gems, /arena_life_politics, /arena_empire, /arena_empire_work, /arena_empire_paytax, /arena_empire_transport, /arena_empire_garage, /arena_empire_promotion, /arena_empire_quest, /arena_empire_collect, /arena_empire_deposit, /arena_empire_land, /arena_empire_auction, /arena_empire_rentinfo, /arena_empire_pass, /arena_empire_checkout, /arena_empire_bunker, /arena_empire_safe, /arena_empire_council, /arena_empire_decree, /arena_empire_hub, /arena_empire_mercenary, /arena_empire_vest, /arena_empire_mine, /arena_empire_index, /arena_empire_bail, /arena_tournament, /arena_tournament_enter, /arena_tournament_withdraw, /arena_tournament_bet, /arena_tournament_tactic, /arena_tournament_bracket, /arena_tournament_honours, /arena_tournament_advance, /arena_land_card, /arena_rich_list_card, /arena_tournament_card, /arena_dice, /arena_canary, /arena_carnival, /arena_carnival_pass, /arena_carnival_stalls, /arena_carnival_games, /arena_carnival_shows, /arena_carnival_quest, /arena_carnival_board, /arena_carnival_advance, /arena_guild, /arena_guild_found, /arena_guild_join, /arena_guild_leave, /arena_guild_treasury, /arena_guild_quests, /arena_guild_war, /arena_guild_diplomacy, /arena_guild_board, /festival_card, /arena_moment_card, /arena_saga, /arena_saga_choose, /arena_saga_rep, /arena_saga_npc, /arena_saga_history, /arena_seasonal, /arena_seasonal_calendar, /arena_seasonal_next, /arena_seasonal_join, /arena_seasonal_random, /arena_seasonal_stage, /arena_seasonal_titles, /arena_seasonal_board, /arena_christmas_eve, /arena_seasonal_arc, /arena_seasonal_combo, /arena_seasonal_personal, /arena_seasonal_economy, /arena_seasonal_countdown, /arena_seasonal_chain, /arena_seasonal_traditions |
| Devon living floor — exchange · empire · games | 300 | /arena_floor_crypto, /arena_floor_forex, /arena_floor_stocks, /arena_floor_buycrypto, /arena_floor_sellcrypto, /arena_floor_trade, /arena_floor_portfolio, /arena_floor_shop, /arena_floor_buy, /arena_floor_buyland, /arena_floor_land, /arena_floor_rent, /arena_floor_nuke, /arena_floor_bunker, /arena_floor_heal, /arena_floor_treatment, /arena_floor_discharge, /arena_floor_support, /arena_floor_tickets, /arena_floor_wallet, /arena_floor_deposit, /arena_floor_withdraw, /arena_floor_safe, /arena_floor_rob, /arena_floor_shoot, /arena_floor_fish, /arena_floor_mine, /arena_floor_grant, /arena_floor_military, /arena_floor_hire, /arena_floor_armoury, /arena_floor_clash, /arena_floor_bankheist, /arena_floor_bail, /arena_floor_lockdown, /arena_floor_patrol, /arena_floor_ngx, /arena_floor_build, /arena_floor_paytax, /arena_floor_lands, /arena_floor_help, /arena_floor_menu, /arena_floor_register, /arena_floor_daily, /arena_floor_weekly, /arena_floor_claim, /arena_floor_checkin, /arena_floor_quest, /arena_floor_work, /arena_floor_jobs, /arena_floor_apply, /arena_floor_loan, /arena_floor_repay, /arena_floor_crash, /arena_floor_rain, /arena_floor_grab, /arena_floor_odds, /arena_floor_matchbet, /arena_floor_family, /arena_floor_marry, /arena_floor_acceptmarry, /arena_floor_date, /arena_floor_adopt, /arena_floor_divorce, /arena_floor_states, /arena_floor_gov, /arena_floor_passport, /arena_floor_visa, /arena_floor_fly, /arena_floor_vote, /arena_floor_council, /arena_floor_warden, /arena_floor_nightshield, /arena_floor_activeworks, /arena_floor_postwork, /arena_floor_dowork, /arena_floor_cancelwork, /arena_floor_hangar, /arena_floor_buyjet, /arena_floor_buyyacht, /arena_floor_buyisland, /arena_floor_crate, /arena_floor_opencrate, /arena_floor_lore, /arena_floor_map, /arena_floor_shards, /arena_floor_notes, /arena_floor_antibadword, /arena_floor_addbadword, /arena_floor_delbadword, /arena_floor_listbannedwords, /arena_floor_threads, /arena_floor_docai, /arena_floor_emojimix, /arena_floor_logo, /arena_floor_define, /arena_floor_country, /arena_floor_movieinfo, /arena_floor_asawo, /arena_floor_club, /arena_floor_beg, /arena_floor_clanshield, /arena_floor_clanheat, /arena_floor_rr, /arena_floor_scamraid, /arena_floor_rumour, /arena_floor_lowkey, /arena_floor_bank, /arena_floor_cars, /arena_floor_cashout, /arena_floor_cf, /arena_floor_cityheist, /arena_floor_dare, /arena_floor_devjoke, /arena_floor_dice, /arena_floor_eightball, /arena_floor_exit, /arena_floor_flip, /arena_floor_forcesurrender, /arena_floor_gameshop, /arena_floor_guess, /arena_floor_hack, /arena_floor_hospital, /arena_floor_img, /arena_floor_insurance, /arena_floor_jail, /arena_floor_leaderboard, /arena_floor_livescore, /arena_floor_loveserver, /arena_floor_mathgame, /arena_floor_move, /arena_floor_nextmatch, /arena_floor_pardon, /arena_floor_quoteofday, /arena_floor_rank, /arena_floor_roll, /arena_floor_roseday, /arena_floor_run, /arena_floor_scamhunt, /arena_floor_secrets, /arena_floor_sell, /arena_floor_shayari, /arena_floor_ship, /arena_floor_spray, /arena_floor_surrender, /arena_floor_tictactoe, /arena_floor_topgamers, /arena_floor_transfer, /arena_floor_truth, /arena_floor_tweet, /arena_floor_urban, /arena_floor_settlematch, /arena_floor_hug, /arena_floor_kiss, /arena_floor_slap, /arena_floor_bite, /arena_floor_pat, /arena_floor_poke, /arena_floor_cuddle, /arena_floor_dance, /arena_floor_wave, /arena_floor_wink, /arena_floor_blush, /arena_floor_cry, /arena_floor_happy, /arena_floor_sleep, /arena_floor_smile, /arena_floor_smug, /arena_floor_stare, /arena_floor_tickle, /arena_floor_punch, /arena_floor_smack, /arena_floor_compliment, /arena_floor_flirt, /arena_floor_glance, /arena_floor_goodnight, /arena_floor_insult, /arena_floor_roast, /arena_floor_simp, /arena_floor_stupid, /arena_floor_cheers, /arena_floor_bonk, /arena_floor_bully, /arena_floor_cringe, /arena_floor_facepalm, /arena_floor_feed, /arena_floor_handhold, /arena_floor_highfive, /arena_floor_kill, /arena_floor_lick, /arena_floor_nom, /arena_floor_pout, /arena_floor_yeet, /arena_floor_awoo, /arena_floor_baka, /arena_floor_wasted, /arena_floor_animechar, /arena_floor_youtubemedia, /arena_floor_acertijo, /arena_floor_addcash, /arena_floor_givecash, /arena_floor_adv, /arena_floor_alive, /arena_floor_animuquote, /arena_floor_answer, /arena_floor_antidisrespect, /arena_floor_antigames, /arena_floor_blur, /arena_floor_boooooooot, /arena_floor_bountydrop, /arena_floor_claimbounty, /arena_floor_buyvip, /arena_floor_cap, /arena_floor_claimjackpot, /arena_floor_megajackpot, /arena_floor_clean, /arena_floor_coffee, /arena_floor_confirm, /arena_floor_cancel, /arena_floor_dailycap, /arena_floor_del, /arena_floor_delvoice, /arena_floor_forbeslist, /arena_floor_globallb, /arena_floor_groupstatus, /arena_floor_invitebonus, /arena_floor_iplookup, /arena_floor_kingmaker, /arena_floor_kingmakers, /arena_floor_livematch, /arena_floor_mathfact, /arena_floor_sciencefact, /arena_floor_pelicula, /arena_floor_ref, /arena_floor_remove, /arena_floor_respectwatch, /arena_floor_reward, /arena_floor_rvo, /arena_floor_savestatus, /arena_floor_score, /arena_floor_scores, /arena_floor_speed, /arena_floor_stackoverflow, /arena_floor_stsexclude, /arena_floor_stsinclude, /arena_floor_switchfake, /arena_floor_tier, /arena_floor_vo, /arena_floor_waste, /arena_floor_fakemode, /arena_floor_myschedules, /arena_floor_schedule, /arena_floor_unschedule, /arena_floor_setchannel, /arena_floor_sniff, /arena_floor_stealthsend, /arena_floor_targetregion, /arena_floor_torchvoice, /arena_floor_sora, /arena_floor_purge4h, /arena_floor_tagnotadmin, /arena_floor_warnings, /arena_floor_devonai, /arena_floor_play, /arena_floor_leave, /arena_floor_season, /arena_floor_heist, /arena_floor_taxes, /arena_floor_apk, /arena_floor_modmake, /arena_floor_travel, /arena_floor_buypassport, /arena_floor_torchpass, /arena_floor_anticall, /arena_floor_antichannel, /arena_floor_antigroupstatus, /arena_floor_antiviewchannel, /arena_floor_sellplot, /arena_floor_giftplot, /arena_floor_upgrade, /arena_floor_bridgequeue, /arena_floor_councilspend, /arena_floor_dashboard, /arena_floor_landmap, /arena_floor_bridgedrain, /arena_floor_provision, /arena_floor_buybot, /arena_floor_redeem, /arena_floor_webdashboard, /arena_floor_slots, /arena_floor_slotodds, /arena_floor_embassy, /arena_floor_appeal, /arena_floor_stamps, /arena_floor_travelhistory, /arena_floor_mathboard, /arena_floor_pres, /arena_floor_referendum, /arena_floor_impeach, /arena_floor_debate |
| discovery | 5 | /list, /commands, /menu, /help, /pack |

## Pushed / autonomous surfaces (Notifier kinds)

Every producer kind maps to a styled family (`_KIND_OUTPUT_KINDS`
→ `output_style.FAMILY_META`) and delivers through the gateway
with `output_kind` set: briefing/digest/news/pulse, watcher,
monitor, mission(s), finance/price_alert/finance_digest, trading/
marketdesk/betdesk, health/health-drift, research/paper_feed,
system and its many job kinds (backup, triage, immune, ops,
trigger, watchtower, av_sweep, captcha, geofence, inbox,
offline-sync, presence_watch, price_history, render, swarm-board,
training, trial, visual_idle, browser-takeover, delegation),
workflow, partner/weekly_review, media/novel/offer_change/
wisdom-practice, proposal/upgrade_proposal, commitment, game/
arena_researcher, motivation, scheduled (schedule/job), travel
(flight_track/airports_refresh), update, task. Status for all:
**designed (family frame) + copyable commands + contextual
buttons** (buttons from the inline-buttons rounds).

## Tabular / designed data surfaces

| Surface | Status |
|---|---|
| Tournament standings (`standings_text`) | **new: aligned table** (#/Player/Pts) |
| Season leaderboard (`SeasonLeaderboard.render`) | **new: aligned table** (#/Player/Pts/W/G) |
| Math leaderboard | **new: aligned table** (#/Player/W/L/Best streak) |
| Gem shop (`gem_shop_text`) | **new: aligned table** (Item/What/Cost); buy command outside the fence, copyable |
| Game leaderboard (`Leaderboard.render`) | already designed (styled header/names/numbers, medals, divider) — kept |
| Help/menu (`help_menu`, WhatsApp XMD frame) | already designed (framed sections, row markers); commands now copyable via funnel |
| Card stat screens (`Card.stats` grids, boards) | already designed; commands copyable via funnel |
| `style.table` (HTML table helper) | extended: display-width-aware padding (emoji/wide glyphs) |
| Long tables generally | `render_table_pages`: header repeated per page, "… N more rows · page x/y" marker + see-rest hint; nothing silently cut |
| Shop shelves / queues / balances / inventories / search results / party standings | command-reply screens: designed headers where the producer composes a Card, copyable commands everywhere via the funnel; producers with row data can adopt `render_table` — the primitive is shared, adoption is per-producer and listed here as it lands |

## Suggestion / hint / error lines

"try /x", "type /x", usage lines, refusal next-steps, onboarding
hints, shop/game/party/music suggestion lines: all are command
replies or pushes, so the funnel marks each suggested command as
its own span, arguments and `<placeholders>` included
(paste-then-edit). Authored `typography.cmd()` spans already in
producers are protected — never double-marked.

## Named out-of-scope (with reasons)

| Surface | Reason |
|---|---|
| Normal Devon conversational chat | owner's own boundary: system messages only |
| Community crosspost / mirror relays | user content being relayed verbatim, not a system message; rewriting it would alter the user's post |
| Browser live-view captions | progress narration, carries no commands; the summary is brain text |
| Cart-recovery / commerce sender seam | customer-facing commerce copy, not a Devon system surface; no commands to copy |
| Email / SMS bodies, CLI output | no tap-to-copy surface; plain text is the honest form (SMS/local in the platform table) |
| Builder templates (`builders/templates/telegram_bot`) | scaffold code for other bots, not this system's messages |
| Voice notes | audio; nothing to tap |

## Toggles

- `NM_COPYABLE_COMMANDS=off` — disable copyable markup (default on).
- `NM_SYSTEM_STYLE=full|light|plain` — design intensity
  (default full). Plain drops frames/dividers/table fences;
  copyable commands stay unless separately disabled. No per-chat
  settings surface exists for presentation intensity (`/style`
  tunes Devon's reply profile), so env is the honest home today.
