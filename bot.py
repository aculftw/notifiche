"""Bot NewOldCamera -> Telegram.

- Notifica subito i prodotti nuovi che corrispondono a filtri.txt
- Manda un riepilogo di tutte le novità una volta al giorno (ora in ORA_RIEPILOGO)

Gira su GitHub Actions e controlla il sito ogni 5 minuti circa. Usa solo la libreria standard di Python.
"""
import hashlib
import hmac
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ORA_RIEPILOGO = 19  # ora italiana del riepilogo giornaliero
ERRORI_PRIMA_DI_AVVISARE = 12  # controlli falliti di fila (circa un'ora) prima di scriverti
FUSO = ZoneInfo("Europe/Rome")

API = "https://noc-gateway-api.icyriver-4199ba13.northeurope.azurecontainerapps.io/api/v1/products/published/"
API_FOTO = ("https://apinoccore.azurewebsites.net/api/BlobService/GetBlobsImageOrder"
            "?containerName=products&productCode={}&targetOrder=0")
SCHEDA = "https://www.newoldcamera.com/Scheda.aspx?Codice={}"

CARTELLA = Path(__file__).parent
FILE_STATO = CARTELLA / "stato.json"
FILE_FILTRI = CARTELLA / "filtri.txt"

TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
AVVIO_MANUALE = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
SOLO_RIEPILOGO = bool(os.environ.get("SOLO_RIEPILOGO"))  # fuori orario: niente avvisi, solo riepilogo
PROVA_LOCALE = os.environ.get("PROVA_LOCALE")  # cartella con daily.json/weekly.json, solo per test


# ---------- dati dal sito ----------

def scarica(periodo):
    if PROVA_LOCALE:
        return json.loads((Path(PROVA_LOCALE) / f"{periodo}.json").read_text())
    ultimo_errore = None
    for tentativo in range(3):
        try:
            req = urllib.request.Request(
                API + periodo,
                headers={"User-Agent": "Mozilla/5.0 (bot novita personale)",
                         "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                dati = json.load(r)
            return dati if isinstance(dati, list) else (dati.get("Result") or [])
        except Exception as e:  # noqa: BLE001
            ultimo_errore = e
            time.sleep(5 * (tentativo + 1))
    raise RuntimeError(f"Impossibile leggere le novità ({periodo}): {ultimo_errore}")


def foto(p):
    """Indirizzo della foto principale del prodotto (o None se non c'è)."""
    if PROVA_LOCALE:
        return None
    try:
        req = urllib.request.Request(
            API_FOTO.format(urllib.parse.quote(str(p.get("codice", "")))),
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return ((json.load(r) or {}).get("blob") or {}).get("uri")
    except Exception as err:  # noqa: BLE001
        print(f"Foto non trovata: {type(err).__name__}", file=sys.stderr)  # senza codice: i registri sono pubblici
        return None


# ---------- filtri ----------

def normalizza(testo):
    return re.sub(r"[^a-z0-9]", "", (testo or "").lower())


def testo_filtri():
    """I filtri stanno nella variabile nascosta FILTRI (impostazioni di GitHub).
    Se manca, usa il file filtri.txt (comodo per le prove)."""
    nascosti = os.environ.get("FILTRI", "").strip()
    if nascosti:
        return nascosti
    return FILE_FILTRI.read_text(encoding="utf-8") if FILE_FILTRI.exists() else ""


def carica_filtri():
    """Ogni riga:  Nome da mostrare: parole -esclusioni marca=xxx tipo=ottica|corpo"""
    filtri = []
    for riga in testo_filtri().splitlines():
        riga = riga.split("#", 1)[0].strip()
        if not riga:
            continue
        etichetta, _, cerca = riga.rpartition(":")
        etichetta = etichetta.strip() or cerca.strip()
        f = {"nome": etichetta, "si": [], "no": [], "marca": None, "tipo": None}
        for p in cerca.split():
            if p.lower().startswith("marca="):
                f["marca"] = normalizza(p[6:])
            elif p.lower().startswith("tipo="):
                f["tipo"] = p[5:].lower()
            elif p.startswith("-"):
                f["no"].append(normalizza(p[1:]))
            else:
                f["si"].append(normalizza(p))
        f["si"] = [p for p in f["si"] if p]
        f["no"] = [p for p in f["no"] if p]
        if f["si"] or f["marca"] or f["tipo"]:
            filtri.append(f)
    return filtri


ACCESSORI = ("mirino", "paraluce", "hood", "adattatore", "adapter", "impugnatura", "grip",
             "protector", "lentina", "magnifier", "tappo", "cap", "cinghia", "strap", "borsa",
             "custodia", "flash", "esposimetro", "leicameter", "visoflex", "motor", "winder",
             "ricambi", "parti", "anello", "filtro", "batteria", "caricabatteria", "evf")


def e_ottica(p):
    """Le ottiche iniziano con la focale: 35/1.4 ..., 28-90/2.8-4.5 ..."""
    return bool(re.match(r"^\s*\d+(?:[-.,]\d+)*\s*/\s*\d", str(p.get("modello") or "")))


def e_corpo(p):
    modello = str(p.get("modello") or "").strip()
    if e_ottica(p) or re.match(r"^\d{4,}", modello):  # 12002 MIRINO... = accessorio
        return False
    parole = re.findall(r"[a-zà-ü]+", modello.lower())
    return not any(a in parole for a in ACCESSORI)


def filtro_trovato(prodotto, filtri):
    testo = normalizza(f"{prodotto.get('marca')} {prodotto.get('modello')}")
    marca = normalizza(prodotto.get("marca"))
    for f in filtri:
        if f["marca"] and marca != f["marca"]:
            continue
        if f["tipo"] == "ottica" and not e_ottica(prodotto):
            continue
        if f["tipo"] == "corpo" and not e_corpo(prodotto):
            continue
        if all(p in testo for p in f["si"]) and not any(p in testo for p in f["no"]):
            return f["nome"]
    return None


# ---------- formattazione ----------

def e(testo):
    return html.escape(str(testo or "").strip())


PAROLINE = {"e", "ed", "di", "da", "del", "della", "dei", "delle", "con", "per", "in",
            "il", "la", "le", "lo", "gli", "a", "al", "su", "senza", "and", "with", "for", "of"}
# parole di 3 lettere che NON sono sigle (le altre di 3 lettere restano maiuscole: USM, STM, EOS)
PAROLE_CORTE = {"BAG", "KIT", "FLY", "ASH", "RED", "SET", "BOX", "CAP", "NEW", "OLD", "BIG",
                "TOP", "ONE", "TWO", "PRO", "MAX", "AIR", "SUN", "DAY", "KEY", "THE", "LUX",
                "ZIP", "ART", "MAN", "GUN", "CON", "PER", "DEL", "SUI", "NOT", "TAN"}


def sistema_parola(parola, prima):
    if "-" in parola and not any(c.isdigit() for c in parola):
        return "-".join(sistema_parola(x, prima) for x in parola.split("-"))
    lettere = "".join(c for c in parola if c.isalpha())
    if not lettere:
        return parola                      # numeri e simboli: 50/1.5, +, /
    if any(c.isdigit() for c in parola):
        return re.sub(r"(\d)TI$", r"\1Ti", parola.upper())  # DW-3, F3, LP-E6P, 28Ti
    if parola.upper() == "TI":
        return "Ti"                        # Nikon 35 Ti
    if lettere.lower() in PAROLINE and not prima:
        return parola.lower()              # "acciaio in ottone" e non "In"
    if len(lettere) <= 3 and lettere.upper() not in PAROLE_CORTE:
        return parola.upper()              # sigle corte: EF, USM, IS, II, DJI
    return re.sub(r"[a-zà-ü]", lambda m: m.group().upper(), parola.lower(), count=1)


def sistema(testo):
    """NIKON  DW-3  POZZETTO F3 -> Nikon DW-3 Pozzetto F3"""
    parole = re.sub(r"\s+", " ", str(testo or "")).strip().split(" ")
    return " ".join(sistema_parola(w, i == 0) for i, w in enumerate(parole) if w)


def nome(p):
    return e(f"{sistema(p.get('marca'))} {sistema(p.get('modello'))}".strip())


def euro(valore):
    """1150 -> € 1.150   |   12.5 -> € 12,50"""
    if float(valore).is_integer():
        testo = f"{int(valore):,}".replace(",", ".")
    else:
        testo = f"{valore:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"€ {testo}"


def prezzo(p, grassetto=True):
    pieno = p.get("prezzoVendita") or 0
    promo = p.get("prezzoPromozione") or 0
    b, fb = ("<b>", "</b>") if grassetto else ("", "")
    if promo and promo < pieno:
        return f"{b}{euro(promo)}{fb} <s>{euro(pieno)}</s>"
    return f"{b}{euro(pieno)}{fb}"


def link(p):
    return SCHEDA.format(urllib.parse.quote(str(p.get("codice", ""))))


def messaggio_avviso(p, filtro):
    righe = [
        f"🔔 <b>{nome(p)}</b>",
        "",
        f"💶 {prezzo(p)}",
        f"⭐ Stato: {e(p.get('stato'))}",
    ]
    if p.get("prenotato"):
        righe.append("⚠️ Risulta già prenotato")
    righe += ["", f"🏷️ <i>{e(filtro)}</i>"]
    return "\n".join(righe)


def messaggi_riepilogo(prodotti, oggi):
    prodotti = sorted(prodotti, key=lambda p: nome(p).lower())
    titolo = f"📋 <b>Novità NewOldCamera · {oggi:%d/%m}</b>\n{len(prodotti)} prodotti nuovi\n"
    if not prodotti:
        return [titolo + "\nOggi nessun prodotto nuovo."]
    righe = [
        f'• <a href="{link(p)}">{nome(p)}</a> · {prezzo(p, grassetto=False)} · {e(p.get("stato"))}'
        + (" · <i>prenotato</i>" if p.get("prenotato") else "")
        for p in prodotti
    ]
    messaggi, attuale = [], titolo
    for r in righe:  # Telegram accetta al massimo 4096 caratteri per messaggio
        if len(attuale) + len(r) + 1 > 3800:
            messaggi.append(attuale)
            attuale = ""
        attuale += "\n" + r
    messaggi.append(attuale)
    return messaggi


# ---------- telegram ----------

def telegram(metodo, campi):
    if PROVA_LOCALE or not TOKEN:
        print(f"---- {metodo} ----\n" + "\n".join(f"{k}: {v}" for k, v in campi.items()) + "\n")
        return True
    dati = urllib.parse.urlencode({"chat_id": CHAT_ID, "parse_mode": "HTML", **campi}).encode()
    for tentativo in range(3):
        try:
            urllib.request.urlopen(
                f"https://api.telegram.org/bot{TOKEN}/{metodo}", data=dati, timeout=60)
            time.sleep(1.1)  # resta sotto i limiti di Telegram
            return True
        except urllib.error.HTTPError as err:
            dettaglio = err.read().decode(errors="ignore")
            print(f"Errore Telegram {err.code}: {dettaglio}", file=sys.stderr)
            if err.code == 429:
                time.sleep(30)
                continue
            return False
        except Exception as err:  # noqa: BLE001
            print(f"Errore Telegram: {err}", file=sys.stderr)
            time.sleep(5)
    return False


def invia(testo):
    return telegram("sendMessage", {"text": testo, "disable_web_page_preview": "true"})


def invia_avviso(p, filtro):
    """Avviso con la foto del prodotto e un pulsante. Senza foto: solo testo."""
    testo = messaggio_avviso(p, filtro)
    pulsante = json.dumps({"inline_keyboard": [[{"text": "🛒 Apri sul sito", "url": link(p)}]]})
    indirizzo_foto = foto(p)
    if indirizzo_foto and telegram("sendPhoto", {
            "photo": indirizzo_foto, "caption": testo, "reply_markup": pulsante}):
        return True
    return telegram("sendMessage", {
        "text": testo, "reply_markup": pulsante, "disable_web_page_preview": "true"})


# ---------- stato ----------
# stato.json è pubblico: i codici dei prodotti vengono salvati "cifrati"
# (impronta HMAC con il token del bot), così nessuno può capire cosa ti interessa.

def chiave(codice):
    return hmac.new(TOKEN.encode(), str(codice).encode(), hashlib.sha256).hexdigest()[:20]


def carica_stato():
    if FILE_STATO.exists():
        return json.loads(FILE_STATO.read_text())
    return {"avvisati": {}, "nel_riepilogo": {}, "ultimo_riepilogo": "", "errori_di_fila": 0}


def salva_stato(stato, oggi):
    limite = (oggi - timedelta(days=30)).isoformat()
    for elenco in ("avvisati", "nel_riepilogo", "visti"):
        if elenco in stato:
            stato[elenco] = {c: d for c, d in stato[elenco].items() if d >= limite}
    FILE_STATO.write_text(json.dumps(stato, indent=1, sort_keys=True) + "\n")


# ---------- programma ----------

def main():
    if not PROVA_LOCALE and (not TOKEN or not CHAT_ID):
        sys.exit("Mancano i segreti TELEGRAM_TOKEN e/o TELEGRAM_CHAT_ID (vedi README.md).")

    adesso = datetime.now(FUSO)
    oggi = adesso.date()
    stato = carica_stato()
    prima_volta = not FILE_STATO.exists()

    try:
        settimana = scarica("weekly")
        giorno = scarica("daily")
    except RuntimeError as err:
        print(err, file=sys.stderr)
        stato["errori_di_fila"] = stato.get("errori_di_fila", 0) + 1
        if stato["errori_di_fila"] == ERRORI_PRIMA_DI_AVVISARE:
            invia("⚠️ Da circa un'ora non riesco a leggere le novità di NewOldCamera. "
                  "Riprovo in automatico.")
        salva_stato(stato, oggi)
        return
    if stato.get("errori_di_fila", 0) >= ERRORI_PRIMA_DI_AVVISARE:
        invia("✅ Il sito NewOldCamera risponde di nuovo.")
    stato["errori_di_fila"] = 0

    # Unisce i due elenchi senza doppioni (quello settimanale copre eventuali buchi)
    prodotti = {}
    for p in settimana + giorno:
        if p.get("codice"):
            prodotti[str(p["codice"])] = p

    if prima_volta:
        # Al primo avvio non mettiamo nel riepilogo tutta la settimana: solo le novità di oggi
        codici_oggi = {str(p.get("codice")) for p in giorno}
        for c in prodotti:
            if c not in codici_oggi:
                stato["nel_riepilogo"][chiave(c)] = oggi.isoformat()

    # 1) Avvisi immediati, solo per i prodotti mai visti prima.
    #    Così un filtro aggiunto oggi non manda i prodotti usciti nei giorni scorsi.
    if "visti" not in stato:
        # prima volta con questa regola: tutto ciò che c'è già conta come visto
        stato["visti"] = {chiave(c): oggi.isoformat() for c in prodotti}
    filtri = carica_filtri()
    trovati = 0
    for codice, p in ({} if SOLO_RIEPILOGO else prodotti).items():
        f = filtro_trovato(p, filtri)
        if f:
            trovati += 1
        nuovo = chiave(codice) not in stato["visti"]
        if f and nuovo and chiave(codice) not in stato["avvisati"]:
            if invia_avviso(p, f):
                stato["avvisati"][chiave(codice)] = oggi.isoformat()
            else:
                continue  # invio fallito: riprova al prossimo controllo
        if nuovo:
            stato["visti"][chiave(codice)] = oggi.isoformat()

    # 2) Riepilogo giornaliero
    if adesso.hour >= ORA_RIEPILOGO and stato.get("ultimo_riepilogo") != oggi.isoformat():
        nuovi = [p for c, p in prodotti.items() if chiave(c) not in stato["nel_riepilogo"]]
        if all(invia(m) for m in messaggi_riepilogo(nuovi, oggi)):
            for p in nuovi:
                stato["nel_riepilogo"][chiave(p["codice"])] = oggi.isoformat()
            stato["ultimo_riepilogo"] = oggi.isoformat()

    # 3) Avvio manuale: messaggio di prova
    if AVVIO_MANUALE:
        invia(f"✅ Bot collegato e funzionante.\nNovità di oggi sul sito: {len(giorno)}.\n"
              f"Prodotti degli ultimi 7 giorni che corrispondono ai tuoi filtri: {trovati}.\n"
              f"Riepilogo ogni giorno dopo le {ORA_RIEPILOGO}:00.")
        esempio = next((p for p in prodotti.values() if filtro_trovato(p, filtri)), None)
        if esempio or giorno:
            invia_avviso(esempio or giorno[0], "esempio di avviso")

    salva_stato(stato, oggi)


if __name__ == "__main__":
    main()
