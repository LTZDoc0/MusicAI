# comprimi_linux.py - LTZ
# Comprime la cartella MusicaIA (versione Linux) in volumi 7z da 1900 MB per GitHub.
# Esclude i modelli (checkpoints), i brani generati e le cache di Python.
# Conserva i permessi di esecuzione (lanciatore e Python portatile) e i collegamenti simbolici.
#
# Uso: stessa cartella di costruisci_linux.py, aprire con Thonny (versione pacchetto di Mint)
# e premere Esegui. Se manca il programma 7z, lo installa (pacchetto 7zip) chiedendo la password.

import os
import re
import shutil
import subprocess
import sys
import time

CARTELLA = os.path.dirname(os.path.abspath(__file__))
NOME = "MusicaIA"
PRODOTTO = os.path.join(CARTELLA, NOME)
USCITA = os.path.join(CARTELLA, "release_linux")
ARCHIVIO = os.path.join(USCITA, "MusicaIA-linux.7z")
VOLUME = "1900m"

ESCLUSI = [
    f"-x!{NOME}/ACE-Step-1.5/checkpoints/*",     # modelli: li scarica il programma
    f"-x!{NOME}/Brani/*",                        # brani generati
    "-xr!__pycache__",                           # cache di Python, si ricrea da sola
    f"-x!{NOME}/errore_avvio.txt",
]

T0 = time.time()


def errore(testo):
    print(f"\nERRORE: {testo}", flush=True)
    sys.exit(1)


def trova_7z():
    for nome in ("7zz", "7z"):
        p = shutil.which(nome)
        if p:
            return p
    return None


def esegui_con_avanzamento(argomenti):
    """Esegue 7z mostrando le righe normali e l'avanzamento in percentuale (una riga per ogni 2 %)."""
    print(">", " ".join(argomenti), flush=True)
    p = subprocess.Popen(argomenti, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    buffer = b""
    ultimo = -2
    t_inizio = time.time()
    while True:
        c = p.stdout.read(1)
        if not c:
            break
        if c in (b"\r", b"\b", b"\n"):
            testo = buffer.decode("utf-8", errors="replace").strip()
            buffer = b""
            if not testo:
                continue
            m = re.match(r"^(\d+)%", testo)
            if m:
                percento = int(m.group(1))
                if percento >= ultimo + 2:
                    ultimo = percento
                    trascorso = time.time() - t_inizio
                    resto = trascorso / percento * (100 - percento) if percento else 0
                    print(f"   {percento:3d} %  trascorsi {trascorso / 60:5.1f} min, "
                          f"mancano circa {resto / 60:5.1f} min   {testo[len(m.group(0)):].strip()[:70]}",
                          flush=True)
                continue
            print(testo, flush=True)
        else:
            buffer += c
    p.wait()
    return p.returncode


def main():
    print("=== Compressione della versione Linux per GitHub ===")
    if not os.path.isdir(PRODOTTO):
        errore(f"non trovo la cartella {PRODOTTO}")
    lanciatore = os.path.join(PRODOTTO, "MusicaIA")
    if not os.access(lanciatore, os.X_OK):
        errore(f"il lanciatore {lanciatore} manca o non è eseguibile: riesegui costruisci_linux.py")

    sette = trova_7z()
    if not sette:
        print("Il programma 7z non è installato: installo il pacchetto 7zip.")
        print("Si apre la finestra di Mint che chiede la password di amministratore.")
        r = subprocess.run(["pkexec", "sh", "-c", "apt-get update && apt-get install -y 7zip"])
        sette = trova_7z()
        if r.returncode != 0 or not sette:
            errore(f"installazione del pacchetto 7zip non riuscita (codice {r.returncode}).")
    versione = subprocess.run([sette], capture_output=True, text=True).stdout.strip().splitlines()
    print(f"Programma: {sette} ({next((v for v in versione if '7-Zip' in v), '?').strip()})")

    # I volumi vecchi vanno tolti, altrimenti 7z aggiungerebbe all'archivio esistente
    os.makedirs(USCITA, exist_ok=True)
    vecchi = [f for f in os.listdir(USCITA) if f.startswith("MusicaIA-linux.7z")]
    for f in vecchi:
        os.remove(os.path.join(USCITA, f))
    if vecchi:
        print(f"Cancellati {len(vecchi)} volumi della compressione precedente.")

    print(f"Cartella:  {PRODOTTO}")
    print(f"Archivio:  {ARCHIVIO}.001, .002, ... (volumi da {VOLUME[:-1]} MB)")
    print("Esclusi:   " + ", ".join(e.split("!", 1)[1] for e in ESCLUSI))
    print("Compressione LZMA2 livello 7, tutti i core del processore. Può durare decine di minuti.\n")

    codice = esegui_con_avanzamento([
        sette, "a", "-t7z", "-mx=7", "-mmt=on", f"-v{VOLUME}", "-snl", "-bsp1", "-bb0",
        ARCHIVIO, NOME] + ESCLUSI)
    if codice != 0:
        errore(f"7z si è fermato con il codice {codice}.")

    # Verifica: il lanciatore e il Python portatile devono risultare eseguibili nell'archivio
    print("\nVerifica dei permessi salvati nell'archivio:")
    elenco = subprocess.run([sette, "l", "-slt", ARCHIVIO + ".001"], capture_output=True, text=True).stdout
    blocchi = elenco.split("\n\n")
    for cercato in (f"{NOME}/MusicaIA", f"{NOME}/ACE-Step-1.5/python/bin/python3.11"):
        blocco = next((b for b in blocchi if f"Path = {cercato}\n" in b + "\n"), "")
        attributi = re.search(r"Attributes = (.*)", blocco)
        valore = attributi.group(1).strip() if attributi else "NON TROVATO"
        permessi = valore.split()[-1] if attributi else ""
        stato = "eseguibile" if permessi.startswith("-") and "x" in permessi else "NON eseguibile"
        print(f"   {cercato}: {valore} -> {stato}")

    print("\nVerifica dell'integrità (7z t):")
    codice = esegui_con_avanzamento([sette, "t", "-bsp1", "-bb0", ARCHIVIO + ".001"])
    if codice != 0:
        errore("la verifica dell'archivio non è riuscita.")

    print("\nVolumi creati:")
    totale = 0
    for f in sorted(os.listdir(USCITA)):
        if f.startswith("MusicaIA-linux.7z"):
            d = os.path.getsize(os.path.join(USCITA, f))
            totale += d
            print(f"   {f}  {d / 1024**2:,.1f} MB".replace(",", "."))
    print(f"Totale {totale / 1024**3:.2f} GB, tempo {(time.time() - T0) / 60:.1f} min")
    print(f"\nFATTO. Carica su GitHub tutti i file della cartella {USCITA}.")


main()
