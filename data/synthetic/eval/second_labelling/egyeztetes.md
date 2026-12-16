# A C és D gold vak második címkézése: egyeztetés

**Forrás.** A lapot (Google Doc, 2026-12-16; a kulcs az `items.json`, seed 20261216) a felhasználó töltötte
ki, a gold ismerete nélkül; a válaszai változtatás nélkül az `answers.json`-ban vannak. A 9 CV minden jelöltjéhez a
bizonyító sor számát, „–”-t vagy „?”-t írt, és a „?”-t a sorral együtt „igen, de nem biztos” értelemben használta
(Q182). A jelentés a kitöltéskori goldhoz mér (`gold_skills.yaml` a `f744aab` commitban, 62 bizonyító sor).
Újraszámolás (a `gold-kitolteskor.yaml` ideiglenes fájl):

```
git show f744aab:data/synthetic/eval/gold_skills.yaml > gold-kitolteskor.yaml
uv run python -m esco_hr_agent.evaluation.second_labelling data/synthetic/eval/second_labelling/answers.json data/synthetic/eval/second_labelling/items.json gold-kitolteskor.yaml
```

**A döntések.** A gold a két címkéző közös része. Marad, amit mindketten bizonyítottnak láttak, akármelyik sort
nevezték meg (Q183: az értékelés a sor számát nem pontozza, csak azt nézi, hogy létező sor-e; a D-nél a kivétel
hamis „nincs meg neki” döntés lenne). Kikerül, amit a második címkéző nem látott bizonyítottnak (Q137). Nem kerül
be, amit csak ő látott annak (Q184): a goldot a második olvasat szűkíti, nem bővíti, így a D2 szándékos
holtversenye is megmarad. A gold 62-ről 59 készségre változik: C1 10, C2 9, C3 8; a D lefedettsége és sorrendje
nem változik.

**Megjegyzés.** A „gépi szerszámokat használ” leírása a magyar ESCO-ban félrevezető („Motoros szivattyúkat
működtet”), a „–” valószínűleg ebből jön. A szabály szerint mégis kikerül: a döntést most már nem vakon hoznánk.

- Döntés: 138, kitöltve: 137.
- Bizonyít / nem bizonyít egyezés, a „?” igen (Q182): 127/137 (92,7%), Cohen-féle kappa 0,85.
- Ugyanez szigorúan, a „?” nem: 119/137 (86,9%), kappa 0,73.
- Mindkettő szerint nem bizonyított (zavaró készség): 68.

## Gold készség, ugyanazzal a sorral (marad): 56

- C1 `eval-c1` 3. „a receptúra szerint végzi a munkát”: gold 14. sor, a második címkéző: 14
- C1 `eval-c1` 5. „csokoládét temperál”: gold 9. sor, a második címkéző: 9
- C1 `eval-c1` 6. „csokoládét önt”: gold 10. sor, a második címkéző: 10
- C1 `eval-c1` 10. „gondoskodik az élelmiszerek esztétikus megjelenéséről”: gold 17. sor, a második címkéző: 17
- C1 `eval-c1` 11. „követi a higiéniai eljárásokat az élelmiszer-feldolgozás során”: gold 18. sor, a második címkéző: 18
- C1 `eval-c1` 13. „süt”: gold 11. sor, a második címkéző: 11
- C1 `eval-c1` 16. „édességeket készít”: gold 13. sor, a második címkéző: 13, 14
- C1 `eval-c1` 18. „élelmiszereken bevonatot képez”: gold 15. sor, a második címkéző: 15
- C1 `eval-c1` 19. „élelmiszereket dagaszt”: gold 16. sor, a második címkéző: 16?
- C1 `eval-c1` 20. „új receptúrákat hoz létre”: gold 12. sor, a második címkéző: 12?
- C2 `eval-c2` 1. „az állat megfelelő tartásával kapcsolatban tanácsot ad”: gold 18. sor, a második címkéző: 18
- C2 `eval-c2` 2. „az állatbetegségek jelei”: gold 15. sor, a második címkéző: 15
- C2 `eval-c2` 6. „elsősegélyt nyújt állatoknak”: gold 11. sor, a második címkéző: 11
- C2 `eval-c2` 8. „higiénikusan tartja az állatok szálláshelyét”: gold 13. sor, a második címkéző: 13
- C2 `eval-c2` 14. „állatkiképzést végez”: gold 12. sor, a második címkéző: 12?
- C2 `eval-c2` 15. „állatok szállításában segít”: gold 17. sor, a második címkéző: 17
- C2 `eval-c2` 16. „állatok számára mozgásgyakorlatokat vezet be”: gold 16. sor, a második címkéző: 16
- C2 `eval-c2` 18. „állatokat táplál”: gold 9. sor, a második címkéző: 9
- C2 `eval-c2` 19. „állatokat ápol”: gold 10. sor, a második címkéző: 10
- C3 `eval-c3` 2. „egyéni védőfelszerelést használ”: gold 11. sor, a második címkéző: 11
- C3 `eval-c3` 9. „kiszámítja a javítás költségeit”: gold 14. sor, a második címkéző: 14?
- C3 `eval-c3` 11. „mérőműszereket használ”: gold 10. sor, a második címkéző: 10
- C3 `eval-c3` 12. „nyilvántartást vezet a karbantartási műveletekről”: gold 12. sor, a második címkéző: 12
- C3 `eval-c3` 14. „tisztán tartja a munkaterületet”: gold 13. sor, a második címkéző: 13?
- C3 `eval-c3` 15. „tűzvédelmi szabályok”: gold 18. sor, a második címkéző: 18
- C3 `eval-c3` 17. „villamos kapcsolási tervek”: gold 17. sor, a második címkéző: 17
- C3 `eval-c3` 20. „értelmezi a műszaki adatlapot”: gold 15. sor, a második címkéző: 15
- D1 `eval-d1-b` 2. „gyermekekkel játszik”: gold 11. sor, a második címkéző: 11
- D1 `eval-d1-b` 3. „gyermekeknek segít a tanulásban”: gold 12. sor, a második címkéző: 12
- D1 `eval-d1-b` 5. „kapcsolatot tart a gyermekek szüleivel”: gold 13. sor, a második címkéző: 13?
- D1 `eval-d1-b` 6. „kommunikál a fiatalokkal”: gold 10. sor, a második címkéző: 10
- D1 `eval-d1-c` 1. „gyermekeket felügyel”: gold 9. sor, a második címkéző: 6, 9
- D1 `eval-d1-c` 7. „készételeket készít”: gold 10. sor, a második címkéző: 10
- D1 `eval-d1-a` 2. „gyermekekkel játszik”: gold 9. sor, a második címkéző: 9
- D1 `eval-d1-a` 3. „gyermekeknek segít a tanulásban”: gold 13. sor, a második címkéző: 13
- D1 `eval-d1-a` 5. „kapcsolatot tart a gyermekek szüleivel”: gold 11. sor, a második címkéző: 11
- D1 `eval-d1-a` 7. „készételeket készít”: gold 15. sor, a második címkéző: 12, 15
- D1 `eval-d1-a` 8. „munkahelyi higiénia”: gold 16. sor, a második címkéző: 16
- D1 `eval-d1-a` 9. „odafigyel a gyermekek alapvető fizikai szükségleteire”: gold 14. sor, a második címkéző: 14
- D1 `eval-d1-a` 10. „szendvicseket készít”: gold 12. sor, a második címkéző: 12?
- D2 `eval-d2-c` 3. „fényképeket választ ki”: gold 10. sor, a második címkéző: 10
- D2 `eval-d2-c` 9. „kamerát működtet”: gold 9. sor, a második címkéző: 9
- D2 `eval-d2-c` 10. „karbantartja a fényképészeti felszerelést”: gold 11. sor, a második címkéző: 11
- D2 `eval-d2-a` 1. „digitális képeket készít”: gold 10. sor, a második címkéző: 10
- D2 `eval-d2-a` 2. „engedélyezi a fénykép felhasználását”: gold 15. sor, a második címkéző: 15?
- D2 `eval-d2-a` 3. „fényképeket választ ki”: gold 11. sor, a második címkéző: 11
- D2 `eval-d2-a` 4. „fényképészeti felszerelést tesztel”: gold 13. sor, a második címkéző: 13?
- D2 `eval-d2-a` 9. „kamerát működtet”: gold 9. sor, a második címkéző: 9
- D2 `eval-d2-a` 10. „karbantartja a fényképészeti felszerelést”: gold 14. sor, a második címkéző: 14
- D2 `eval-d2-a` 14. „mesterséges világítást alakít ki”: gold 12. sor, a második címkéző: 12
- D2 `eval-d2-b` 5. „fényképészeti felszerelést választ”: gold 13. sor, a második címkéző: 13
- D2 `eval-d2-b` 6. „fényképészeti felszerelést állít fel”: gold 10. sor, a második címkéző: 10
- D2 `eval-d2-b` 8. „kamerákat állít fel”: gold 9. sor, a második címkéző: 9
- D2 `eval-d2-b` 11. „kialakítja a saját munkakörnyezetét”: gold 15. sor, a második címkéző: 15?
- D2 `eval-d2-b` 13. „mesterséges világítási rendszert tervez”: gold 14. sor, a második címkéző: 14
- D2 `eval-d2-b` 16. „vizuális elemeket dolgoz ki”: gold 11. sor, a második címkéző: 11

## Gold készség, más bizonyító sorral (Q183: marad, a gold sorával): 3

- D1 `eval-d1-b` 4. „gyermekfelügyelet”: gold 9. sor, a második címkéző: 8
- D1 `eval-d1-a` 1. „gyermekeket felügyel”: gold 10. sor, a második címkéző: 6
- D2 `eval-d2-b` 12. „meghatározza a képösszeállítást”: gold 12. sor, a második címkéző: 15?

## Gold készség, a második címkéző szerint nem bizonyított (Q137: kikerül): 3

- C2 `eval-c2` 20. „értékeli az állatok viselkedését”: gold 14. sor, a második címkéző: –
- C3 `eval-c3` 6. „gépi szerszámokat használ”: gold 9. sor, a második címkéző: –
- C3 `eval-c3` 8. „házi fűtőrendszerek”: gold 16. sor, a második címkéző: –

## Nem gold készség, a második címkéző szerint bizonyított (Q184: nem kerül be): 7

- C2 `eval-c2` 4. „az állatok viselkedése”: nem gold, a második címkéző: 14?
- C3 `eval-c3` 3. „elektromosság”: nem gold, a második címkéző: 17?
- D1 `eval-d1-b` 1. „gyermekeket felügyel”: nem gold, a második címkéző: 6, 8, 11, 12
- D1 `eval-d1-c` 4. „gyermekfelügyelet”: nem gold, a második címkéző: 9
- D1 `eval-d1-a` 4. „gyermekfelügyelet”: nem gold, a második címkéző: 6
- D2 `eval-d2-a` 6. „fényképészeti felszerelést állít fel”: nem gold, a második címkéző: 18?
- D2 `eval-d2-a` 12. „meghatározza a képösszeállítást”: nem gold, a második címkéző: 16

## Kitöltetlen (nem gold, a goldot nem érinti): 1

- D1 `eval-d1-b` 8. „munkahelyi higiénia”: nem gold, a második címkéző: üres
