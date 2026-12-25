# Epic #519: Simplify dispatcher orchestration

**Epic issue:** #519
**Milestone:** M6 Autonomous Execution

## Goal

HPW:s dispatcher ska vara lättare att förstå, ändra och testa genom att samla beslut om nästa steg på ett tydligt ställe och minska överlappande kontrollflöde, utan att försvaga befintliga säkerhets- och mergegrindar.

`dispatcher-invoke.sh` är nu 4 137 rader; fler exekveringsvägar gör ändringar svårare att granska och ökar risken för skilda beslut i olika återupptagningsvägar.

Minskningen ska också hålla. Skal-skriptens storleksgränser i `tests/test_dispatcher_shell_size.py` får bara sänkas, men idag märks en överskriden gräns först när PR:ens `pytest`-kontroll blir röd. Den 2026-12-08 klarade #812 förfiningen, PR #837 föll i CI på takgränsen och storyn fick delas i tre (#812, #838, #839). Därför stoppar förfiningen en sådan story innan den implementeras.

Ett beslut som PO svarar på under /implement ska inte kosta en extra session. Den 2026-12-07 satte /implement #775 ett beslutsstopp och PO svarade efter sex minuter. Ändå behövdes ett andra `/unblock` för avlämningens stopp och en hel /refine-session för att skriva in svaret (#823).

Dispatchern ska köra godkänd kod under hela körningen. Den 2026-12-25 bytte sessionen för /implement #1029 gren i samma checkout som dispatcherns skript körs från. Körningen blev röd fast båda sessionerna hade lyckats (#1032). Efter ett sådant grenbyte kör resten av körningen skript från en gren som inte är mergad.

## Scope

In:

- Inventera beslut och dubbla vägar i dispatcherns körning, särskilt i `scripts/dispatcher-invoke.sh`, och förenkla dem utan att ändra utfallet för en given uppsättning GitHub-fakta.
- Samla regler om nästa steg i testbar kod enligt ADR-014. Behåll Bash för körordning, sessionsstarter och utgångskoder.
- Låt befintliga flöden för förfining, implementering, granskning, fixrundor, merge, cleanup och avbrott använda samma beslutsregler och beviskrav.
- Lägg till regressionstester för de berörda tillståndsövergångarna och felvägarna.
- En spärr i förfiningen för skal-skriptens storleksgränser. När en story, task eller bug listar en av dispatcherns räknade skalfiler under `## Files affected` måste dess Scope eller Definition of Done säga att de räknade skalfilerna inte växer, eller namnge de rader den tar bort. Annars fallerar `scripts/refine-check` ärendet. De räknade skalfilerna är samma filer som `tests/test_dispatcher_shell_size.py` räknar. Spärren gäller alla tre gränserna där: taket för `dispatcher-invoke.sh`, det sammanlagda taket och gränsen för varje annan räknad skalfil.
- PO-svar på ett beslutsstopp från /implement på en story med öppen PR. /implement fortsätter på samma gren och PR, skriver in svaret under storyns `## Decisions` och ändrar bara det kriterium som stoppet gäller, så som det valda alternativet säger. Avlämningen räknar inte en session som slutar i sitt eget beslutsstopp som misslyckad.
- Dispatcherns egna skript och kommandofiler kommer från körningens startcommit under hela körningen. Det gäller även när en session har bytt gren, när samma körning startar nästa story och i arbetsflödets senare steg. Startcommit är den version av koden som körningen började med, normalt `main`.

Out:

- Att införa Codex som exekverare; det hör till Epic #518.
- Nya regler för vilka stories som väljs, när en PR får mergas eller vilka beslut som kräver PO.
- Att byta runner, autentiseringsmodell eller skriva om hela dispatchern i ett steg.
- Nya dashboards eller användargränssnitt.
- Att höja skal-skriptens storleksgränser eller göra undantag från dem.
- Att förfiningen räknar hur många rader en story lägger till eller jämför dem med utrymmet under taket. CI-testet förblir den exakta kontrollen.
- Gränsen 1 000 rader per fil i hela HPW; den ägs av Epic #733.
- Beslutsstopp från /refine, eller från /implement innan storyn har en öppen PR. Där skriver /refine in svaret som idag.
- Ett svar som ändrar scope. Det går via en spec-PR (ADR-009 punkt 5).
- Att /implement ändrar ett annat kriterium eller lägger till ett nytt.
- Waiver-vägen för review-fynd. Den är oförändrad.
- Att byta tillbaka grenen efter en session.
- Vilken kod sessionen själv arbetar med. Den bygger storyn på storyns gren som idag.
- Nya regler för val av story, granskning eller merge i och med startcommiten.

## Acceptance Criteria

- **E1:** För samma GitHub-fakta väljer dispatchern samma nästa steg, blockerare och mergegrind före och efter förenklingen, även vid fel och avbrott.
  - **Verified by:** En scenario- och regressionstestmatris jämför beslut och synliga GitHub-effekter för förfining, implementering, granskning, fixrundor, merge, cleanup, ransongränser och felvägar mot nuvarande beteende.
- **E2:** Varje regel som avgör ett nästa steg har en enda testad källa, så att pollning och återupptagning inte kan ge olika svar på samma fakta.
  - **Verified by:** Kodinventeringen namnger varje regel och dess enda implementation; tester med samma faktaunderlag via varje ingång ger samma beslut och fallerar om en dubblerad beslutsväg införs.
- **E3:** `scripts/dispatcher-invoke.sh` minskar med minst 30 procent från 4 137 rader utan att komplexiteten bara flyttas till en annan stor shellfil.
  - **Verified by:** Radantalet är högst 2 895; det sammanlagda radantalet i `scripts/dispatcher-*.sh` minskar, flyttade regler ligger i testade moduler och relevanta fokus- och CI-tester är gröna.
- **E4:** En story som listar en av dispatcherns räknade skalfiler, men inte säger att skalfilerna håller sig inom sina storleksgränser, stoppas i förfiningen innan den implementeras.
  - **Verified by:** `scripts/refine-check`-tester för fyra fall: en räknad skalfil listad utan en sådan rad fallerar; med en rad om att skalfilerna inte växer godkänns; med namngivna borttagna rader godkänns; ingen räknad skalfil listad påverkas inte. Dessutom `refine-check`-utfallet för den första story som förfinas efter ändringen och listar en räknad skalfil.
- **E5:** När PO svarar på ett beslutsstopp som /implement satte på en story med öppen PR, fortsätter arbetet på samma PR utan en /refine-session och utan ett andra `/unblock`.
  - **Verified by:** Tester för fyra fall: ett besvarat beslutsstopp från /implement på en story med öppen PR startar /implement på samma PR, och storyn räknas inte som inte förfinad; en session som slutar i sitt eget beslutsstopp med en utkast-PR ger inget externt stopp och räknas inte som misslyckad; ett beslutsstopp från /refine går till /refine som idag; ett svar som ändrar scope ändrar inget kriterium. Dessutom körloggen och kommentarerna för den första story där PO svarar på ett beslutsstopp från /implement efter ändringen: ett enda `/unblock`, ingen /refine-session och svaret under storyns `## Decisions`.
- **E6:** När en session har bytt till en gren med ändrade dispatcherskript använder resten av körningen ändå koden från startcommiten. Körningen blir inte röd på grund av grenbytet.
  - **Verified by:** Tester där en session lämnar en gren med ändrade skript. De täcker invoke-steget, nästa story och de senare stegen. Dessutom loggen från den första riktiga körningen efter ändringen där en story ändrar ett dispatcherskript.

## Decisions

### Beteendeneutral förenkling — 2026-11-10

**Chosen:** Epicet samlar dubbla beslutsvägar och gör dem testbara utan att ändra vilket arbete HPW utför, när det utförs eller vilka grindar som måste passera. Befintliga fel- och stoppvägar ingår i jämförelsen.

**Rejected:** Att samtidigt ändra schemaläggning, granskningskrav eller mergepolicy — det skulle göra det svårt att visa att förenklingen bevarar säkerheten.

### Bygg vidare på ADR-014 — 2026-11-10

**Chosen:** Nya eller omskrivna beslutsregler ligger i testbar Python-kod enligt ADR-014; Bash behåller körordning, sessionsstart och utgångskoder. Förenklingen görs stegvis ovanpå de delade byggblock som redan är beslutade.

**Rejected:** En total omskrivning av dispatchern i ett steg — den skulle ge ett stort ändringsspann och göra beteendeparitet svår att kontrollera.

### Mätbar minskning och eget Epic — 2026-11-10

**Chosen:** `scripts/dispatcher-invoke.sh` ska bli minst 30 procent kortare än baslinjen 4 137 rader, och komplexiteten får inte bara flyttas till en annan stor shellfil. Epic #519 har inget hårt beroende till Codex-Epic #518 och inför inte Codex-funktioner.

**Rejected:** Ett rent radmål utan krav på testade beslutsregler eller total minskning av shellkod — det skulle gå att uppfylla genom att bara flytta kod. Att slå ihop #518 och #519 — det skulle blanda ny funktion med beteendeneutral förenkling.

### Spärr i förfiningen för skal-skriptens storleksgränser — 2026-12-09

**Chosen:** Förfiningen får en spärr. När en story, task eller bug listar en räknad skalfil under `## Files affected` måste Scope eller Definition of Done säga att de räknade skalfilerna inte växer, eller namnge de rader den tar bort; `scripts/refine-check` fallerar ärendet annars. Spärren gäller alla tre gränserna i `tests/test_dispatcher_shell_size.py`. Spärren hör till spec #519, som PO beslutade med `Decision a` på #840 den 2026-12-09 och bekräftade i denna session.

**Rejected:** Att låta CI-testet vara enda kontrollen (alternativ b på #840) — en överskriden gräns syns först när sessionen redan har använt sina turer, som med #812 och PR #837. Att förfiningen räknar storyns nettoförändring mot utrymmet under taket — storyn måste då gissa radantal i förväg. Att förbjuda alla nya skalrader — det kan tvinga fram extra stories bara för att flytta kod. Att bara gälla de två taken — gränsen per annan räknad skalfil skulle då upptäckas först i CI.

### Epic #519 bär PO-svar under /implement — 2026-12-09

**Chosen:** Ändringen från #823 ligger i detta Epic, som PO beslutade med `Decision a` på #823 den 2026-12-08 och bekräftade i denna session. Den ändrar beteende, som E4. Beslutet "Beteendeneutral förenkling" (2026-11-10) gäller fortfarande E1–E3; det upphävs inte.

**Rejected:** Att lägga ändringen under Epic #160, som äger fortsättningen av en utkast-PR (E10) — PO valde #519 på #823. Att bara laga avlämningen (alternativ b på #823) eller stänga #823 utan ändring (alternativ c).

### /implement fortsätter efter PO:s svar — 2026-12-09

**Chosen:** När PO svarar med `/unblock` på ett beslutsstopp som en /implement-session satte på en story med öppen PR, fortsätter dispatchern /implement på samma gren och PR. Den sessionen skriver in svaret under storyns `## Decisions`. Ingen /refine-session behövs för det svaret, och storyn räknas inte som inte förfinad för det.

**Rejected:** Dagens väg, där /refine först skriver in svaret och /implement fortsätter efteråt — varje besvarat beslutsstopp kostar då en hel /refine-session, som efter #775.

### /implement får ändra det berörda kriteriet enligt svaret — 2026-12-09

**Chosen:** Den fortsatta /implement-sessionen får ändra ett acceptanskriterium, men bara det kriterium som beslutsstoppet gäller och bara så som det valda alternativet säger (till exempel 120 → 88 rader i #775). Ett svar som ändrar scope går fortfarande via en spec-PR (ADR-009 punkt 5).

**Rejected:** Att bara /refine får ändra kriteriet — då flaggar Codex-granskningen kriteriet som ouppfyllt tills en /refine-session har körts.

### En session som slutar i sitt eget beslutsstopp är inte misslyckad — 2026-12-09

**Chosen:** När en /implement-session slutar i ett beslutsstopp som den själv satte och lämnar en utkast-PR, räknar avlämningen den inte som misslyckad. Dispatchern postar inget externt stopp, och PO behöver inte svara med ett andra `/unblock`. Det följer det som `docs/DISPATCHER-CONFIG.md` → What does not count redan säger.

**Rejected:** Dagens avlämning, som postar ett eget stopp för en utkast-PR — PO måste då svara två gånger på samma stopp, som med #775 och PR #820.

### Beslutsstopp utan öppen PR ligger utanför — 2026-12-09

**Chosen:** Ändringen gäller bara ett beslutsstopp som /implement satte på en story med öppen PR. Ett stopp som /implement satte innan storyn hade en öppen PR, och ett stopp från /refine, skrivs in av /refine som idag.

**Rejected:** Att också ta med stopp utan PR — då finns ingen gren att fortsätta på, och det var inte det fallet som kostade i #775.

### Godkänd kod under hela körningen — 2026-12-25

**Chosen:** Hela körningen använder koden från startcommiten, både skript och kommandofiler. Det ersätter regeln i `docs/DISPATCHER-CONFIG.md` om att nästa story kör den kod som just mergades. En mergad ändring av dispatchern gäller från nästa körning. Ändringen hör till Epic #519, som PO beslutade med `Decision A` på #1032 den 2026-12-25.

**Rejected:** Att bara skydda de senare stegen — nästa story kan då fortfarande styras av ogodkänd kod. Att bara laga kraschen i #1032 — de senare stegen kör då fortfarande grenens kod.


## Checked Against

- ADR-014 och Epic #418, Feature #368 — de verifierade GitHub-skrivningarna, ägarbundna markörerna och det validerade sparade tillståndet är redan levererade. Detta Epic använder dem och följer ADR:ns uppdelning: Python för nya eller omskrivna beslutsregler, Bash för körordning och sessionsstart.
- ADR-002 och ADR-012 — GitHub Actions som Claude-runner och dess autentisering ändras inte av detta Epic.
- ADR-007 och `docs/MERGE-POLICY.md` — oberoende granskning på aktuell head, gröna tester, olösta trådar och färsk mergekontroll förblir grindar.
- ADR-010 — boardstatus är en härledd vy; förenklingen behåller GitHub-fakta som källa för beslut.
- Epic #160 och #306 — deras öppna dispatcher- och förfiningsarbete kan beröra samma filer. Samordna ordningen och återbasera vid behov, men gör dem inte till hårda beroenden och ändra inte deras beslut.
- Epic #518 — Codex som ny exekverare ägs där. Detta Epic förenklar dagens beteende oberoende av om #518 är levererat.
- `docs/DISPATCHER-CONFIG.md` och `docs/ADAPTERS.md` — uppdateras för den nya kodfördelningen, utan att ändra de dokumenterade workflowkontrakten.
- ADR-009 — förfiningen delar upp arbete just in time. Spärren är en kontroll till i `scripts/refine-check` och ändrar inte uppdelningen. Ingen konflikt.
- ADR-014 — spärren är en deterministisk regel i testbar Python-kod (`scripts/refine-check`), inte i dispatcherns skal. Ingen konflikt.
- `docs/REFINEMENT-PIPELINE.md` → Size gate and executor by size — `files_affected`, `size_split` och `haiku_limit` räknar antal filer. Spärren läggs bredvid dem och ändrar inte deras regler. Ingen konflikt.
- `tests/test_dispatcher_shell_size.py` — gränserna får bara sänkas. Spärren läser samma filmängd och inför inga nya gränser. Ingen konflikt.
- Epic #733 → E5, Feature #564 och #731 — de gäller gränsen 1 000 rader per fil i hela HPW. Skal-skriptens gränser är andra och lägre gränser för en mindre filmängd. Båda kontrollerna kan gälla samma story. Ingen konflikt.
- #840 → Decisions — PO:s `Decision a` den 2026-12-09 väljer en spärr i förfiningen via en ändring av spec #519. Denna ändring genomför det beslutet.
- ADR-009 punkt 5 — ett svar som ändrar scope går via en spec-PR. Ett svar som förtydligar skrivs under ärendets `## Decisions`. För ett stopp från /implement på en story med öppen PR gör nu /implement det i stället för /refine. Ingen konflikt.
- ADR-009 punkt 2 — förfiningen skriver acceptanskriterier. Punkten säger vad förfiningen får göra, inte att bara den får det. /implement ändrar bara det kriterium som PO:s svar gäller, och bara så som svaret säger. Ingen konflikt.
- Beslutet "Beteendeneutral förenkling" (2026-11-10) — det gäller E1–E3. E5 ändrar beteende, som E4; se beslutet "Epic #519 bär PO-svar under /implement". Ingen konflikt.
- `docs/DISPATCHER-CONFIG.md` → What does not count och Hand-off after /implement — en session som slutar i sitt eget beslutsstopp räknas redan inte som misslyckad. Avlämningen följer nu den regeln även när sessionen lämnar en utkast-PR.
- `docs/DISPATCHER-CONFIG.md` → Continuing a draft PR och Epic #160 → E10 (#841) — E5 lägger till ett skäl att fortsätta en utkast-PR. E10:s regler ändras inte. Ingen konflikt; samordna.
- `docs/commands/dispatcher-facts.md` och `facts.py` → `summary-before-unblock` — regeln gäller inte längre ett besvarat beslutsstopp från /implement på en story med öppen PR. För andra stopp gäller den som idag.
- `.claude/commands/refine.md` → Resume after `/unblock` — oförändrad för stopp från /refine och för stopp utan öppen PR.
- ADR-007 och `docs/MERGE-POLICY.md` — granskning och mergegrindar är oförändrade. Codex-granskningen ser det ändrade kriteriet.
- ADR-014 — de nya reglerna för när /implement fortsätter och vad som räknas som förfinat ligger i testbar Python-kod.
- #823 → Decisions — PO:s `Decision a` den 2026-12-08 väljer en ändring av spec #519. Denna ändring genomför det beslutet.
- `docs/DISPATCHER-CONFIG.md` → The dispatcher script is read completely before any session starts — säger att nästa story kör den kod som just mergades. Konflikt; ersatt av beslutet "Godkänd kod under hela körningen" (2026-12-25). Dokumentet uppdateras i implementeringen.
- `docs/DISPATCHER-CONFIG.md` → stycket om att `hpw` körs från startcommiten (#497) — säger att andra skript inte är låsta. E6 utökar samma regel till dem. Dokumentet uppdateras i implementeringen.
- #497 → Decisions — valde en kopia av startcommiten i stället för att byta tillbaka grenen. E6 behåller det valet. Ingen konflikt.
- ADR-003 — tidsgränsen gäller hela jobbet, även när dispatchern startar om för nästa story. E6 ändrar inte det. Ingen konflikt.
- ADR-014 — Bash behåller körordning och sessionsstart. Ingen konflikt.
- E3, E4 och `tests/test_dispatcher_shell_size.py` — skalfilerna får inte växa över sina gränser. E6 ger inget undantag. Ingen konflikt.
- Beslutet "Beteendeneutral förenkling" (2026-11-10) — det gäller E1–E3. E6 ändrar beteende, som E4 och E5. Ingen konflikt.
- #1032 → Decisions — PO:s `Decision A` den 2026-12-25 väljer Epic #519. Denna ändring genomför det beslutet.

## Delegated to the Tech Lead

- Inventera dubbla beslutsvägar och välj ordning, modulgränser och små refaktoreringssteg som bevarar beteendet.
- Välj regressionsmatris, testfixturer och mätmetod för radantal och samlat shellomfång.
- Samordna filändringar med Epic #160 och #306 samt de redan levererade byggblocken i ADR-014.
- Hur `scripts/refine-check` får fram de räknade skalfilerna, så att spärren och CI-testet har en enda källa för filmängden.
- Exakt vilka formuleringar spärren godkänner, och hur `/refine-story`, `/refine-task` och `/refine-bug` skriver dem.
- Var #840 och eventuella fler stories för spärren hör hemma: under Feature #526, en ny Feature under detta Epic, eller kvar i catch-all.
- Vilka dokument som beskriver spärren, till exempel `docs/REFINEMENT-PIPELINE.md`.
- Hur dispatchern ser att ett beslutsstopp kom från /implement, och i vilken modul regeln ligger.
- Hur /implement skriver in PO:s svar och det ändrade kriteriet, och vilka dokument och kommandofiler som beskriver det.
- Om E5 får en ny Feature eller hör till en befintlig, och var #823 hör hemma.
- Hur skripten och kommandofilerna hämtas från startcommiten, och hur testerna för E6 byggs.
- Om E6 får en ny Feature, och hur #1032 flyttas dit.
- För inte in nya workflowregler, Codex-funktioner, ändrad autentisering, ändrad granskningspolicy eller försvagade mergegrindar utan ett nytt PO-beslut.

## Dependencies

- Inga hårda beroenden. ADR-014:s byggblock #432, #433 och #434 är levererade.
- Samordning med de öppna Epicen #160 och #306 eftersom de kan ändra samma dispatcherfiler.
- Inget hårt beroende till Epic #518.
- Samordning med #731 och Epic #733, eftersom de också ändrar storlekskontrollerna i `scripts/refine-check`. Inget hårt beroende.
- Samordning med Epic #160 → E10, som äger fortsättningen av en utkast-PR. Inget hårt beroende. #777 är redan stängd.
- Samordning med #1032, som E6 löser, och med E5 (#878), som ändrar samma dispatcherfiler. Inget hårt beroende.

## Pre-mortem

Gäller ändringen för E6 (2026-12-25). Anta att den misslyckades.

- **Risk:** Något skript glöms bort och körs fortfarande från storyns gren.
  **Mitigation:** Testerna för E6 täcker invoke-steget, nästa story och de senare stegen.
- **Risk:** AI-sessionen får fel kod och bygger inte på storyns gren.
  **Mitigation:** Scope säger att sessionen arbetar på storyns gren som idag. Ett test kontrollerar det.
- **Risk:** En lagning av dispatchern börjar gälla senare, först i nästa körning.
  **Mitigation:** Accepterad. Dispatchern startas normalt var femte minut, men en pågående körning måste bli klar först.
- **Risk:** Skalfilerna blir för stora när koden läggs till.
  **Mitigation:** Storleksgränserna gäller utan undantag. Förfiningen (E4) och CI stoppar en story som bryter mot dem.

Lessons read: none matched

## Open Questions

None.
