# Visszakeresési készlet: az R1 félretett fele

Ez a mappa az R1 benchmark-halmazainak **félretett (`heldout`) felét** tartalmazza, és csak azt. A visszakeresési
réteget ezen mérjük LLM nélkül (`uv run poe eval-retrieval`, T-42, DESIGN 15.2): **180 foglalkozás- és 100
készség-lekérdezés**.

| Halmaz | Fajta | Db | Forrás |
|---|---|---:|---|
| `q_occ` | foglalkozás | 150 | `spikes/embedding-retrieval/benchmarks/q_occ.json` |
| `q_occ_ad` | foglalkozás | 30 | `spikes/reranker/benchmarks/q_occ_ad.json` |
| `q_skill_alt` | készség | 50 | `spikes/embedding-retrieval/benchmarks/q_skill_alt.json` |
| `q_skill_cv` | készség | 25 | `spikes/embedding-retrieval/benchmarks/q_skill_cv.json` |
| `q_skill_cv2` | készség | 25 | `spikes/reranker/benchmarks/q_skill_cv2.json` |

## Szabályok

- **Csak a félretett fél.** A `split.json` a spike `benchmarks/split.json` szabályát (`random.Random(seed + halmazindex)`
  keveri az azonosítókat, az első `floor(n/2)` fejlesztői, a többi félretett) és a félretett azonosítókat tartalmazza;
  a fejlesztői azonosítókat nem. A fejlesztői fél lekérdezései nincsenek a mappában: azokon illesztettük a fúziós
  súlyokat és a `tau_low`-t (R1), ezért jelentésben nem szerepelhetnek. A betöltő (`load_heldout`) minden másolatot
  elutasít, amelynek tételei nem pontosan a `split.json` félretett azonosítói.
- **A másolat tartalmában változatlan.** A fejléc rögzíti a forrás útvonalát (`source_path`) és a `split.json` szerinti
  `source_sha256`-ot. A másolat hash-e nem egyezhet a forrásfájléval (csak a fele), ezért a
  `tests/evaluation/test_retrieval_data.py` (ha a `spikes/` megvan) a **forrásfájl** hash-ét veti össze a rögzítettel,
  és tételenként azt, hogy a másolat a forrás félretett tételeivel azonos.
- **Sorvégek.** A spike E1 három fájljának rögzített hash-e a CRLF sorvégű (Windows-on írt) változaté; a repóban LF
  sorvéggel van. A teszt mindkét alakot elfogadja; a tartalom ugyanaz.
- **Nem az F4 eval készlet.** A másolatok nem viszik tovább a `never_in_f4_eval` jelzőt (az a fejlesztési forrásfájlé),
  de a 16 kérdés és CV-i továbbra sem tartalmazhat belőlük szöveget: a `tests/evaluation/test_leakage.py` a
  `spikes/**/benchmarks/` fájlokat őrzi, és ez a mappa nem forrása az `eval_texts`-nek. A másolatok nem kerülnek
  promptba, few-shot példába vagy tesztfixture-be.
- **Írásvédett.** A fájlokat nem szerkesztjük kézzel; új készlet új kártya és új másolat.

## Ismert korlát: a termék indexe nem az R1 bench-indexe

Az R1 a magyar alternatív címkék **nélküli** indexen mért, mert a szinonima-lekérdezések (`q_occ`, `q_skill_alt`)
éppen ezek a címkék. A termék indexe tartalmazza őket, ezért ott ezek a lekérdezések szó szerint egyeznek az index egy
címkéjével: a mérés „szivárgó” jelölést ad nekik és nem számolja be őket (T-42 AC-8). A jelentés halmazonként kiírja
az összes, a szivárgó és a számított darabszámot.
