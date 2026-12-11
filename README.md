# HR-munkatárs: ágens-alapú RAG chatbot ESCO-adatokon

> **Állapot:** fejlesztés alatt (F0, alapok kész). A végleges leírás, az architektúra, az
> értékelés eredményei és a telepítési útmutató a fejlesztés végén kerülnek ide.

Prototípus kis- és középvállalkozásoknak, ahol nincs külön HR-szakember. A chatbot:

- egy szabad szöveges munkaköri leírásból megtalálja a megfelelő **ESCO-foglalkozást** és a
  hozzá tartozó kötelező és opcionális készségeket;
- egy (szintetikus) **önéletrajzot** összevet a munkakörrel, és indoklással megmutatja a
  hiányzó készségeket;
- **interjút készít elő**: kérdéseket javasol a hiányzó készségekre, időpontot keres, és
  meghívó-piszkozatot ír, amely csak emberi jóváhagyás után „megy ki”.

Technikai keret: Python, LangGraph (ágens-munkafolyamat és RAG-algráf), helyben futó nyílt
forráskódú LLM (Ollama, csak CPU), Streamlit felület, Docker Compose. Fizetős API-t nem használ.

A rendszer döntéstámogató: jelöltet nem utasít el, a végső döntést mindig ember hozza meg.
